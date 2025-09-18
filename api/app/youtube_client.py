# api/app/youtube_client.py
import os
import httpx
from typing import Dict, List, Optional

API_KEY = os.environ.get("YT_API_KEY")
BASE = "https://www.googleapis.com/youtube/v3"

def _assert_key():
    if not API_KEY:
        raise RuntimeError("YT_API_KEY is not set in environment")

async def _get(path: str, params: dict) -> Dict:
    _assert_key()
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.get(f"{BASE}{path}", params=params)
        # 본문 파싱 시도
        try:
            data = r.json()
        except Exception:
            r.raise_for_status()
            return {}
        # 오류면 그대로 전달
        if r.status_code >= 400:
            return {"_error": {"status": r.status_code, "body": data}}
        return data

async def _channels_uploads_playlist(channel_id: str) -> Optional[str]:
    # channels.list 로 업로드 플레이리스트 ID 획득 (저비용)
    params = {
        "part": "contentDetails",
        "id": channel_id,
        "key": API_KEY,
        "fields": "items/contentDetails/relatedPlaylists/uploads"
    }
    data = await _get("/channels", params)
    if "_error" in data:
        return None
    items = data.get("items", [])
    if not items:
        return None
    return items[0]["contentDetails"]["relatedPlaylists"]["uploads"]

async def _playlist_items(playlist_id: str, page_token: Optional[str] = None) -> Dict:
    params = {
        "part": "contentDetails",
        "playlistId": playlist_id,
        "maxResults": 50,
        "key": API_KEY,
        "fields": "items/contentDetails/videoId,nextPageToken,pageInfo"
    }
    if page_token:
        params["pageToken"] = page_token
    return await _get("/playlistItems", params)

async def _videos_list(video_ids: List[str]) -> Dict:
    if not video_ids:
        return {"items": []}
    params = {
        "part": "snippet,contentDetails,statistics,topicDetails",
        "id": ",".join(video_ids),
        "key": API_KEY,
        # 필요한 필드만 제한
        "fields": "items(id,snippet(title,channelId,publishedAt,categoryId,thumbnails,defaultLanguage,defaultAudioLanguage,liveBroadcastContent,tags),contentDetails(duration),statistics(viewCount,likeCount,commentCount),topicDetails)"
    }
    return await _get("/videos", params)

async def _search_day(query: str, day_iso: str, page_token: Optional[str] = None) -> Dict:
    params = {
        "part": "snippet",
        "type": "video",
        "maxResults": 50,
        "key": API_KEY,
        "publishedAfter": f"{day_iso}T00:00:00Z",
        "publishedBefore": f"{day_iso}T23:59:59Z",
        "q": query,
        "fields": "items/id/videoId,nextPageToken"
    }
    if page_token:
        params["pageToken"] = page_token
    return await _get("/search", params)

async def search_videos_day(query: Optional[str], channel_ids: Optional[List[str]], day_iso: str, page_token: Optional[str] = None) -> Dict:
    """
    - 채널이 1개 이상 지정되면: uploads 플레이리스트 경로 사용(저비용)
    - 키워드만 있을 때: search 사용(비용 높음)
    """
    # 1) 채널 기반: playlistItems -> videos
    if channel_ids:
        all_ids: List[str] = []
        for cid in channel_ids:
            pid = await _channels_uploads_playlist(cid)
            if pid is None:
                return {"_error": {"status": 400, "body": {"error": {"message": f"Cannot get uploads playlist for channel {cid}"}}}}
            pt = None
            while True:
                pl = await _playlist_items(pid, pt)
                if "_error" in pl:
                    return pl
                ids = [it["contentDetails"]["videoId"] for it in pl.get("items", [])]
                all_ids.extend(ids)
                pt = pl.get("nextPageToken")
                if not pt or len(all_ids) >= 250:  # 안전 상한
                    break

        # 날짜 필터링: publishedAt 이 day 에 해당하는 것만 videos.list 후 필터
        detail = await _videos_list(all_ids[:250])
        if "_error" in detail:
            return detail
        items = []
        for v in detail.get("items", []):
            pub = v.get("snippet", {}).get("publishedAt", "")
            if pub.startswith(day_iso):  # UTC 기준 yyyy-mm-dd 일치
                items.append({"id": {"videoId": v["id"]}})
        return {"items": items, "nextPageToken": None}

    # 2) 키워드 기반: search 사용(최소 필드)
    if query:
        return await _search_day(query, day_iso, page_token)

    # 채널도 키워드도 없으면 빈 결과
    return {"items": [], "nextPageToken": None}

async def videos_list(video_ids: List[str]) -> Dict:
    return await _videos_list(video_ids)
