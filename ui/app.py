import os
import json
import requests
from datetime import date, datetime, timedelta, timezone
import pandas as pd
import streamlit as st

st.set_page_config(page_title="YouTube 모니터링", layout="wide")

API_BASE = os.environ.get("API_BASE") or "http://localhost:8000"

# --------------------
# Helpers
# --------------------
def clamp_30(a: date, b: date) -> tuple[date, date, bool]:
    """기간을 30일 이내로 제한"""
    if (b - a).days > 30:
        return (b - timedelta(days=30)), b, True
    return a, b, False

def to_utc(dt_date: date) -> str:
    """날짜를 UTC ISO 문자열로 변환"""
    return datetime(dt_date.year, dt_date.month, dt_date.day, tzinfo=timezone.utc).isoformat()

# --------------------
# Session init
# --------------------
ss = st.session_state
ss.setdefault("preview_rows", [])
ss.setdefault("preview_keyword", "")
ss.setdefault("ts_message", "")
ss.setdefault("ts_series", [])

st.title("YouTube 분석 모니터링")

# --------------------
# Sidebar Filters
# --------------------
with st.sidebar:
    st.header("필터")
    q = st.text_input("키워드", value=ss.get("preview_keyword", ""))
    start = st.date_input("시작일", value=date.today() - timedelta(days=7))
    end = st.date_input("종료일", value=date.today())
    auto_collect = st.checkbox("키워드/기간 변경시 자동수집 및 백필 실행", value=False)
    # 요건 1: 기본값은 Unchecked

# 기간 30일 제한
start, end, clamped = clamp_30(start, end)
if clamped:
    st.info("기간은 최대 30일입니다. 종료일 기준 30일로 자동 조정했습니다.")

# --------------------
# Top Group: 영상표 컨트롤
# --------------------
st.markdown("### 상단 영상표 컨트롤")
col1, col2, col3 = st.columns(3)
with col1:
    if st.button("유튜브 조회", use_container_width=True):
        all_rows = []
        for offset in range((end - start).days + 1):
            d = start + timedelta(days=offset)
            try:
                resp = requests.post(f"{API_BASE}/youtube/search_preview_day", json={
                    "query": q or None,
                    "channel_ids": None,
                    "day": d.isoformat(),
                    "max_results": 200
                }, timeout=60)
                resp.raise_for_status()
                payload = resp.json()
                if "error" in payload:
                    err = payload["error"]
                    reason = (((err.get("body") or {}).get("error") or {}).get("errors") or [{}])[0].get("reason")
                    msg = (((err.get("body") or {}).get("error") or {}).get("message"))
                    st.error(f"유튜브 호출 실패: {reason or 'unknown'} - {msg}")
                    if reason == "quotaExceeded":
                        st.info("쿼터가 소진되었습니다. 오늘은 DB 조회만 사용하시거나, 채널 ID 기준 조회로 전환하세요.")
                    st.stop()
                for v in payload["videos"]:
                    v["day"] = d.isoformat()
                    all_rows.append(v)
            except Exception as e:
                st.error(f"유튜브 미리보기 실패: {e}")
                break
        ss["preview_rows"] = all_rows
        ss["preview_keyword"] = q

with col2:
    if st.button("DB 조회", use_container_width=True):
        try:
            resp = requests.post(f"{API_BASE}/db/query_videos", json={
                "query": q or "",
                "channel_ids": None,
                "from_dt": to_utc(start),
                "to_dt": to_utc(end),
                "max_results": 500
            }, timeout=60)
            resp.raise_for_status()
            data = resp.json()["rows"]
            ss["preview_rows"] = data
            ss["preview_keyword"] = q
        except Exception as e:
            st.error(f"DB 조회 실패: {e}")

with col3:
    if st.button("DB 저장", type="primary", use_container_width=True):
        rows = ss.get("preview_rows", [])
        if not rows:
            st.warning("저장할 미리보기 데이터가 없습니다. 먼저 ‘유튜브 조회’를 실행하세요.")
        else:
            day_groups = {}
            for r in rows:
                day_groups.setdefault(r.get("day") or r.get("published_at", "")[:10], []).append(r)
            saved_total = 0
            for d, lst in day_groups.items():
                body = {
                    "keyword": q or "",
                    "day": d,
                    "videos": [
                        {
                            "video_id": r["video_id"],
                            "channel_id": r["channel_id"],
                            "title": r["title"],
                            "published_at": r.get("published_at"),
                            "view_count": r.get("view_count", 0),
                            "like_count": r.get("like_count", 0),
                            "comment_count": r.get("comment_count", 0),
                            "meta": r.get("meta")
                        } for r in lst
                    ]
                }
                try:
                    resp = requests.post(f"{API_BASE}/videos/save", json=body, timeout=60)
                    resp.raise_for_status()
                    saved_total += resp.json().get("saved", 0)
                except Exception as e:
                    st.error(f"{d} 저장 실패: {e}")
            st.success(f"저장 완료: {saved_total}건")

