# 유튜브 신문

구독자 대비 조회수가 큰 한국어 급상승 영상(최근 7일 이내)을 매일 모아 보여 주는 정적 사이트입니다.

사이트 주소: `https://<아이디>.github.io/<저장소>/`

## 동작

- GitHub Actions가 매일 00:00(KST)에 YouTube에서 영상을 수집하고 그날의 판(JSON)을 만들어 GitHub Pages로 배포합니다.
- 지난 판은 사이트 위쪽 날짜 선택으로 다시 볼 수 있습니다.
- 수집 DB(`trend.db`)와 지난 판은 `data` 브랜치에 한 개의 커밋으로 보관되며 매일 덮어씁니다.

## 이슈

사이트 위쪽의 `교보재` | `이슈` 버튼으로 전환합니다. 이슈는 구독자 대비 배수와 상관없이 지금 많이 보는 영상(조회수 1만 이상)을 보여 줍니다.

- **많이 본**: 조회수가 큰 순서
- **급상승**: 하루 조회수 증가가 큰 순서. 직전 수집 때와의 차이를 날짜 수로 나눈 값이고, 직전 수집 뒤에 올라온 새 영상은 조회수를 업로드 후 지난 날수(최소 1일)로 나눕니다. 예전에 올라왔지만 수집하지 않았던 영상은 증가량을 알 수 없어 빠집니다.
- **대형 채널**: 구독자 100만 이상 채널의 영상을 조회수 순으로

## 처음 설정 (3단계)

1. 저장소 Settings → Secrets and variables → Actions에 `YOUTUBE_API_KEY`를 추가합니다. (Google Cloud에서 YouTube Data API v3를 켜고 API 키를 만듭니다. 이 사이트 전용 프로젝트/키를 쓰세요.)
2. Settings → Pages → Source를 **GitHub Actions**로 설정합니다.
3. Actions 탭에서 **daily** 워크플로를 수동 실행(Run workflow)합니다.

기존 `trend.db`가 있으면 첫 실행 전에 `scripts/seed_state.sh <trend.db 경로>`로 `data` 브랜치를 한 번 채워 두세요.

## 키워드 탭 편집 (topics.txt)

저장소의 `topics.txt`를 고치면 사이트에 `#탭이름` 탭이 생깁니다.

```
탭이름: 검색어1|검색어2
```

- 한 줄에 탭 하나입니다. `#`으로 시작하는 줄과 빈 줄은 무시합니다.
- 검색어의 `|`는 '또는'입니다. 예: `브이로그|vlog`
- 탭 1개당 검색을 3회(1일/3일/7일 구간) 사용합니다. 검색은 하루 80회 한도라서 탭은 최대 약 10개까지 권장합니다.
- 고친 내용은 다음 수집부터 반영됩니다.

## API 한도 규칙

- 하루 **3,000 단위**를 넘지 않도록 코드가 호출 전에 검사하고, `search.list` 검색은 **하루 80회**까지만 호출합니다.
- 실패한 호출을 다시 시도하지 않습니다. 한도에 닿으면 그날 수집은 거기서 멈추고 모은 것까지 저장·배포합니다.
- 같은 날 다시 실행하면 사용량이 합산됩니다. 사용량은 `trend.db`에 기록되므로 DB를 지우지 마세요.
- 실제 사용량은 Actions 로그의 `사용량: units=...` 줄에서 확인합니다.
- Google Cloud 콘솔의 할당량 페이지에서 검색 호출이 일반 한도를 같이 쓰는 것으로 보이면 `trend/quota.py`의 `SEARCH_UNITS_FROM_MAIN` 값을 `0`에서 `100`으로 바꿉니다.

## 로컬에서 돌리기

```
pip install -r requirements.txt
cp .env.example .env        # YOUTUBE_API_KEY 입력
python -m trend.collect
python -m trend.export --out archive
```

사이트를 직접 보려면(선택) `site/index.html`과 `archive/`를 `data/`라는 이름으로 한 폴더에 모아 `python -m http.server`로 엽니다.

```
mkdir -p _site && cp site/index.html _site/ && cp -r archive _site/data
python -m http.server -d _site
```

지난 판 전체를 한 번에 만들려면 `python -m trend.export --all`을 씁니다.
