# 3대0 교보재 영상 분석 사이트 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 매일 24:00에 최근 7일 한국어 유튜브 영상 중 구독자 대비 조회수가 큰 "교보재"를 모아, 카테고리 탭별 트렌드 키워드와 TOP10, 영상 상세 분석을 보여주는 로컬 사이트를 만든다.

**Architecture:** `trend/` 패키지의 수집 파이프라인(`python -m trend.collect`)이 YouTube Data API v3를 `requests`로 호출하고, 모든 호출은 하루 3,000단위 하드 상한을 지키는 `QuotaGuard`를 거친다. 결과와 분석은 SQLite(`data/trend.db`)에 저장하고, Streamlit `app.py`는 DB를 읽기만 한다. Windows 작업 스케줄러가 매일 00:00에 수집을 실행한다.

**Tech Stack:** Python 3.11+, requests, sqlite3(표준), kiwipiepy, youtube-transcript-api>=1.0, streamlit, python-dotenv, tzdata(Windows zoneinfo용), pytest.

**Spec:** `docs/superpowers/specs/2026-12-10-trend-site-design.md`

## Global Constraints

- **API 일반 한도 하루 3,000 단위를 절대 넘기지 않는다.** 모든 호출은 호출 *전에* 검사, 실패·재시도 호출도 센다. 같은 날 재실행 시 합산.
- 한도의 "하루" = `America/Los_Angeles` 날짜. 데이터 스냅샷의 "하루"(`snap_date`) = `Asia/Seoul` 날짜.
- search.list: 별도 버킷, 하루 최대 80회. `SEARCH_UNITS_FROM_MAIN = 0` 상수(옛 정책이 확인되면 100으로 바꿔 일반 한도에서도 차감).
- 대상: 최근 7일 이내 업로드, 한국어(audio lang `ko*` 또는 제목 한글 비율 ≥ 0.3), 장르 무관.
- 노이즈 컷 기본값: 구독자 ≥ 1,000, 조회수 ≥ 10,000. 쇼츠 = 길이 ≤ 180초.
- 배수 = views / subscribers. 하루 평균 배수 = 배수 / max(경과시간h/24, 1). 기본 정렬 = 하루 평균 배수.
- 상세 대상 = 카테고리별 하루평균배수 TOP10 ∪ 전체 TOP10. 댓글 relevance 최대 2페이지(예산 부족 시 1페이지). 훅 = 첫 30초 자막.
- AI/LLM 사용 없음. 외부 접속·로그인 없음. DE_project 무관.
- API 키는 `.env`의 `YOUTUBE_API_KEY`. DB 경로는 env `TREND_DB`(기본 `data/trend.db`).

## Review Focus

1. 같은 날 수집을 두 번 돌리거나 호출이 실패·재시도되어도 일반 한도 합계가 3,000을 넘지 않아야 한다 → Task 2 테스트.
2. 구독자 비공개/0인 채널 영상 → 배수 None, 랭킹에서 빠지고 에러 없음 → Task 4 테스트.
3. 댓글 사용 중지 영상(403 `commentsDisabled`) → 빈 댓글로 계속 진행 → Task 3 테스트.
4. 자막 없음·자막 도구 에러/차단 → 훅 None, 화면에 "자막 없음" → Task 5, Task 7 테스트.
5. 자정에 PC가 꺼져 오전에 늦게 돌거나 하루 두 번 돔 / DB가 비어 있음 → 같은 `snap_date` 덮어쓰기(멱등), 앱은 가장 최근 스냅샷 표시, 빈 DB면 안내 문구 → Task 6, Task 7 테스트.

---

## 감독·워커 진행 방식 (사용자 지정)

- 감독(메인 세션)이 Task 하나씩 워커 서브에이전트에게 지시한다. 워커는 그 Task 본문과 이 문서의 Global Constraints만 받는다.
- 워커가 끝나면 **새 리뷰어 서브에이전트**가 아래 채점표로 100점 만점 점수를 매긴다.