# 영상표 표시
st.markdown("#### 영상표")
df = pd.DataFrame(ss.get("preview_rows", []))
if not df.empty:
    byday = df.groupby("day").agg(count=("video_id", "count"), views=("view_count", "sum")).reset_index()
    st.dataframe(byday, use_container_width=True, height=240)
    st.dataframe(df[["video_id", "title", "channel_id", "day", "view_count", "like_count", "comment_count"]],
                 use_container_width=True, height=360)
else:
    st.info("영상표 데이터가 없습니다. 상단의 버튼을 사용해 조회하세요.")

# --------------------
# Middle Group: 시계열 컨트롤
# --------------------
st.markdown("---")
st.markdown("### 시계열 컨트롤")
m1, m2 = st.columns(2)
with m1:
    if st.button("데이타 수집", use_container_width=True):
        total_days = (end - start).days + 1
        bar = st.progress(0, text="수집 시작")
        status = st.empty()
        for idx in range(total_days):
            d = start + timedelta(days=idx)
            status.write(f"수집 중: {d.isoformat()}")
            try:
                r = requests.post(f"{API_BASE}/youtube/search_preview_day", json={
                    "query": q or None,
                    "channel_ids": None,
                    "day": d.isoformat(),
                    "max_results": 200
                }, timeout=60)
                r.raise_for_status()
                payload = r.json()
                if "error" in payload:
                    st.error(f"유튜브 호출 실패: {payload['error']}")
                    st.stop()
                body = {"keyword": q or "", "day": d.isoformat(), "videos": payload["videos"]}
                s = requests.post(f"{API_BASE}/videos/save", json=body, timeout=60)
                s.raise_for_status()
            except Exception as e:
                st.error(f"{d} 수집 실패: {e}")
                break
            bar.progress(int((idx + 1) / total_days * 100), text=f"{idx + 1}/{total_days} 완료")
        status.write("수집 완료")

with m2:
    if st.button("조회", use_container_width=True):
        try:
            resp = requests.post(f"{API_BASE}/timeseries/query_or_backfill", json={
                "query": q or "",
                "channel_ids": None,
                "from_dt": to_utc(start),
                "to_dt": to_utc(end),
                "max_results": 500
            }, timeout=60)
            resp.raise_for_status()
            out = resp.json()
            ss["ts_message"] = out.get("message", "")
            ss["ts_series"] = out.get("series", [])
        except Exception as e:
            st.error(f"시계열 조회 실패: {e}")

if ss.get("ts_message"):
    st.warning(ss["ts_message"])

st.subheader("시계열 결과 (일자별 videos_found)")
ts_df = pd.DataFrame(ss.get("ts_series", []))
if not ts_df.empty:
    st.line_chart(ts_df.set_index("day")["value"])
    st.dataframe(ts_df, use_container_width=True)
else:
    st.info("시계열 데이터가 없습니다. ‘데이타 수집’ 또는 ‘조회’를 실행하세요.")

# --------------------
# Bottom Group: DB 데이터 처리
# --------------------
st.markdown("---")
st.markdown("### DB 데이터 처리")
dataset = st.radio("삭제 대상", options=["영상표 데이터", "시계열 데이터"], horizontal=True)
del_q = st.text_input("삭제 키워드", value=q or "")
del_start = st.date_input("삭제 시작일", value=start)
del_end = st.date_input("삭제 종료일", value=end)

if st.button("DB 데이터 삭제", type="secondary"):
    ds = "video" if dataset == "영상표 데이터" else "timeseries"
    try:
        resp = requests.post(f"{API_BASE}/db/delete", json={
            "dataset": ds,
            "keyword": del_q or "",
            "from_dt": to_utc(del_start),
            "to_dt": to_utc(del_end)
        }, timeout=60)
        resp.raise_for_status()
        st.success(f"삭제 완료: {resp.json().get('deleted', 0)} 행")
    except Exception as e:
        st.error(f"삭제 실패: {e}")
