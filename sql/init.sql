
CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE TABLE IF NOT EXISTS yt_channel (
  channel_id text PRIMARY KEY,
  title text,
  custom_url text,
  country text,
  published_at timestamptz,
  thumbnails jsonb,
  topic_categories jsonb,
  updated_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS yt_channel_public_stats (
  channel_id text REFERENCES yt_channel(channel_id),
  captured_at timestamptz NOT NULL,
  subscriber_count bigint,
  view_count bigint,
  video_count bigint,
  PRIMARY KEY (channel_id, captured_at)
);

CREATE TABLE IF NOT EXISTS yt_video (
  video_id text PRIMARY KEY,
  channel_id text REFERENCES yt_channel(channel_id),
  title text,
  description text,
  published_at timestamptz,
  duration_seconds integer,
  category_id text,
  tags text[],
  thumbnails jsonb,
  topic_details jsonb,
  language text,
  default_audio_language text,
  live_broadcast_content text,
  updated_at timestamptz DEFAULT now()
);

CREATE TABLE IF NOT EXISTS yt_video_public_stats (
  video_id text REFERENCES yt_video(video_id),
  captured_at timestamptz NOT NULL,
  view_count bigint,
  like_count bigint,
  comment_count bigint,
  favorite_count bigint,
  PRIMARY KEY (video_id, captured_at)
);

-- 검색 키워드/일자 인덱싱 (요건 3)
CREATE TABLE IF NOT EXISTS yt_video_search_index (
  video_id text REFERENCES yt_video(video_id),
  keyword text,
  day date,
  PRIMARY KEY (video_id, keyword, day)
);

CREATE TABLE IF NOT EXISTS yt_metrics_ts (
  ts timestamptz NOT NULL,
  dim_type text NOT NULL,    -- 'video' or 'channel' or 'keyword'
  dim_id text NOT NULL,      -- video_id/channel_id/keyword
  metric text NOT NULL,      -- 'videos_found','views','watch_time_minutes' 등
  value double precision NOT NULL,
  meta jsonb,
  PRIMARY KEY (ts, dim_type, dim_id, metric)
);

SELECT create_hypertable('yt_metrics_ts', by_range('ts'), if_not_exists => TRUE);
