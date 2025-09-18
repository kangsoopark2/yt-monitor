
from pydantic import BaseModel, field_validator
from typing import Optional, List, Any
from datetime import datetime, date

class SearchParams(BaseModel):
    query: Optional[str] = None
    channel_ids: Optional[List[str]] = None
    from_dt: datetime
    to_dt: datetime
    max_results: int = 500

class DaySearchParams(BaseModel):
    query: Optional[str] = None
    channel_ids: Optional[List[str]] = None
    day: date
    max_results: int = 200

class PreviewVideo(BaseModel):
    video_id: str
    channel_id: str
    title: str
    published_at: datetime
    view_count: int = 0
    like_count: int = 0
    comment_count: int = 0
    meta: Any = None

class SavePayload(BaseModel):
    keyword: Optional[str] = None
    day: Optional[date] = None
    videos: List[PreviewVideo]

class DeleteParams(BaseModel):
    dataset: str  # 'video' or 'timeseries'
    keyword: Optional[str] = None
    from_dt: datetime
    to_dt: datetime
