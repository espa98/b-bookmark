# BookMark 진행 상황

기준일 2026-12-28

## 1. 지금 상태

| 항목 | 내용 |
|---|---|
| 공개 주소 | https://b-bookmark.vercel.app (운영 중) |
| 서버 | Vercel `espa99/b-bookmark`, 서울 지역(`icn1`) |
| 데이터베이스 | Supabase PostgreSQL, 서울 리전 |
| 수집 | Vercel 예약 실행이 15분마다 `/api/collect` 호출(최대 15분쯤 늦을 수 있음) |
| 웹 프레임워크 | FastAPI |
| 테스트 | 124개 통과 |
| 의견 남기기 | 배포함(2026-12-28). 로그인한 화면에서의 확인은 아직 |
| 로그인 필수·내 서재 | 배포함(2026-12-28) |
| 등록한 블로그 주인 확인·내 블로그 화면 정리 | 배포함(2026-12-28). 실제 계정 확인은 아직 |
| 로그인 계정 연결 | 배포함(2026-12-28). 실제 계정으로 연결 시험은 아직 |
| 블로거 로그인 | 배포함. 구글·카카오 로그인 확인(2026-12-28), 네이버 로그인 확인(2026-12-28) |
| 앱 설치 | PWA. Android는 Chrome "앱 설치", iPhone은 Safari "홈 화면에 추가" |

```
휴대전화/PC ──> Vercel (FastAPI: web.py) ──> Supabase (PostgreSQL)
                        ▲
          15분마다 예약 실행 (/api/collect)
```

## 2. 진행한 일

| 순서 | 한 일 | 비고 |
|---|---|---|
| 1 | 모바일 앱 방법 검토 | 이미 PWA라서 배포만 하면 설치 가능 |
| 2 | Flask → FastAPI | waitress → uvicorn |
| 3 | SQLite → Supabase | 모든 테이블에 RLS 적용, 공개 정책 없음 |
| 4 | Vercel 지원 | `app.py`, `vercel.json` 추가. 횟수 제한은 DB로, 로그인 열쇠는 `SESSION_SECRET`으로 |
| 5 | 배포 | 첫 배포 실패 뒤 `vercel.json`에 `framework: fastapi` 추가 |
| 6 | 운영자 로그인 | `ADMIN_PASSWORD` 등록 |
| 7 | 웹 화면 승인 | 확인 대기 블로그의 글 제목을 보고 승인 |
| 8 | 예전 SQLite 데이터 이전 | 블로그 5곳, 글 28편, 클릭 1건을 **확인 대기**로 옮김(공개 사이트에 안 보임) |
| 9 | 파일 정리 | 시제품 `Codex/`, 조사 폴더 `RSS-Check/`, 예전 SQLite 파일, 캐시, 배포 문서의 Linux·Railway 절차, 쓰지 않는 Docker 설정 파일 3개 삭제. 초대 후보 18곳은 `Docs/초대후보_블로그.txt`로 옮김 |
| 10 | 블로거 로그인 | 구글·카카오·네이버, 내 블로그 메뉴 수정·내리기. `blogs.owner` 칸 추가. 배포함 |
| 11 | 로그인 필수와 내 서재 | 로그인 화면, 전체 모음/내 서재, 담기·빼기·주소로 추가, 사용자별 저장 글. `shelf` 표와 `private` 상태 추가(서버가 켜질 때 자동 적용). 배포함 |

## 3. 설정

Vercel 운영(Production) 환경 변수입니다. 값은 Vercel 화면에서만 관리하고 문서나 채팅에 적지 않습니다.

| 이름 | 용도 |
|---|---|
| `DATABASE_URL` | Supabase Transaction pooler 주소(포트 6543) |
| `SESSION_SECRET` | 로그인 쿠키 서명 |
| `CRON_SECRET` | 예약 수집 호출 확인 |
| `ADMIN_PASSWORD` | 운영자 비밀번호(12자 이상, 짧으면 사이트가 열리지 않음) |
| `PUBLIC_URL` | RSS와 로그인 리디렉션에 쓰는 주소 |
| `GOOGLE_`·`KAKAO_`·`NAVER_` + `CLIENT_ID`·`CLIENT_SECRET` | 로그인(구글·카카오·네이버 등록함. `BookMark/README.md` 참고) |

