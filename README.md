# 치또치 — 재고 감시 · 네이버페이 결제 Task

**계정 하나 = Chrome 창 하나 = Task 하나.** Task마다 자기 계정 창을 화면 밖(보이지 않게)에 띄워
로그인 → 감시 → Add to cart → Processing order까지 자동으로 진행하고,
**네이버페이 비밀번호 키패드가 뜨면 그 창만 화면에 띄워 사용자가 직접 입력**합니다.
(Setting → `결제 확장 자동 켜기`에 간편비밀번호를 넣어 두면, 사용자가 설치한 확장 프로그램(easyPay)이 대신 입력합니다.)
결과는 Complete / Decline으로 표시하고 디스코드로 알립니다.

## 범위

- 스토어: PlayShop (카페24, `playshop.co.kr`) / Tune (Shopify, `tune.kr` — 로그인·결제 화면은 실제 계정으로 아직 미확인) / Kasina / 무신사(무신사페이) / KREAM (`kream.co.kr` — 즉시 구매, 결제는 직접)
- 결제: 네이버페이 (Setting에서 로그인한 네이버 계정 하나를 모든 Task가 씀)
- 계정 로그인: 화면 없이(헤드리스), 실패하면 창을 띄워 직접 로그인 → 성공하면 창이 닫힘
- 프록시: Task별 선택, 네이버 주소는 항상 local
- 확장 프로그램: Setting에서 고른 폴더(예: easyPay_New)를 봇의 모든 Chrome 창에 설치
- 실행 환경: Windows PC, 설치된 Chrome, Python 3.14 + Playwright + Tkinter

## 업데이트 (깃허브)

**Setting → 업데이트**에 저장소(예: `ddochi88/chittochi`)와 깃허브 토큰(비공개 저장소일 때, Contents 읽기 전용)을 넣고 `저장`.
켤 때마다 저장소의 `VERSION`을 확인해 더 높으면 자동으로 받아 적용하고 다시 시작합니다. `지금 확인`으로 바로 확인할 수도 있습니다.
Task·계정·프록시·웹훅·로그인 정보·로그·`.venv`는 그대로이고, 이전 프로그램 파일은 `_backup/v버전/`에 남습니다.
새 버전에서 없어진 `.py` 파일은 지웁니다. 업데이트가 잘못됐으면 `이전 버전으로`로 되돌릴 수 있습니다 (자동 업데이트는 꺼짐).
실행 중인 Task가 있으면 업데이트하지 않습니다. 버전은 `VERSION` 파일, 바뀐 내용은 `CHANGELOG.md`.

## AI 연결 (무료, 선택)