| 항목 | 배점 | 기준 |
|---|---|---|
| 스펙 일치 | 35 | Task 요구·Interfaces 이름/타입 그대로, Global Constraints 위반 없음 |
| 테스트 | 25 | Task의 테스트 전부 존재·통과, `pytest` 전체 green |
| 한도 안전 | 15 | API 호출이 전부 QuotaGuard 경유, 상한 우회 경로 없음 (해당 없는 Task는 만점) |
| 엣지 케이스 | 15 | Review Focus 중 해당 항목 처리 |
| 단순함·가독성 | 10 | 요청 안 한 기능·추상화 없음, 읽기 쉬움 |

- **통과: 90점 이상 + pytest 전체 통과 + "한도 안전" 15점 만점.** 미달이면 리뷰어의 감점 사유를 워커에게 돌려 수정 → 재채점 반복. 3회 실패 시 감독이 사용자에게 보고.
- 점수와 사유는 `docs/superpowers/plans/scores.md`에 Task별로 기록.

---

## File Structure

```
youtube_project/
  requirements.txt
  .env.example            # YOUTUBE_API_KEY=
  .gitignore              # .env, data/
  trend/__init__.py
  trend/db.py             # SQLite 스키마·읽기/쓰기
  trend/quota.py          # QuotaGuard (하드 상한)
  trend/youtube.py        # API 클라이언트 (requests)
  trend/analyze.py        # 한국어 판별, 배수, 키워드, 갈리는 댓글, 특징, 랭킹
  trend/transcript.py     # 첫 30초 자막
  trend/collect.py        # 매일 수집 파이프라인 + main
  app.py                  # Streamlit 화면
  run_collect.bat         # 작업 스케줄러용
  README.md
  tests/...
```

---

### Task 1: 프로젝트 뼈대 + DB

**Files:**
- Create: `requirements.txt`, `.env.example`, `.gitignore`, `trend/__init__.py`, `trend/db.py`
- Test: `tests/test_db.py`

**Interfaces:**
- Produces:
  - `connect(path: str | None = None) -> sqlite3.Connection` — `path` 없으면 env `TREND_DB` 또는 `data/trend.db`, 폴더 생성, `row_factory=sqlite3.Row`, 스키마 생성(IF NOT EXISTS).
  - 테이블:
    - `videos(video_id PK, channel_id, title, description, tags_json, category_id, published_at TEXT ISO-UTC, duration_sec INT, audio_lang, thumbnail_url)`
    - `video_stats(video_id, snap_date, views, likes, comments, PK(video_id, snap_date))`
    - `channels(channel_id PK, title, subscribers INT NULL)`
    - `details(video_id PK, snap_date, keywords_json, top_comments_json, divided_json, hook_text NULL, features_json)`
    - `daily_keywords(snap_date, category_id, keyword, count, PK(snap_date, category_id, keyword))` — 전체는 `category_id='all'`
    - `categories(category_id PK, title)`
    - `quota_usage(quota_day PK, units INT, searches INT)`
  - `upsert_video(conn, v: dict)`, `upsert_stats(conn, video_id, snap_date, views, likes, comments)`, `upsert_channel(conn, channel_id, title, subscribers: int | None)`, `upsert_category(conn, category_id, title)`, `save_detail(conn, video_id, snap_date, keywords, top_comments, divided, hook_text, features)` (리스트/딕트는 JSON 저장), `replace_daily_keywords(conn, snap_date, category_id, items: list[tuple[str, int]])` (해당 날짜·카테고리 삭제 후 삽입).
  - `recent_video_ids(conn, since_iso: str) -> list[str]` — `published_at >= since_iso`.
  - `latest_snap_date(conn) -> str | None`
  - `snapshot_rows(conn, snap_date: str) -> list[dict]` — 그 날짜 stats가 있는 영상에 videos·channels·categories(title as category_title)·details(있으면) 조인한 dict 목록. JSON 컬럼은 파싱해 반환.
  - `daily_keywords(conn, snap_date, category_id) -> list[tuple[str, int]]` (count 내림차순)

