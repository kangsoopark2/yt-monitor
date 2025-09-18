from sqlalchemy.orm import Session
from sqlalchemy import text

def backfill_public_views(db: Session, hours: int = 36):
    # hours를 정수로 강제
    h = int(hours)
    # make_interval(hours => :h) 사용: 파라미터 바인딩과 타입 안전
    db.execute(text("""
      INSERT INTO yt_metrics_ts (ts, dim_type, dim_id, metric, value, meta)
      SELECT s.captured_at, 'video', s.video_id, 'views', s.view_count::double precision, NULL
      FROM yt_video_public_stats s
      WHERE s.captured_at >= now() - make_interval(hours => :h)
      ON CONFLICT DO NOTHING
    """), {"h": h})
    db.commit()

def insert_video_views_point(db: Session, video_id: str):
    db.execute(text("""
      INSERT INTO yt_metrics_ts (ts, dim_type, dim_id, metric, value, meta)
      SELECT s.captured_at, 'video', s.video_id, 'views', s.view_count::double precision, NULL
      FROM yt_video_public_stats s
      WHERE s.video_id = :vid
      ORDER BY s.captured_at DESC
      LIMIT 1
      ON CONFLICT DO NOTHING
    """), {"vid": video_id})
    db.commit()

def backfill_public_views_all(db: Session):
    db.execute(text("""
      INSERT INTO yt_metrics_ts (ts, dim_type, dim_id, metric, value, meta)
      SELECT s.captured_at, 'video', s.video_id, 'views', s.view_count::double precision, NULL
      FROM yt_video_public_stats s
      ON CONFLICT DO NOTHING
    """))
    db.commit()