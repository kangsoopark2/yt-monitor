from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/yt-analytics.readonly"]

def get_yt_analytics(creds_dict: dict):
    creds = Credentials.from_authorized_user_info(creds_dict, SCOPES)
    return build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False)

def query_watch_time(yt_analytics, channel_id: str, start_date: str, end_date: str):
    return yt_analytics.reports().query(
        ids=f"channel=={channel_id}",
        startDate=start_date,
        endDate=end_date,
        metrics="estimatedMinutesWatched,views,subscribersGained,subscribersLost",
        dimensions="day"
    ).execute()
