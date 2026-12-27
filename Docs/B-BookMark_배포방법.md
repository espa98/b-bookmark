# BookMark 배포 방법

작성일 2026-12-27 · 대상 폴더 `B-BookMark/BookMark`

Vercel(서울 지역)에 배포하고 데이터는 Supabase에 저장합니다. 2026-12-27에 이 방법으로 https://b-bookmark.vercel.app 을 배포했습니다. 데이터베이스 준비는 `BookMark/README.md`의 "준비: 데이터베이스"를 따릅니다.

## 1. 공개하기 전에 할 일

- [ ] **동의 없이 등록한 블로그 5곳 정리:** 예전 데이터는 Supabase에 "확인 대기"로 옮겨 두었으므로, 본인 동의를 받은 곳만 승인합니다.
- [ ] 수집 제외 요청을 받을 연락처와 본인 확인 방법(기획서 5.7)
- [ ] 개인정보 안내(클릭 수만 세고, 남용 방지용 IP 주소는 알아볼 수 없게 바꿔 DB에 잠시(최대 하루) 둠)
- [ ] 원본에서 삭제된 글 확인 방법(지금은 `admin.py hide`로 직접 숨김)

## 2. Vercel에 배포하기

서울 지역(`icn1`), 함수 제한 시간, 15분마다의 수집은 `BookMark/vercel.json`에 이미 정해져 있습니다. 수집은 한 번에 4분까지만 하고 남은 블로그는 다음 차례에 가져옵니다.

Hobby(무료) 요금제는 개인의 비상업적 용도로 제한됩니다. 가입 전에 [약관](https://vercel.com/docs/limits/fair-use-guidelines)을 확인하세요.

### 2.1 로그인과 프로젝트 연결 (PowerShell)

```powershell
cd D:\Vibe_Coding\B-BookMark\BookMark
npm i -g vercel@latest
vercel login
vercel link
```

### 2.2 환경 변수

`vercel env add 이름 production`을 실행하고, 값은 물어볼 때 붙여 넣습니다. 비밀값은 명령줄이나 파일에 적지 않습니다. Vercel은 `.env` 파일을 쓰지 않습니다.

| 이름 | 값 |
|---|---|
| `DATABASE_URL` | Supabase **Connect → Transaction pooler** 주소(포트 6543) 뒤에 `?sslmode=require` |
| `SESSION_SECRET` | 무작위 글자 |
| `CRON_SECRET` | 위와 다른 무작위 글자 |
| `ADMIN_PASSWORD` | 운영자 비밀번호(12자 이상) |
| `PUBLIC_URL` | 배포 주소(예: `https://프로젝트.vercel.app`). RSS 링크에 씁니다. |

무작위 글자는 `python -c "import secrets; print(secrets.token_urlsafe(32))"`로 만듭니다. `BEHIND_PROXY`, `HOST`, `PORT`, `CLIENT_IP_HEADER`는 넣지 않습니다.

### 2.3 배포

```powershell
vercel --prod
```

변수를 바꾸면 다시 배포해야 적용됩니다.

### 2.4 확인

- [ ] 주소가 열리고 블로그를 등록하면 글이 보인다
- [ ] 운영자 로그인 뒤 블로그 탭에 **메뉴 수정**이 보인다
- [ ] `vercel schedules invoke collect`를 실행해도 오류가 없다
- [ ] 30분 뒤 `vercel schedules executions list collect`에 성공 기록이 있다
- [ ] 휴대전화에서 설치된다

### 2.5 운영

운영자 명령은 내 PC에서 실행합니다. 그 창에서만 운영 DB 주소를 `$env:DATABASE_URL`로 지정한 뒤 `.\.venv\Scripts\python.exe admin.py pending`처럼 씁니다.

### 백업

무료 요금제에는 자동 백업이 없습니다. Docker가 있는 내 PC의 PowerShell에서 가끔 받아 두고, 복구를 한 번 시험합니다. `접속주소`는 `.env`의 값입니다.

```powershell
docker run --rm -v "${PWD}:/backup" postgres:17-alpine pg_dump "접속주소" --schema=public --no-owner -f /backup/bookmark.sql
```

## 3. (시험용) 내 PC에서 휴대전화로 잠깐 열어 보기

임시 주소가 생기며, **주소를 아는 사람은 누구나 접속하고 블로그를 등록할 수 있습니다.** `.env`에 연결된 Supabase의 데이터가 그대로 보이므로 주소를 공유하지 말고, 시험이 끝나면 바로 끕니다.

1. 실행 중인 BookMark를 끕니다.
2. PowerShell 창에서 실행합니다.
   ```powershell
   cd D:\Vibe_Coding\B-BookMark\BookMark
   $env:BEHIND_PROXY='1'; .\.venv\Scripts\python.exe run.py
   ```
3. 다른 PowerShell 창에서 실행합니다.
   ```powershell
   winget install --id Cloudflare.cloudflared
   cloudflared tunnel --url http://127.0.0.1:8080
   ```
   설치 직후 명령을 찾지 못하면 창을 새로 엽니다.
4. 화면에 나온 `https://….trycloudflare.com` 주소를 휴대전화에서 엽니다.
5. 끝나면 두 창에서 `Ctrl+C`를 누릅니다.

임시 주소는 켤 때마다 바뀌고, PC를 끄면 접속되지 않습니다.