내 PC의 `.env`에는 `DATABASE_URL`(Session pooler, 포트 5432)이 있습니다. **운영과 같은 DB이므로 PC에서 한 작업은 공개 사이트에 바로 반영됩니다.**

## 4. 자주 하는 작업

모두 `D:\Vibe_Coding\B-BookMark\BookMark` 폴더에서 합니다.

| 하려는 일 | 방법 |
|---|---|
| PC에서 실행 | `start.cmd` |
| 테스트 (Docker는 테스트 DB와 백업에만 씀) | `docker start bookmark_testdb` 뒤 `.\.venv\Scripts\python.exe -m unittest` |
| 배포 | `vercel deploy --prod` |
| 블로그 승인 | 사이트 맨 아래 **운영자 로그인** → 블로그 탭 → **승인** |
| 차단·숨김 | `.\.venv\Scripts\python.exe admin.py`(명령 목록이 나옴) |
| 예약 수집 확인 | `vercel schedules executions list collect` |
| 백업 | 배포 문서의 "백업" (무료 요금제는 자동 백업 없음) |

## 5. 문서

| 파일 | 내용 |
|---|---|
| `BookMark/README.md` | 실행, 설정, 구성 |
| `Docs/B-BookMark_기획서.md` | 목적과 범위 |
| `Docs/B-BookMark_배포방법.md` | 배포, 백업 |
| `Docs/B-BookMark_진행상황.md` | 이 문서 |
| `Docs/초대후보_블로그.txt` | 비공개 시험에 초대할 후보(동의 전) |

## 6. 남은 일

**주소를 널리 알리기 전에**
- [x] 수집 제외 요청 연락처(espa98@gmail.com)와 본인 확인 방법 (기획서 5.7)
- [x] 개인정보 안내 (화면 맨 아래 "개인정보 안내 · 수집 제외 요청")
- [ ] 동의받은 블로그만 등록
- [ ] 확인 대기 중인 블로그 5곳에 동의 요청. 받으면 **승인**, 받지 못하면 `admin.py block 번호`(그때까지 수집은 계속됨)
- [ ] Vercel Hobby 요금제의 비상업적 용도 제한 확인

**로그인 필수·내 서재 배포**
- [x] 배포 전에 DB 백업과 복구 시험(`D:\Vibe_Coding\B-BookMark-backup`)
- [ ] 구글 앱의 게시 상태 확인(테스트 상태면 등록한 테스트 사용자만 로그인될 수 있음)
- [ ] 배포 후 로그인, 담기, 주소로 추가 확인

**블로거 로그인 켜기**
- [x] 구글·카카오 개발자 화면에서 앱 만들고 리디렉션 주소 등록
- [ ] 네이버 앱 만들고 리디렉션 주소 등록
- [x] 구글·카카오 열쇠 등록 후 배포
- [ ] 네이버 열쇠 등록 후 배포
- [x] 구글 계정으로 로그인과 주인 확인 시험(네이버 블로그, 2026-12-28)
- [x] 카카오 계정으로 로그인 시험(2026-12-28)
- [x] 네이버 계정으로 로그인 시험(2026-12-28)
- [ ] 네이버 로그인 검수

**확인하지 못한 것**
- [ ] 공개 사이트에서 실제 블로그 등록
- [ ] 공개 사이트에서 운영자 로그인 상태의 승인
- [ ] 휴대전화에 설치

**정리**
- [ ] 중복 Vercel 프로젝트 `b-bookmark-94bp` 삭제
- [ ] GitHub 저장소 `espa98/b-bookmark` 처리. **공개** 상태. 2026-12-28에 동의받지 않은 블로그 목록과 이름을 뺀 이력으로 올림. **PC의 `main`을 그대로 올리지 않음**
- [x] PC 폴더의 버전 관리(git) 시작(2026-12-27). PC에는 원격 저장소를 연결하지 않음

**나중에**
- [ ] 웹 화면의 거절·차단 단추
- [ ] Google Play 등록(PWABuilder, `assetlinks.json` 필요), App Store 검토
