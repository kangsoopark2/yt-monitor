from apscheduler.schedulers.asyncio import AsyncIOScheduler
from datetime import datetime, timedelta
from app.schema import SearchParams
from app.etl import kick_off_ingest
from app.deps import SessionLocal
from app.metrics import backfill_public_views

scheduler = AsyncIOScheduler(timezone="Asia/Seoul")

def start_scheduler():
    scheduler.start()

    @scheduler.scheduled_job("cron", minute="*/15")
    async def quarter_hour_public_views_to_ts():
        # 최근 36시간 스냅샷을 시계열로 동기화
        from app.deps import SessionLocal
        db = SessionLocal()
        try:
            backfill_public_views(db, hours=36)
        finally:
            db.close()

    @scheduler.scheduled_job("cron", minute=5)
    async def hourly_public_refresh():
        now = datetime.utcnow()
        params = SearchParams(
            query=None,
            channel_ids=None,
            from_dt=now - timedelta(hours=1),
            to_dt=now,
            include_private_metrics=False
        )
        db = SessionLocal()
        try:
            await kick_off_ingest(db, params)
        finally:
            db.close()
