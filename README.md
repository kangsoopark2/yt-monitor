YouTube Monitor

구성
Postgres 15 + TimescaleDB
FastAPI API
Streamlit UI
APScheduler 수집기

빠른 시작
1 환경 변수 파일 복사
   cp .env.example .env
   .env에 키를 입력

2 도커 빌드와 실행
   docker compose --env-file .env up --build

3 DB 스키마 초기화
   브라우저에서 http://localhost:8501 접속
   사이드바의 DB 초기화 실행 버튼 클릭
   또는
   curl -X POST http://localhost:8000/initdb

4 수집 실행
   curl -X POST http://localhost:8000/ingest -H "Content-Type: application/json" -d '{
     "query": "AI",
     "channel_ids": null,
     "from_dt": "2025-09-01T00:00:00Z",
     "to_dt": "2025-09-10T00:00:00Z",
     "max_results": 200,
     "include_private_metrics": false
   }'

5 UI에서 조회
   http://localhost:8501
   기간, 키워드, 채널 ID로 필터

비공개 지표
본인 채널의 OAuth가 있는 경우 analytics_client.py를 사용해 일자별 watch time 등 수집 가능
타 채널의 비공개 지표는 제공되지 않음

운영 팁
과도한 from,to 범위는 쿼터를 소진
배치 상세 조회는 50개 단위
APScheduler는 매시 5분에 최근 1시간 범위로 자동 수집