- [ ] **Step 1: 테스트 작성** — `test_connect_creates_schema(tmp_path)`(7개 테이블 존재), `test_upsert_stats_is_idempotent`(같은 video_id·snap_date 두 번 → 행 1개, 마지막 값), `test_snapshot_rows_joins_detail_and_channel`(subscribers·category_title·keywords 리스트 포함), `test_snapshot_rows_without_detail`(details 없으면 `keywords`가 None), `test_replace_daily_keywords`(두 번 저장 → 마지막 것만), `test_latest_snap_date_empty`(None).
- [ ] **Step 2: 실패 확인** — `pytest tests/test_db.py -v` → FAIL (모듈 없음)
- [ ] **Step 3: 구현** — 위 Interfaces 그대로. requirements: `requests`, `kiwipiepy`, `youtube-transcript-api>=1.0`, `streamlit`, `python-dotenv`, `tzdata`, `pytest`.
- [ ] **Step 4: 통과 확인** — `pytest tests/test_db.py -v` → PASS
- [ ] **Step 5: 커밋** — `git add -A && git commit -m "feat: project skeleton and sqlite db"`

---

### Task 2: QuotaGuard (하드 상한)

**Files:**
- Create: `trend/quota.py`
- Test: `tests/test_quota.py`

**Interfaces:**
- Consumes: `db.connect`, 테이블 `quota_usage`
- Produces:
  - 상수: `DAILY_UNIT_CAP = 3000`, `DAILY_SEARCH_CAP = 80`, `SEARCH_UNITS_FROM_MAIN = 0`, `COSTS = {"videos": 1, "channels": 1, "commentThreads": 1, "videoCategories": 1, "search": SEARCH_UNITS_FROM_MAIN}`
  - `class QuotaExceeded(Exception)`
  - `class QuotaGuard(conn, unit_cap=DAILY_UNIT_CAP, search_cap=DAILY_SEARCH_CAP, now=lambda: datetime.now(timezone.utc))`
    - `quota_day() -> str` — `now()`를 `America/Los_Angeles`로 변환한 날짜 `YYYY-MM-DD`
    - `units_used() -> int`, `searches_used() -> int`, `remaining_units() -> int`, `remaining_searches() -> int`
    - `spend(method: str) -> None` — 비용 = `COSTS[method]`; `units_used + 비용 > unit_cap`이거나 (search이고 `searches_used + 1 > search_cap`)이면 `QuotaExceeded` (기록 안 함). 아니면 DB에 즉시 기록·commit 후 반환. 알 수 없는 method는 `KeyError`.

- [ ] **Step 1: 테스트 작성**
  - `test_spend_blocks_at_cap`: `unit_cap=3`에서 videos 3번 OK, 4번째 `QuotaExceeded`, `units_used()==3`.
  - `test_cap_survives_new_guard_same_day`: 가드 A로 2,999 사용 → 같은 conn·같은 시각의 새 가드 B에서 `spend("videos")` OK, 다음 호출 `QuotaExceeded`. (재실행 합산)
  - `test_new_pt_day_resets`: `now`를 PT 날짜가 바뀐 시각으로 → `units_used()==0`. 한국 시각 2026-12-11 00:00(=UTC 12-10 15:00, PT 12-10 07:00)과 한국 2026-12-11 17:30(PT 12-11 00:30)이 서로 다른 `quota_day`.
  - `test_search_cap_and_bucket`: search 80번 OK, 81번째 `QuotaExceeded`; `SEARCH_UNITS_FROM_MAIN=0`이면 `units_used()==0`.
  - `test_spend_recorded_before_call`: `spend` 후 예외가 나도(호출 실패 가정) 사용량은 이미 기록됨 — `spend` 직후 새 conn으로 읽어도 반영.
- [ ] **Step 2: 실패 확인** — `pytest tests/test_quota.py -v` → FAIL
- [ ] **Step 3: 구현** — `zoneinfo.ZoneInfo("America/Los_Angeles")`. upsert는 `INSERT ... ON CONFLICT(quota_day) DO UPDATE`.
- [ ] **Step 4: 통과 확인** — `pytest tests/test_quota.py -v` → PASS
- [ ] **Step 5: 커밋** — `git commit -am "feat: hard daily quota guard"`

