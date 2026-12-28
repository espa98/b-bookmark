# BookMark

책을 읽고 쓴 한국 개인 블로그의 새 글을 모아 원본 블로그로 연결하는 서비스입니다.

## 준비: 데이터베이스

데이터는 Supabase(PostgreSQL)에 저장합니다. 처음 한 번만 접속 주소를 알려주면 됩니다.

1. [supabase.com](https://supabase.com)에서 프로젝트를 만듭니다.
2. 프로젝트 화면 위의 **Connect**에서 **Session pooler** 주소를 복사합니다.
3. 이 폴더에 `.env` 파일을 만들고 아래 한 줄을 넣습니다. `[YOUR-PASSWORD]` 자리에는 DB 비밀번호를 넣습니다.
   ```
   DATABASE_URL=postgresql://postgres.프로젝트ID:[YOUR-PASSWORD]@aws-0-지역.pooler.supabase.com:5432/postgres?sslmode=require
   ```

비밀번호에 `@ : / # ?` 같은 기호가 있으면 주소가 깨지므로, 영문과 숫자로 된 긴 비밀번호를 쓰는 편이 쉽습니다. `.env` 파일은 남에게 보내거나 올리지 않습니다. 테이블은 처음 실행할 때 자동으로 만들어지고, 공개 API로는 접근할 수 없게 RLS가 켜집니다.

## 실행

`start.cmd`를 두 번 누르면 브라우저가 열립니다. 주소는 보통 <http://127.0.0.1:8080/>이고, 다른 프로그램이 쓰고 있으면 8081처럼 다음 번호로 열리며 창에 표시됩니다. 처음 실행할 때 이 폴더 안에 필요한 패키지(FastAPI, uvicorn, psycopg)를 설치합니다. 끝낼 때는 창에서 `Ctrl+C`를 누릅니다.

이 상태에서는 내 PC에서만 열립니다. 인터넷에 공개하려면 항상 켜져 있는 서버와 HTTPS 설정이 따로 필요합니다.

## 메뉴

피드는 모든 글, 북토크·작가만남·독서모임·큐레이션·창작체험은 그 메뉴로 등록한 블로그의 글을 보여줍니다. 등록할 때 블로그의 분류(또는 제목에 들어가는 말)마다 메뉴를 고릅니다. 한 블로그의 글을 여러 메뉴에 나눠 올릴 수 있고, 한 글이 두 분류에 속하면 두 메뉴에 모두 보입니다. 올린 글은 모두 피드에도 보입니다. 메뉴별 RSS는 `/rss.xml?board=talk`(`author`, `club`, `curation`, `craft`)입니다.

블로그 탭의 **메뉴 수정** 단추로 등록한 블로그의 규칙을 고칠 수 있습니다. 서버를 켠 PC에서 `127.0.0.1`이나 `localhost`로 접속하면 바로 보이고, 그 밖에서는 `ADMIN_PASSWORD`를 정한 뒤 화면 맨 아래 **운영자 로그인**을 해야 보입니다. 고친 규칙에서 빠진 글은 지우지 않고 가려 두며, 다시 포함하면 돌아옵니다. 책 글이 3편 미만이라 확인 대기가 된 블로그는 같은 화면에서 올라갈 글을 보고 **승인** 단추로 공개합니다.

## 로그인과 내 서재

로그인 열쇠가 하나라도 있으면 **로그인해야 메인 화면이 열립니다.** 열쇠가 없으면 로그인 없이 열리고 내 서재는 보이지 않습니다. `/about`과 RSS는 로그인 없이 볼 수 있습니다.

- **전체 모음:** 글쓴이가 직접 등록한 블로그. 모두에게 같습니다.
- **내 서재:** 사용자마다 다릅니다. 전체 모음에서 담거나 **주소로 추가**합니다. 글쓴이가 등록하지 않은 블로그는 담은 사람에게만 보이고, 아무도 담지 않으면 지웁니다.

## 의견

로그인한 사용자는 메뉴의 **의견**에서 요청·오류를 남기고 처리 상태와 답변을 봅니다. 본인과 개발자만 볼 수 있습니다. 개발자는 사이트 맨 아래 **운영자 로그인**을 한 뒤 같은 창의 **받은 의견**에서 상태를 바꾸고 답변합니다. 이메일을 받지 않으므로 알림은 보내지 않고, 작성자가 들어오면 메뉴에 **새 답변**이 표시됩니다.

## 블로거 로그인

블로거는 구글·카카오·네이버로 로그인해 **내 블로그**에서 자기 블로그의 메뉴를 고치거나 내릴 수 있습니다. 주인 확인은 화면에 나온 확인 문구를 블로그 새 글에 올리면 RSS에서 확인합니다. 회원 번호만 받고 이름과 이메일은 받지 않습니다.

구글·카카오·네이버는 서로 다른 사용자로 시작합니다. **내 블로그** 창의 **로그인 연결**에서 다른 곳을 연결하면 어느 쪽으로 들어와도 같은 회원이 됩니다. 이미 쓰던 계정을 연결하면 확인한 뒤 서재, 블로그 주인, 의견을 합치며, 연결을 해제해도 다시 나뉘지 않습니다. 새 리디렉션 주소를 등록할 필요는 없습니다.

열쇠를 넣은 곳의 로그인 단추만 보이고, 하나도 없으면 로그인 기능이 꺼지고 **내 블로그** 단추가 숨습니다. 각 개발자 화면에서 앱을 만들고 아래 주소를 리디렉션(Callback) 주소로 등록합니다. `서비스주소`는 `PUBLIC_URL`과 같아야 합니다.

| 곳 | 개발자 화면 | 리디렉션 주소 | 환경 변수 |
|---|---|---|---|
| 구글 | [Google Cloud Console](https://console.cloud.google.com/apis/credentials)의 OAuth 클라이언트(웹) | `서비스주소/login/google/callback` | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` |
| 카카오 | [Kakao Developers](https://developers.kakao.com)에서 카카오 로그인 켜기 | `서비스주소/login/kakao/callback` | `KAKAO_CLIENT_ID`(REST API 키), `KAKAO_CLIENT_SECRET` |
| 네이버 | [네이버 개발자센터](https://developers.naver.com/apps)의 네이버 로그인 | `서비스주소/login/naver/callback` | `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET` |

Vercel에서는 `SESSION_SECRET`도 있어야 합니다. 네이버는 검수를 받기 전에는 앱에 등록한 테스트 계정만 로그인할 수 있습니다.

## 휴대전화와 앱 설치

화면은 휴대전화, 태블릿, PC 폭에 맞춰 바뀝니다. Chrome이나 Edge의 주소창에 있는 설치 단추로 앱처럼 설치할 수 있고, 연결이 끊기면 마지막으로 받은 글을 보여줍니다. 설치와 오프라인 기능은 `localhost`, `127.0.0.1` 또는 HTTPS에서만 동작하므로, 휴대전화에서 쓰려면 HTTPS로 배포해야 합니다.

## 구성

| 파일 | 하는 일 |
|---|---|
| `run.py` | 웹 서버와 수집기를 함께 켜고 브라우저 열기 |
| `ports.py` | 다른 프로그램과 겹치지 않게 포트 열기 |
| `app.py` | Vercel 배포용 진입점(설정은 `vercel.json`) |
| `web.py` | 화면, 등록, RSS, 클릭 집계 |
| `auth.py` | 블로거 로그인(구글·카카오·네이버) |
| `collector.py` | 30분마다 새 글 수집(큰 피드는 1시간, 실패하면 최대 하루까지 간격을 늘림) |
| `feeds.py` | 블로그 주소에서 RSS 찾기, 읽기, 발췌, 책 글 고르기 |
| `store.py` | 데이터 저장(Supabase PostgreSQL) |
| `admin.py` | 운영자 명령. `.venv\Scripts\python.exe admin.py`를 실행하면 목록이 나옴 |
| `static/` | 화면 파일 |

시험은 `.venv\Scripts\python.exe -m pip install -r requirements-dev.txt`를 한 번 실행한 뒤 `.venv\Scripts\python.exe -m unittest`로 실행합니다. 테스트는 Supabase가 아니라 내 PC의 PostgreSQL에서만 돌며, Docker가 켜져 있어야 합니다.

```powershell
# 처음 한 번
docker run -d --name bookmark_testdb -e POSTGRES_PASSWORD=test -p 127.0.0.1:54399:5432 postgres:17-alpine
# 그다음부터
docker start bookmark_testdb
```

## 설정(환경 변수)

| 이름 | 뜻 | 기본값 |
|---|---|---|
| `HOST`, `PORT` | 여는 주소 | `127.0.0.1`, `8080` |
| `PUBLIC_URL` | RSS에 적을 서비스 주소 | 접속한 주소 |
| `DATABASE_URL` | PostgreSQL 접속 주소(`.env` 파일에 넣어도 됨) | 없음(필수) |
| `BEHIND_PROXY` | 앞에 HTTPS 서버를 둘 때 `1` | 꺼짐 |
| `SESSION_SECRET` | 로그인 열쇠를 만드는 무작위 글자(32자 이상). Vercel에서 로그인을 쓰면 필수 | 켤 때마다 새로 |
| `CRON_SECRET` | 예약 수집(`/api/collect`) 암호. 없으면 호출 거부 | 없음 |
| `ADMIN_PASSWORD` | 운영자 비밀번호(12자 이상) | 없음(로그인 꺼짐) |
| `CLIENT_IP_HEADER` | 앞단 서버가 접속 주소를 알려주는 헤더 | 없음 |

## 공개하기 전에 남은 일

수집 제외 요청과 본인 확인, 운영자 화면, 개인정보 안내, 삭제된 글 확인, 서버 배포와 백업. 자세한 내용은 `Docs`의 기획서 5장과 6장에 있습니다.
