# 3대0 교보재 수집 사이트

YouTube에서 최근 7일 안에 올라와 조회수가 급등한 한국어 영상(아웃라이어)을 매일 수집하고, Streamlit 화면으로 보여줍니다.

## 1. 설치

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## 2. YouTube Data API 키 발급

1. Google Cloud 콘솔에서 프로젝트를 만듭니다.
2. "API 및 서비스" → "라이브러리"에서 **YouTube Data API v3**를 사용 설정합니다.
3. "사용자 인증 정보" → "사용자 인증 정보 만들기" → **API 키**를 만듭니다.
4. `.env.example` 파일을 복사해 `.env`로 이름을 바꾸고, `YOUTUBE_API_KEY=` 뒤에 발급받은 키를 붙여 넣습니다.

## 3. 첫 수집 실행

```
run_collect.bat
```

실행이 끝나면 `data\trend.db`에 결과가 저장되고, 로그는 `data\collect.log`에 남습니다.

## 4. 사이트 보기

```
.venv\Scripts\streamlit run app.py
```

브라우저에서 표시되는 주소(보통 `http://localhost:8501`)로 접속합니다.

## 5. 매일 00:00 자동 수집

관리자 권한 명령 프롬프트에서 아래 명령을 실행합니다. `<경로>`는 이 프로젝트 폴더의 실제 위치로 바꿉니다.

```
schtasks /Create /TN "3대0 교보재 수집" /TR "\"<경로>\run_collect.bat\"" /SC DAILY /ST 00:00
```

PC가 00:00에 꺼져 있어도 나중에 실행되도록 설정합니다.

1. 작업 스케줄러를 열고 "3대0 교보재 수집" 작업을 더블클릭합니다.
2. **설정** 탭에서 "예약된 시작 시간을 놓친 경우 가능한 빨리 작업 시작"을 체크합니다.
3. **조건** 탭에서 절전 모드를 쓰려면 "작업을 실행하기 위해 절전 모드 해제"를 체크합니다.

PC가 완전히 꺼져 있으면 수집이 되지 않습니다. 절전 모드는 위 3번 설정을 했을 때만 괜찮습니다.

## 6. API 한도 규칙

- YouTube Data API의 일반 한도는 **하루 3,000 단위**가 상한이며, 코드가 호출 전에 이 한도를 검사합니다.
- `search.list` 검색은 별도 계산으로 **하루 80회**까지만 호출합니다.
- 같은 날 다시 실행하면 사용량이 합산됩니다.
- 실제 사용량은 `data\collect.log`의 `units_used` 값에서 확인합니다.
- 이 사이트 전용 Google Cloud 프로젝트/API 키를 따로 쓰세요. 같은 키를 쓰는 다른 앱의 호출은 코드의 한도 검사에 잡히지 않습니다.
- `data\trend.db`를 지워서 사용량을 "초기화"하지 마세요. 그날의 사용 기록이 사라져 한도 검사가 무력해집니다.
- 수집이 비정상 종료되면 `data\collect.log`(오류 기록)와 `data\collect_console.log`(콘솔 출력)를 확인합니다.
- Google Cloud 콘솔의 할당량 페이지에서 검색 호출이 일반 한도를 같이 쓰는 것으로 보이면 `trend\quota.py`의 `SEARCH_UNITS_FROM_MAIN` 값을 `0`에서 `100`으로 바꿉니다.

## 7. 자막 수집 주의

자막은 전체 TOP 40개만 2초 간격으로 가져옵니다. YouTube가 IP를 막으면(`IpBlocked`) 그날은 자막을 건너뛰고 나머지 수집은 계속하며, 보통 몇 시간~하루 뒤 풀립니다. 수집을 연달아 여러 번 돌리지 마세요.