---

### Task 3: YouTube API 클라이언트

**Files:**
- Create: `trend/youtube.py`
- Test: `tests/test_youtube.py`

**Interfaces:**
- Consumes: `QuotaGuard.spend(method)`, `QuotaExceeded`
- Produces: `class YouTube(api_key: str, guard: QuotaGuard, session=requests)` — base `https://www.googleapis.com/youtube/v3/`, 타임아웃 20초, **재시도 없음**(재시도도 단위를 쓰므로).
  - `_get(endpoint: str, method: str, params: dict) -> dict` — 반드시 `guard.spend(method)` 먼저, 그다음 요청. HTTP 오류면 `YouTubeError(status, reason)` (reason = 응답 `error.errors[0].reason`).
  - `search_ids(category_id: str | None, after: datetime, before: datetime, page_token: str | None = None) -> tuple[list[str], str | None]` — `part=id, type=video, regionCode=KR, relevanceLanguage=ko, order=viewCount, maxResults=50, publishedAfter/Before`(RFC3339 Z), category 있으면 `videoCategoryId`.
  - `most_popular_ids(pages: int = 2) -> list[str]` — `videos?chart=mostPopular&regionCode=KR&part=id&maxResults=50`; `YouTubeError`면 `[]`.
  - `videos(ids: list[str]) -> list[dict]` — 50개씩, `part=snippet,statistics,contentDetails`; 원본 item dict 반환.
  - `channels(ids: list[str]) -> dict[str, dict]` — 50개씩, `part=snippet,statistics`; `{channel_id: {"title", "subscribers": int | None}}` (`hiddenSubscriberCount`면 None).
  - `comments(video_id: str, pages: int = 2) -> list[dict]` — `commentThreads part=snippet order=relevance maxResults=100 textFormat=plainText`; `[{"text", "likes"}]`; 403 `commentsDisabled`면 `[]`.
  - `categories() -> list[tuple[str, str]]` — `videoCategories regionCode=KR hl=ko`, `assignable` 인 것만.

- [ ] **Step 1: 테스트 작성** (가짜 session: `get(url, params, timeout)`이 미리 준 응답 반환·호출 기록)
  - `test_every_call_spends_first`: guard `unit_cap=0` → `videos(["a"])`가 `QuotaExceeded`, session 호출 0회.
  - `test_videos_batches_50`: 120개 id → session 3회, 사용 3단위.
  - `test_channels_hidden_subscribers`: `hiddenSubscriberCount: true` → `subscribers is None`.
  - `test_comments_disabled_returns_empty`: 403 + reason `commentsDisabled` → `[]`, 1단위 사용.
  - `test_most_popular_error_returns_empty`: 404 → `[]`.
  - `test_search_params`: 파라미터에 `regionCode=KR`, `order=viewCount`, `publishedAfter` 이 Z로 끝남, category None이면 `videoCategoryId` 없음.
- [ ] **Step 2: 실패 확인** — `pytest tests/test_youtube.py -v` → FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인** — `pytest tests/test_youtube.py -v` → PASS
- [ ] **Step 5: 커밋** — `git commit -am "feat: youtube api client behind quota guard"`

---

### Task 4: 분석 함수

**Files:**
- Create: `trend/analyze.py`
- Test: `tests/test_analyze.py`

