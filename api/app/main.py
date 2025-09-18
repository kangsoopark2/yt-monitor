
from fastapi import FastAPI, Depends
from sqlalchemy.orm import Session
from sqlalchemy import text
from datetime import datetime, timedelta, date
from typing import List, Dict
from app.deps import get_session
from app.schema import SearchParams, DaySearchParams, SavePayload, DeleteParams
from app.youtube_client import search_videos_day, videos_list
# api/app/main.py (youtube_search_preview_day 내부에서)
from fastapi import HTTPException


app = FastAPI(title="YT Monitor API")

@app.get("/health")
def health():
    return {"ok": True}

def clamp_30(from_dt: datetime, to_dt: datetime):
    if (to_dt - from_dt).days > 30:
        return to_dt - timedelta(days=30), to_dt
    return from_dt, to_dt

# api/app/main.py (핵심 부분만 발췌)
@app.post("/youtube/search_preview_day")
async def youtube_search_preview_day(params: DaySearchParams):
    ids = []
    page = None
    while True:
        data = await search_videos_day(params.query, params.channel_ids, params.day.isoformat(), page)
        if "_error" in data:
            return {"error": data["_error"]}  # UI가 그대로 보여줌

        ids.extend([it["id"]["videoId"] for it in data.get("items", []) if "videoId" in it.get("id", {})])
        page = data.get("nextPageToken")
        if not page or len(ids) >= params.max_results:
            break
    # 상세 조회
    videos = []
    for i in range(0, len(ids), 50):
        d = await videos_list(ids[i:i+50])
        if "_error" in d:
            return {"error": d["_error"]}
        for v in d.get("items", []):
            stt = v.get("statistics", {})
            sn = v.get("snippet", {})
            videos.append({
                "video_id": v["id"],
                "channel_id": sn.get("channelId"),
                "title": sn.get("title"),
                "published_at": sn.get("publishedAt"),
                "view_count": int(stt.get("viewCount", 0) or 0),
                "like_count": int(stt.get("likeCount", 0) or 0),
                "comment_count": int(stt.get("commentCount", 0) or 0),
                "meta": v
            })
    return {"day": params.day.isoformat(), "count": len(videos), "videos": videos}


@app.post("/videos/save")
def save_videos(payload: SavePayload, db: Session = Depends(get_session)):
    # upsert videos and stats snapshot; index by keyword and day if provided
    for v in payload.videos:
        meta = v.meta or {}
        sn = meta.get("snippet", {})
        cd = meta.get("contentDetails", {})
        td = meta.get("topicDetails", {})

        db.execute(text("""
            INSERT INTO yt_video (video_id, channel_id, title, description, published_at, duration_seconds, category_id, tags, thumbnails, topic_details, language, default_audio_language, live_broadcast_content)
            VALUES (:id, :cid, :t, :d, :pub, :dur, :cat, :tags, :thumb, :topic, :lang, :alang, :live)
            ON CONFLICT (video_id) DO UPDATE SET title=EXCLUDED.title, description=EXCLUDED.description, updated_at=now()
        """), {
            "id": v.video_id,
            "cid": v.channel_id,
            "t": v.title,
            "d": sn.get("description"),
            "pub": sn.get("publishedAt"),
            "dur": None,
            "cat": sn.get("categoryId"),
            "tags": sn.get("tags", []),
            "thumb": sn.get("thumbnails"),
            "topic": td,
            "lang": sn.get("defaultLanguage"),
            "alang": sn.get("defaultAudioLanguage"),
            "live": sn.get("liveBroadcastContent")
        })
        db.execute(text("""
            INSERT INTO yt_video_public_stats (video_id, captured_at, view_count, like_count, comment_count, favorite_count)
            VALUES (:id, now(), :v, :l, :c, 0)
        """), {"id": v.video_id, "v": v.view_count, "l": v.like_count, "c": v.comment_count})

        if payload.keyword and payload.day:
            db.execute(text("""
                INSERT INTO yt_video_search_index (video_id, keyword, day)
                VALUES (:id, :kw, :day)
                ON CONFLICT DO NOTHING
            """), {"id": v.video_id, "kw": payload.keyword, "day": payload.day.isoformat()})

    db.commit()
    return {"saved": len(payload.videos)}