[Ollama](https://ollama.com)를 설치하고 명령 프롬프트에서 `ollama pull qwen3:4b`(약 2.5GB) → Setting → **AI 연결**에서 `사용` 체크 → `연결 테스트`.
PC 안에서 돌아서 요금이 없고 데이터가 밖으로 나가지 않습니다. 그래픽카드가 없으면 답 하나에 몇 초~수십 초 걸리므로,
감시·결제 속도에는 쓰지 않고 막혔을 때의 도우미로만 씁니다. 보안문자(CAPTCHA) 풀기에는 쓰지 않습니다.

## 웹 화면 (Streamlit)

`치또치_웹.bat`을 실행하면 브라우저에 http://localhost:8501 이 열립니다. (`--server.address 127.0.0.1`이라 이 PC에서만 접속됨)
상품 URL·아이디·패스워드·구매 희망 시간을 넣고 `+ 생성` → Task 표에서 진행 상황을 봅니다. 엔진·설정 파일은 Tkinter 화면과 같으니 **둘을 동시에 켜지 마세요.**
직접 실행: `.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1`

## Stealth

`stealth.py`가 봇이 띄우는 모든 Chrome 창에서 Playwright의 자동화 표시(자동화 제어 안내줄, navigator.webdriver, HeadlessChrome UA)를 일반 Chrome처럼 맞춥니다.
웹 화면 사이드바에서 끄고 켤 수 있습니다(`config.json`의 `"stealth"`). 보안문자(CAPTCHA)는 우회하지 않습니다.

## 실행

자세한 사용법은 [GUIDE.md](GUIDE.md)를 보세요. 다른 PC에서는 `chittochi_setup.bat`을 먼저 한 번 실행합니다.

1. `치또치.bat` 실행
2. **Setting**: Task 알림 웹훅(필수)·구매 성공 웹훅(선택) → `저장`, `네이버 로그인`으로 네이버페이 계정 연결
3. **Account**: 스토어 선택 → `아이디:비밀번호` 입력 → `+ 계정 추가` → 이름 칸 더블클릭해 이름 (로그인은 Task가 함)
4. **Proxy** (선택): `host:port[:아이디:비밀번호]` 추가 → 테스트
5. **Tasks**: `+ New Task` → 스토어·상품 링크·(사이즈)·계정·(그룹·프록시·발매 예정) → `+ 생성` → `▶ 시작` 또는 `Start All`

## 화면

| 메뉴 | 내용 |
|---|---|
| 상단 상태줄 | CPU · MEM(봇+Chrome) · 시계 · 서버 시각 동기화(±ms) · running · actionable(키패드 대기) |
| Tasks | Show Stats(단계별 Task 수), GROUPS, Task 표(스토어·상품 링크·프록시·발매 예정·상태·계정 이름·동작 `▶ 시작/■ 정지 · ✎ 수정 · ✕ 삭제`), 검색, Start/Stop All, 전체 삭제, New/Edit Task 창, Task 로그 폴더 |
| Account | STORES → 계정 목록(#·아이디·비밀번호·계정 창 상태·`▶ 실행`·이름), 계정 추가/삭제, 전체 로그인 |
| Proxy | 프록시 목록(주소·인증·사용 Task 수·테스트·이름), 추가/삭제/테스트 |
| Setting | 네이버페이 계정(네이버 로그인·연결 해제), 확장 프로그램, Task 알림·구매 성공 웹훅(테스트 가능), 봇 정보, 로그 폴더 |

## 기능

| 기능 | 내용 |
|---|---|
| Task | 스토어·상품 링크·계정·그룹·발매 예정·결제수단. 태스크 수량으로 여러 계정에 한 번에 생성. Task마다 따로 시작/정지/수정/삭제, 같은 계정은 동시 실행 안 함 |
| 단계 표시 | 로그인 → 감시 → Add to cart → Processing order → Complete / Decline(이유) |
| 감시 | 구매 가능 / 예약 주문 가능 / 품절 / 확인 실패. 주기 최소 30초, 실패가 이어지면 최대 8배 |
| 발매 예정 | 10분 전·1분 전 알림, 발매 시각에 즉시 확인 |
| 결제 (PlayShop) | 바로 구매(장바구니 합치기 물음은 취소) → `/order/orderform.html`에서 네이버페이 항목 클릭·선택 확인(`addr_paymethod=naverpay`)·전체 동의(`#allAgree`) → `#btn_payment` → 같은 탭이 `m.pay.naver.com`으로 → `동의하고 결제하기` → 키패드가 뜨면 창을 화면에 띄움 → 직접 입력(또는 확장 프로그램) → 완료/실패 판별 (10분 제한) |
| 속도 | 미리 로그인했으면 로그인 생략, 상품 페이지 응답 즉시 판별(0.1초 간격), Task 창은 쇼핑몰 이미지·글꼴 차단. PlayShop 상품 페이지 → 결제하기 직전 약 3초 |
| 결제 (Tune) | 사이즈 선택 → Add to Cart → Checkout Now → /checkout 일반결제·네이버페이 → 결제하기 → 키패드 단계는 위와 같음 |
| 계정 로그인 | Task가 시작할 때 화면 없이 로그인 (이미 로그인돼 있으면 건너뜀). Account는 저장만 |
| 프록시 | Task별 지정, 표에는 local 또는 앞 3자리. 네이버 주소(`.naver.com`, `.pstatic.net` 등)는 항상 프록시 우회(local) |
| 확장 프로그램 | 설치된 Chrome에 개발자 도구 명령(`Extensions.loadUnpacked`)으로 모든 창에 설치 — 설치만 하고 조작하지 않음 |
| 창 | 화면 밖에서 진행(팝업 포함), 키패드 단계에서만 화면에 나타남 |
| 알림 | Task 웹훅: 재고 발견·발매 알림·키패드 입력 요청·Decline·연속 실패 / 구매 웹훅: Complete |
| 로그 | Task가 끝나면 `logs/tasks/날짜/시각_스토어_계정_상품_결과.log`로 저장, 그 밖은 `logs/날짜.log` |
| 구매 기록 | Task 결과 한 줄씩 `logs/history.csv`. Tasks → `📊 기록`에서 스토어별 성공률·결제창까지 걸린 시간·최근 기록 |

## 포함하지 않는 것

- 봇 코드가 직접 키패드를 누르는 것 — 사용자가 직접 입력하거나, 사용자가 설치한 확장 프로그램(easyPay)이 처리합니다.
  `결제 확장 자동 켜기`에 간편비밀번호를 저장하면 봇은 그 값을 확장 프로그램 설정에 써 넣기만 합니다
- PlayShop 옵션 자동 선택 — 옵션 상품은 Decline (Tune은 사이즈 지원)
- 네이버페이 외 결제 수단
- 30초보다 짧은 확인 주기

## 파일

| 파일 | 역할 |
|---|---|
| `sysinfo.py` | 상단 상태줄 값: CPU, 봇+Chrome 메모리, 네이버 서버 시각과의 차이 |
| `ai.py` | 무료 로컬 AI(Ollama) 연결: Decline 원인 설명, 상품 페이지 판별·버튼 도우미(결제 화면 제외), New Task 정보 채우기 |
| `updater.py` | 깃허브 저장소에서 새 버전 확인·적용·이전 버전으로 되돌리기 (사용자 데이터 보존, `_backup`에 이전 버전) |
| `history.py` | 구매 기록 `logs/history.csv` 쓰기·읽기·스토어별 요약 |
| `VERSION`, `CHANGELOG.md` | 버전 번호(업데이트 기준), 바뀐 내용 |
| `내크롬_연결모드.bat` | 치또치가 붙을 수 있는 크롬 켜기 (디버깅 포트 127.0.0.1:9222, 전용 프로필) |
| `app.py` | 웹 화면 (Streamlit): 새 Task·Task 표·설정·구매 기록 |
| `stealth.py` | 자동화 흔적 줄이기 (실행 옵션·페이지 스크립트) |
| `ui.py` | 화면 뼈대: 실행 시작점, 아이콘 메뉴, 상단 상태줄, 엔진 메시지 처리 |
| `ui_common.py` | 화면 공통: 테마·색·글꼴, 표시 문구, 위젯 도우미, Dialog |
| `ui_tasks.py` · `ui_accounts.py` · `ui_proxies.py` · `ui_settings.py` | Tasks(Create/Edit Task·Add Group·재고 보기) · Account · Proxy · Setting 화면 |
| `ui_history.py` | 구매 기록 창 |
| `engine.py` | 계정 창(화면 밖/화면) 관리, 로그인 상태 추적, Task 시작·정지·로그 저장, 네이버 로그인 쿠키 저장·연결 |
| `taskrun.py` | Task 하나의 단계 진행 (로그인 → 감시 → Add to cart → Processing order → Complete/Decline), 발매 알림 |
| `checkout.py` | 네이버페이 공통: 주문창 열기, `결제하기`, 키패드 찾기, 완료/실패 판별 |
| `monitor.py` | 감시 공통 값 (상태 이름, 접속 제한 코드, 실패 시 대기 시간) |
| `sites/playshop.py` | PlayShop 상태·로그인 판별, 자동 로그인, 네이버페이 구매 버튼, 주문 완료 판별 |
| `sites/musinsa.py` | 무신사 상태(사이즈별 품절)·로그인 판별, 통합계정 로그인, 옵션 선택·구매하기·주문서 무신사페이·결제하기 팝업, 주문 완료 판별 |
| `sites/kream.py` | KREAM 상태(품절·사이즈별 즉시 구매가·희망가) 판별, 이메일 로그인, 사이즈 선택·즉시 구매·주문/결제 화면까지 진행(결제는 직접), 주문 완료 판별 |
| `sites/kasina.py` | Kasina 상태·로그인 판별, 사이즈 선택·구매하기·네이버페이 진입 |
| `sites/tune.py` | Tune 상태 판별, 이메일 로그인, 사이즈 선택·Add to Cart·Checkout Now·네이버페이 진입, 주문 완료 판별 |
| `proxies.py` | 프록시 읽기·저장·확인, Chrome 프록시 설정(네이버 우회), 표시용 앞 3자리 |
| `accounts.py` | 스토어별 계정(`아이디:비밀번호`) 읽기·저장 |
| `release.py` | 발매 예정시간 계산 |
| `notify.py` | 디스코드 웹훅 전송 (Task 웹훅 / 구매 웹훅) |
| `logbook.py` | 날짜별 로그 파일 |
| `config.py` | 설정 읽기·저장, 입력값 확인, 버전·이름, **지원 스토어 목록(`SITES`)** |
| `config.json` | Task(상품) 목록·그룹 |
| `secrets.json`, `accounts.json`, `proxies.json`, `profiles/` | 웹훅 주소, **계정 비밀번호·이름**, **프록시 비밀번호**, 창별 Chrome 프로필·로그인 정보·네이버 쿠키(`profiles/naver_cookies.json`) — **절대 공유하지 마세요** |
| `chrome_profile/`, `session.json`, `profiles/monitor`, `profiles/watch_*`, `webhook.txt` | 예전 버전용. 지금은 쓰지 않음 (`webhook.txt`는 Task 웹훅이 비어 있을 때만 읽음) |

## 테스트

```
.venv\Scripts\python.exe -m pytest -q
```

설정·알림·발매 시간 계산·로그·계정·Task 단계 흐름(가짜 페이지)·네이버페이 결과 판별·계정 창/Task 관리·스토어별(PlayShop·Tune·Kasina·무신사·KREAM) 판별·업데이트·구매 기록 단위 테스트.
실제 사이트·결제는 테스트하지 않습니다.
