# 유튜브 신문 — GitHub Pages 배포 설계 (2026-12-17)

## 의도
PC를 켜 두지 않아도 매일 자동 수집하고, 폰에서도 보는 공개 사이트. 이름은 "유튜브 신문". 지난 날짜의 판을 다시 볼 수 있어야 한다.

## 사용자가 정한 것
- GitHub Pages로 공개 배포 (데이터 공개 OK). API 키는 GitHub Secrets.
- 훅(자막) 기능 제거.
- 디자인: 시안 3 (흰색/회색 바탕, 카테고리 칩, 롱폼/쇼츠, 정렬, 업로드 기간, 최소 구독자, 라이브 숨김 버튼(기본 숨김), 1위 큰 카드, 순위 옆 수치 22px, 댓글 2줄 + 더보기, 날짜 선택).

## 접근 (사용자가 A 선택)
- A. 정적 페이지 1장 + 날짜별 JSON (선택) — 빌드 도구 없음, 폰에서 필터가 즉시 동작.
- B. React 등 프레임워크 — 이 규모엔 과함.
- C. Python이 HTML을 미리 다 생성 — 필터에 결국 JS 필요, 이점 없음.

## 구조 (Claude 결정)
- 수집은 기존 Python(`trend/`) 그대로, GitHub Actions에서 매일 15:00 UTC(= 00:00 KST) + 수동 실행.
- 상태 보관: `data` 브랜치(단일 커밋 강제 갱신)에 `trend.db`와 `archive/YYYY-MM-DD.json`, `archive/dates.json`.
- 배포: `site/index.html` + archive를 Pages 아티팩트로 올려 `actions/deploy-pages`로 배포.
- 한도: 기존 QuotaGuard(3,000단위/일, 검색 80회)가 DB에 남으므로 재실행해도 합산.
- 기존 PC의 trend.db를 data 브랜치 첫 내용으로 넣어 12/10~ 판을 이어 간다.
- Streamlit 화면(app.py)과 run_collect.bat은 제거(사이트가 대체). README는 GitHub 기준으로 다시 쓴다.