**Interfaces:**
- Produces:
  - `is_korean(title: str, audio_lang: str | None) -> bool` — `audio_lang`이 `ko`로 시작하면 True; 아니면 글자(공백·숫자·기호 제외) 중 한글 비율 ≥ 0.3.
  - `parse_duration(iso: str) -> int` — `PT1H2M3S` → 3723; 없거나 `P0D`면 0.
  - `metrics(views: int, likes: int | None, comments: int | None, subs: int | None, published_at: datetime, now: datetime) -> dict` — 키 `ratio, daily_ratio, comment_ratio, like_ratio, age_days`; subs가 None/0이면 `ratio`·`daily_ratio` None; views 0이면 비율 None.
  - `extract_keywords(texts: list[str], top: int = 10) -> list[tuple[str, int]]` — kiwipiepy `NNG`/`NNP`, 2글자 이상, `STOPWORDS`(모듈 상수: 영상, 오늘, 진짜, 사람, 생각, 구독, 좋아요, 댓글, 채널 등) 제외, 빈도순.
  - `DIVIDE_PATTERNS` = `["vs", "VS", "파", "반대", "찬성", "무조건", "아니지", "아님", "에 한 표", "갈린다"]`; `divided_comments(comments: list[str], limit: int = 5) -> tuple[int, list[str]]` — 패턴 포함 댓글 수와 예시. `파`는 단어 끝(`\S+파(\s|$)`) 매칭만.
  - `features(title: str, duration_sec: int, published_at: datetime, category_title: str) -> dict` — `title_len, has_question, has_number, has_vs, is_short (≤180), duration_sec, upload_hour_kst, category`.
  - `SORTS = {"하루평균배수": "daily_ratio", "배수": "ratio", "조회수": "views", "댓글비율": "comment_ratio", "좋아요비율": "like_ratio"}`
  - `rank(rows: list[dict], sort: str = "하루평균배수", max_age_days: int = 7, shorts: str = "all", min_subs: int = 1000, min_views: int = 10000, category_id: str | None = None, limit: int = 10, now: datetime | None = None) -> list[dict]` — rows는 `db.snapshot_rows` 형식; 각 row에 `metrics` 결과를 합쳐 반환; 정렬 키가 None인 row 제외; `shorts` ∈ `all|exclude|only`.
  - `trend_keywords(per_video: list[list[tuple[str, int]]], top: int = 15) -> list[tuple[str, int]]` — 키워드가 등장한 **영상 수** 기준, 2개 이상 영상에 나온 것만.

- [ ] **Step 1: 테스트 작성**
  - `test_is_korean`: `("짜장 vs 짬뽕", None)` True, `("Best goals 2026", None)` False, `("MV", "ko")` True.
  - `test_parse_duration`: `"PT1H2M3S"`→3723, `"PT45S"`→45, `"P0D"`→0.
  - `test_metrics_hidden_subs`: subs None → `ratio is None and daily_ratio is None`, 예외 없음.
  - `test_metrics_daily_ratio`: views 20000, subs 1000, 48시간 전 → ratio 20, daily_ratio 10; 6시간 전 → daily_ratio 20 (최소 1일).
  - `test_rank_filters_and_sorts`: 구독자 500 영상 제외, 8일 된 영상 제외, `shorts="exclude"`면 150초 영상 제외, subs None 영상 제외, daily_ratio 내림차순, limit 지킴.
  - `test_extract_keywords`: `["짜장면 짬뽕 짜장면 영상"]` → 첫 항목 `("짜장면", 2)`, `"영상"` 없음.
  - `test_divided_comments`: `["난 짜장파", "부먹 반대", "맛있다"]` → 개수 2.
  - `test_trend_keywords`: 3개 영상 중 2개에 "연애" → 포함, 1개에만 있는 키워드 제외.
- [ ] **Step 2: 실패 확인** — `pytest tests/test_analyze.py -v` → FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인** — `pytest tests/test_analyze.py -v` → PASS
- [ ] **Step 5: 커밋** — `git commit -am "feat: analysis functions"`

---

### Task 5: 훅(첫 30초 자막)

**Files:**
- Create: `trend/transcript.py`
- Test: `tests/test_transcript.py`

**Interfaces:**
- Produces: `hook_text(video_id: str, seconds: int = 30, fetch=None) -> str | None` — `fetch` 기본은 `YouTubeTranscriptApi().fetch(video_id, languages=["ko"])`; 스니펫 중 `start < seconds`인 text를 공백으로 이어 반환; 빈 결과나 **어떤 예외든** None.

