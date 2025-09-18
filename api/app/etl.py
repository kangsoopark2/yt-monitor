import uuid
from datetime import datetime, timezone
from typing import List

from dateutil import parser as dtp
import isodate
from sqlalchemy.orm import Session
from sqlalchemy import text

from app.youtube_client import search_videos, videos_list, channels_list
from app.schema import SearchParams
from app.metrics import insert_video_views_point


def _to_rfc3339_z(dt):
    """UTC로 맞추고 'YYYY-MM-DDTHH:MM:SSZ' 형태로 반환"""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _safe_json(obj):
    """DB JSONB 컬럼에 안전하게 넣기 위해 문자열 직렬화"""
    import json as _json
    if obj is None:
        return None
    return _json.dumps(obj, ensure_ascii=False)


async def kick_off_ingest(db: Session, params: SearchParams):
    job_id = uuid.uuid4()
    started = datetime.utcnow()
    db.execute(
        text("INSERT INTO yt_ingest_job (job_id, params, started_at, status) VALUES (:id, :p, :s, 'running')"),
        {"id": str(job_id), "p": params.model_dump_json(), "s": started},
    )
    db.commit()
    await run_ingest(db, job_id, params)
    return job_id


async def run_ingest(db: Session, job_id, params: SearchParams):
    try:
        # 1) 검색 기간 RFC3339 Z 포맷으로
        published_after = _to_rfc3339_z(params.from_dt)
        published_before = _to_rfc3339_z(params.to_dt)

        # 2) 검색 → video_id 수집 (채널 필터가 있으면 각 채널별로 페이지네이션)
        video_ids: List[str] = await search_videos(params.query, params.channel_ids, published_after, published_before)
        if params.max_results and len(video_ids) > params.max_results:
            video_ids = video_ids[: params.max_results]

        # 3) 상세 조회 → DB 적재
        for i in range(0, len(video_ids), 50):
            batch = video_ids[i:i+50]
            detail = await videos_list(batch)
            for it in detail.get("items", []):
                vid = it["id"]
                sn = it.get("snippet", {}) or {}

                # FK 보호: 채널 row가 없으면 만들어 둠
                ch_id = sn.get("channelId")
                if ch_id:
                    db.execute(text("""
                        INSERT INTO yt_channel(channel_id) VALUES (:cid)
                        ON CONFLICT (channel_id) DO NOTHING
                    """), {"cid": ch_id})

                cd = it.get("contentDetails", {}) or {}
                st = it.get("statistics", {}) or {}
                td = it.get("topicDetails", {}) or {}

                # 동영상 메타
                db.execute(text("""
                    INSERT INTO yt_video(
                        video_id, channel_id, title, description, published_at,
                        duration_seconds, category_id, tags, thumbnails, topic_details,
                        language, default_audio_language, live_broadcast_content
                    )
                    VALUES (
                        :video_id, :channel_id, :title, :desc, :pub,
                        :dur, :cat, :tags, :thumb, :topic,
                        :lang, :alang, :live
                    )
                    ON CONFLICT (video_id) DO UPDATE SET
                        title=EXCLUDED.title,
                        description=EXCLUDED.description,
                        updated_at=now()
                """), {
                    "video_id": vid,
                    "channel_id": ch_id,
                    "title": sn.get("title"),
                    "desc": sn.get("description"),
                    "pub": dtp.parse(sn.get("publishedAt")) if sn.get("publishedAt") else None,
                    "dur": int(isodate.parse_duration(cd.get("duration")).total_seconds()) if cd.get("duration") else 0,
                    "cat": sn.get("categoryId"),
                    "tags": sn.get("tags", []),                      # ARRAY(TEXT) 또는 JSONB면 드롭인
                    "thumb": _safe_json(sn.get("thumbnails")),       # JSONB
                    "topic": _safe_json(td),                         # JSONB
                    "lang": sn.get("defaultLanguage"),
                    "alang": sn.get("defaultAudioLanguage"),
                    "live": sn.get("liveBroadcastContent"),
                })

                # 공개 스냅샷(뷰/좋아요/댓글)
                db.execute(text("""
                    INSERT INTO yt_video_public_stats(
                        video_id, captured_at, view_count, like_count, comment_count, favorite_count
                    )
                    VALUES (:id, now(), :v, :l, :c, :f)
                    ON CONFLICT DO NOTHING
                """), {
                    "id": vid,
                    "v": int(st.get("viewCount", 0) or 0),
                    "l": int(st.get("likeCount", 0) or 0),
                    "c": int(st.get("commentCount", 0) or 0),
                    "f": int(st.get("favoriteCount", 0) or 0),
                })

                # 방금 적재한 스냅샷을 시계열 테이블로 반영
                insert_video_views_point(db, vid)

        # 4) 기간 내 등장한 채널들 동기화
        ch_rows = db.execute(text("""
            SELECT DISTINCT channel_id FROM yt_video
            WHERE channel_id IS NOT NULL
              AND published_at BETWEEN :a AND :b
        """), {"a": params.from_dt, "b": params.to_dt}).fetchall()
        ch_ids = [r[0] for r in ch_rows]

        for i in range(0, len(ch_ids), 50):
            d = await channels_list(ch_ids[i:i+50])
            for c in d.get("items", []):
                cid = c["id"]
                csn = c.get("snippet", {}) or {}
                cst = c.get("statistics", {}) or {}

                db.execute(text("""
                    INSERT INTO yt_channel(
                        channel_id, title, custom_url, country, published_at, thumbnails, topic_categories
                    )
                    VALUES (:id, :t, :u, :country, :pub, :thumb, :topic)
                    ON CONFLICT (channel_id) DO UPDATE SET
                        title=EXCLUDED.title, updated_at=now()
                """), {
                    "id": cid,
                    "t": csn.get("title"),
                    "u": csn.get("customUrl"),
                    "country": csn.get("country"),
                    "pub": dtp.parse(csn.get("publishedAt")) if csn.get("publishedAt") else None,
                    "thumb": _safe_json(csn.get("thumbnails")),
                    "topic": _safe_json(c.get("topicDetails", {}).get("topicCategories", [])),
                })

                db.execute(text("""
                    INSERT INTO yt_channel_public_stats(
                        channel_id, captured_at, subscriber_count, view_count, video_count
                    )
                    VALUES (:id, now(), :s, :v, :vc)
                    ON CONFLICT DO NOTHING
                """), {
                    "id": cid,
                    "s": int(cst.get("subscriberCount", 0) or 0) if not cst.get("hiddenSubscriberCount") else None,
                    "v": int(cst.get("viewCount", 0) or 0),
                    "vc": int(cst.get("videoCount", 0) or 0),
                })

        db.execute(text("UPDATE yt_ingest_job SET finished_at=now(), status='success' WHERE job_id=:id"), {"id": str(job_id)})
        db.commit()

    except Exception as e:
        db.rollback()
        db.execute(text("UPDATE yt_ingest_job SET finished_at=now(), status='failed', error=:err WHERE job_id=:id"),
                   {"id": str(job_id), "err": str(e)})
        db.commit()