@app.post("/db/query_videos")
def db_query_videos(params: SearchParams, db: Session = Depends(get_session)):
    a,b = clamp_30(params.from_dt, params.to_dt)
    q = params.query or ""
    rows = db.execute(text("""
        SELECT v.video_id, v.title, v.channel_id, v.published_at::date AS day,
               s.view_count, s.like_count, s.comment_count
        FROM yt_video v
        JOIN LATERAL (
            SELECT * FROM yt_video_public_stats s2
            WHERE s2.video_id = v.video_id
            ORDER BY captured_at DESC LIMIT 1
        ) s ON true
        WHERE v.title ILIKE :q AND v.published_at BETWEEN :a AND :b
    """), {"q": f"%{q}%", "a": a, "b": b}).mappings().all()
    return {"rows": [dict(r) for r in rows]}

@app.post("/timeseries/query_or_backfill")
def ts_query_or_backfill(params: SearchParams, db: Session = Depends(get_session)):
    a,b = clamp_30(params.from_dt, params.to_dt)
    # build day list
    days = [(a + timedelta(days=i)).date() for i in range((b-a).days+1)]
    # find which days exist
    existing = set([r[0].date() for r in db.execute(text("""
        SELECT DISTINCT ts::date FROM yt_metrics_ts
        WHERE dim_type='keyword' AND dim_id=:kw AND metric='videos_found' AND ts BETWEEN :a AND :b
    """), {"kw": params.query or "", "a": a, "b": b}).fetchall()])

    missing = [d for d in days if d not in existing]
    if missing:
        # mark message to caller
        msg = "데이타가 없는 일자에 대해서 수집중입니다"
        # collect for missing days by counting indexed videos for that keyword and day
        for d in missing:
            count = db.execute(text("""
                SELECT COUNT(*) FROM yt_video_search_index WHERE keyword=:kw AND day=:d
            """), {"kw": params.query or "", "d": d}).scalar() or 0
            db.execute(text("""
                INSERT INTO yt_metrics_ts (ts, dim_type, dim_id, metric, value, meta)
                VALUES (:ts, 'keyword', :kw, 'videos_found', :v, '{}'::jsonb)
                ON CONFLICT DO NOTHING
            """), {"ts": datetime(d.year,d.month,d.day), "kw": params.query or "", "v": float(count)})
        db.commit()
    else:
        msg = ""

    # fetch series
    rows = db.execute(text("""
        SELECT ts::date AS day, SUM(value) as value
        FROM yt_metrics_ts
        WHERE dim_type='keyword' AND dim_id=:kw AND metric='videos_found' AND ts BETWEEN :a AND :b
        GROUP BY 1 ORDER BY 1
    """), {"kw": params.query or "", "a": a, "b": b}).mappings().all()
    return {"message": msg, "series": [dict(r) for r in rows]}

@app.post("/db/delete")
def db_delete(params: DeleteParams, db: Session = Depends(get_session)):
    a,b = clamp_30(params.from_dt, params.to_dt)
    deleted = 0
    if params.dataset == "video":
        # delete search index and optionally videos whose published_at in range and keyword match in index
        deleted += db.execute(text("""
            DELETE FROM yt_video_search_index
            WHERE keyword=:kw AND day BETWEEN :a::date AND :b::date
        """), {"kw": params.keyword or "", "a": a, "b": b}).rowcount
    elif params.dataset == "timeseries":
        deleted += db.execute(text("""
            DELETE FROM yt_metrics_ts
            WHERE dim_type='keyword' AND dim_id=:kw AND ts BETWEEN :a AND :b
        """), {"kw": params.keyword or "", "a": a, "b": b}).rowcount
    db.commit()
    return {"deleted": deleted}