- [ ] **Step 1: 테스트 작성** — `test_hook_first_30s`(start 0/10/29/31 스니펫 → 31초 것 제외), `test_hook_error_returns_none`(fetch가 예외 → None), `test_hook_empty_returns_none`.
- [ ] **Step 2: 실패 확인** — `pytest tests/test_transcript.py -v` → FAIL
- [ ] **Step 3: 구현** — 스니펫은 `.text`, `.start` 속성(라이브러리 1.x `FetchedTranscriptSnippet`).
- [ ] **Step 4: 통과 확인** — PASS
- [ ] **Step 5: 커밋** — `git commit -am "feat: transcript hook text"`

---

### Task 6: 수집 파이프라인

**Files:**
- Create: `trend/collect.py`
- Test: `tests/test_collect.py`

**Interfaces:**
- Consumes: Task 1~5의 모든 Produces.
- Produces:
  - `BANDS = [(0, 1), (1, 3), (3, 7)]` (일 단위, 지금 기준 [after=now-hi, before=now-lo])
  - `plan_searches(category_ids: list[str], now: datetime, cap: int) -> list[tuple[str | None, datetime, datetime]]` — 먼저 `(None, band)` 3개, 이어서 `카테고리 × BANDS`; `cap` 초과분은 잘라냄.
  - `run(conn, yt, now: datetime | None = None, fetch_hook=hook_text) -> dict` — 반환 `{"snap_date", "candidates", "stored", "details", "units_used", "searches_used", "stopped_by_quota": bool}`.
  - `main() -> None` — `.env` 로드, 키 없으면 `SystemExit("YOUTUBE_API_KEY가 .env에 없습니다")`, `data/collect.log`에 요약 기록.
- `run` 순서 (각 단계에서 `QuotaExceeded`가 나면 `stopped_by_quota=True`로 표시하고 **이미 모은 데이터로 6~8단계는 계속**):
  1. `categories()` → `upsert_category`.
  2. `plan_searches(..., cap=guard.remaining_searches())` 순서대로 `search_ids` 1페이지씩; 남은 검색 횟수가 있으면 `(None, band)`의 2페이지. + `most_popular_ids()`.
  3. 후보 ∪ `recent_video_ids(now-7d)` → `videos()` → 업로드 7일 이내 & `is_korean`인 것만 `upsert_video` + `upsert_stats(snap_date)`.
  4. 저장된 영상 채널 → `channels()` → `upsert_channel`.
  5. `snapshot_rows` → `rank(..., limit=10)`을 전체 + 카테고리별로 → 상세 대상 집합(중복 제거).
  6. 댓글 페이지 수 = 2, 단 `guard.remaining_units() < 대상수 × 2`면 1; 대상마다 `comments` + `hook_text`.
  7. 대상마다 `extract_keywords(title + tags + description + 댓글)`, `divided_comments`, `features`, 좋아요순 상위 10 댓글 → `save_detail`.
  8. 전체·카테고리별 `trend_keywords` → `replace_daily_keywords`.
  - `snap_date` = `now`의 `Asia/Seoul` 날짜.

- [ ] **Step 1: 테스트 작성** (가짜 yt 객체: 실제 `QuotaGuard`를 쓰고 메서드마다 `guard.spend` 호출 후 고정 데이터 반환; fetch_hook은 람다)
  - `test_plan_searches_cap`: 카테고리 30개, cap 80 → 길이 80, 앞 3개 category None.
  - `test_run_stores_korean_recent_only`: 영어 제목 영상·8일 된 영상은 `videos` 테이블에 없음.
  - `test_run_is_idempotent_same_day`: 같은 `now`로 두 번 → `video_stats` 행 수 동일, `daily_keywords` 중복 없음.
  - `test_run_never_exceeds_cap`: guard `unit_cap=5` → 예외 없이 끝나고 `stopped_by_quota` True, `units_used <= 5`.
  - `test_run_hook_missing`: fetch_hook이 None → details.hook_text None, 나머지 저장됨.
  - `test_run_comment_pages_shrink`: 남은 단위가 대상×2보다 적으면 comments가 pages=1로 호출됨.
- [ ] **Step 2: 실패 확인** — `pytest tests/test_collect.py -v` → FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인** — `pytest -v` (전체) → PASS
- [ ] **Step 5: 커밋** — `git commit -am "feat: daily collect pipeline"`

---

### Task 7: Streamlit 화면

**Files:**
- Create: `app.py`
- Test: `tests/test_app.py`

**Interfaces:**
- Consumes: `db.connect, latest_snap_date, snapshot_rows, daily_keywords`, `analyze.rank, SORTS`.
- 화면 (스펙 6.4):
  - 제목 `오늘의 유튜브 신문 — {snap_date}`. 오늘 스냅이 아니면 "마지막 수집: {날짜}" 표시.
  - 빈 DB면 `st.info("아직 수집된 데이터가 없습니다. run_collect.bat을 실행하세요.")`만 표시.
  - `st.tabs(["전체", *영상이 있는 카테고리 title])`.
  - 탭 안: 트렌드 키워드 한 줄(`키워드(n)`), 정렬(SORTS 키)·업로드(1/3/7일)·쇼츠(포함/제외/만)·최소 구독자 입력(위젯 key에 탭 id 포함), `rank(...)` TOP10.
  - 영상 카드: `st.image(thumbnail)`, 하루평균배수·배수·경과일·채널(구독자)·조회수·댓글비율, 제목은 `https://youtu.be/{id}` 링크, `st.expander("상세")` 안에 TOP 키워드 / 많이 언급된 댓글 / 갈리는 댓글 / 영상 특징 / 훅(None이면 "자막 없음"; 상세 없으면 "상세 분석 대상 아님").

- [ ] **Step 1: 테스트 작성** (`streamlit.testing.v1.AppTest`, env `TREND_DB`를 tmp DB로)
  - `test_app_empty_db`: 예외 없음, info에 "아직 수집된 데이터가 없습니다" 포함.
  - `test_app_tabs_and_cards`: 카테고리 2개 데이터 → 탭 3개, 예외 없음, 마크다운에 영상 제목 포함.
  - `test_app_no_hook_shows_message`: hook None 영상 → "자막 없음" 텍스트 존재.
- [ ] **Step 2: 실패 확인** — `pytest tests/test_app.py -v` → FAIL
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인** — `pytest -v` → PASS
- [ ] **Step 5: 커밋** — `git commit -am "feat: streamlit newspaper ui"`

---

### Task 8: 스케줄러·README·실제 첫 실행

**Files:**
- Create: `run_collect.bat`, `README.md`

**Interfaces:**
- `run_collect.bat`: 자기 폴더로 `cd /d %~dp0`, `.venv\Scripts\python -m trend.collect`.
- README: 설치(`python -m venv .venv`, `pip install -r requirements.txt`), API 키 발급·`.env`, 작업 스케줄러 등록 명령
  `schtasks /Create /TN "3대0 교보재 수집" /TR "\"<경로>\run_collect.bat\"" /SC DAILY /ST 00:00` + "예약된 시작을 놓친 경우 가능한 빨리 실행" 체크 방법, 실행 `streamlit run app.py`, 한도 규칙 설명.

- [ ] **Step 1: 작성** — 두 파일 작성, `pytest -v` 전체 PASS 확인.
- [ ] **Step 2: 사용자 PC로 복사** — 전체를 `C:\Users\gonza\Desktop\youtube_project`에 반영.
- [ ] **Step 3: 사용자와 실제 첫 실행** — 사용자가 키 넣고 `run_collect.bat` 1회 실행 → `data/collect.log`의 units_used ≤ 3000 확인, `chart=mostPopular` 결과 수 확인.
- [ ] **Step 4: 검색 버킷 확인** — 사용자가 Google Cloud 콘솔 할당량 페이지에서 일반 한도 사용량이 로그의 units_used와 비슷한지 확인. 검색이 일반 한도에서 100씩 빠졌다면 `SEARCH_UNITS_FROM_MAIN = 100`으로 바꾸고 테스트 재실행.
- [ ] **Step 5: 커밋** — `git commit -am "docs: scheduler and readme"`
