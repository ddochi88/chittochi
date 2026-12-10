"""치또치 웹 화면 (Streamlit)

실행:  .venv\\Scripts\\python.exe -m streamlit run app.py --server.address 127.0.0.1
(또는 `치또치_웹.bat`) → 브라우저에서 http://localhost:8501

기존 Tkinter 화면(ui.py)과 같은 엔진(engine.py)·같은 설정 파일을 씁니다.
두 화면을 동시에 켜지 마세요. (config.json·accounts.json을 서로 덮어씀)
"""

import collections
import copy
import threading
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import streamlit as st

import accounts as acc
import importlib
import history
import config as cfg
import proxies as px
import release as rel
import servertime
import sysinfo
from engine import Engine
from logbook import LogBook
from notify import Notifier, is_discord_webhook
from taskrun import STAGES

BASE = Path(__file__).parent
CONFIG = BASE / "config.json"
AUTO = "자동 (링크로 판단)"
STAGE_ICONS = {"idle": "○", "check": "🔄", "login": "🔑", "monitor": "🔎", "cart": "🛒",
               "order": "💳", "complete": "✅", "decline": "❌", "stopped": "■"}


def guess_name(url: str) -> str:
    """상품 이름을 비웠을 때 링크에서 이름을 만듭니다. (ui.py와 같은 규칙)"""
    parts = [unquote(p) for p in urlparse(url).path.split("/") if p]
    lowered = [p.lower() for p in parts]
    if "product" in lowered:  # 카페24: /product/<상품이름>/<번호>/...
        after = parts[lowered.index("product") + 1:]
        if after and not after[0].isdigit() and after[0].lower() != "detail.html":
            return after[0].replace("-", " ").replace("_", " ").strip()[:40] or url
    skip = {"product", "products", "goods", "detail.html", "item", "items"}
    words = [p for p in parts if not p.isdigit() and p.lower() not in skip]
    if words:
        return words[-1].replace("-", " ").replace("_", " ").strip()[:40]
    number = parse_qs(urlparse(url).query).get("product_no", [""])[0] or (parts[-1] if parts else "")
    return f"상품 {number}" if number else url


class Backend:
    """Streamlit은 버튼을 누를 때마다 스크립트를 처음부터 다시 실행하므로,
    엔진(브라우저·Task)은 이 객체 하나에 담아 계속 살아 있게 합니다. (st.cache_resource)"""

    def __init__(self):
        self.lock = threading.Lock()
        self.logs = collections.deque(maxlen=300)
        self.logbook = LogBook(BASE / "logs")
        self.stages: dict[str, tuple[str, str, datetime]] = {}  # Task id → (단계, 메모, 시각)
        self.task_logs: dict[str, str] = {}
        self.naver = "out"
        self.notifier = Notifier(log=self.log)
        self.engine = Engine(BASE, emit=self.emit, log=self.log)
        self.engine.notifier = self.notifier
        self.clock_source = ""
        self.reload()
        threading.Thread(target=self.sync_clock_loop, daemon=True).start()

    def sync_clock_loop(self):
        """10분마다 서버 시각과의 차이를 재서 적용합니다 (발매 시각 계산·Task 로그가 서버 시각을 따름)."""
        import time as _time
        while True:
            offset, source = sysinfo.measure_offset_ms()
            if servertime.set_offset_ms(offset):
                self.clock_source = source
                self.log(f"서버 시각 맞춤: PC보다 {offset:+d}ms ({source}) — 이 차이를 적용합니다")
            else:
                self.log("서버 시각을 재지 못했습니다 — PC 시각으로 계속합니다")
            _time.sleep(10 * 60)

    def reload(self):
        """파일에서 설정·계정·웹훅을 읽어 엔진에 넣습니다."""
        self.config = cfg.load_config(CONFIG)
        self.accounts = acc.load(BASE)
        self.proxies = px.load(BASE)
        secrets = cfg.load_secrets(BASE)
        self.notifier.configure(secrets["monitor_webhook"], secrets["purchase_webhook"])
        self.engine.set_extension_auth(secrets["extension_license"], secrets["npay_pin"])
        self.engine.set_clean_interval(self.config["clean_interval_hours"])
        self.engine.set_stealth(self.config["stealth"])
        self.engine.run(self.engine.set_accounts(copy.deepcopy(self.accounts)))
        self.engine.run(self.engine.set_extensions(self.config["extensions"]))
        self.naver = self.engine.naver_state()

    # 엔진 스레드에서 불립니다
    def log(self, text: str):
        line = f"[{servertime.now():%H:%M:%S}] {text}"
        with self.lock:
            self.logs.appendleft(line)
        try:
            self.logbook.write(text)
        except Exception:
            pass

    def emit(self, kind, value=None):
        with self.lock:
            if kind == "task":
                task_id, stage, note = value
                self.stages[task_id] = (stage, note, datetime.now())
            elif kind == "task_end":
                task_id, path = value
                if path:
                    self.task_logs[task_id] = path
            elif kind == "naver":
                self.naver = value
            elif kind == "purchase":
                site, user_id, product, order = value
                self.logs.appendleft(f"[{datetime.now():%H:%M:%S}] 🎉 구매 성공: {product} · {user_id} {order or ''}")

    # 설정 파일
    def save_config(self):
        cfg.write_json(CONFIG, self.config)

    def all_tasks(self):
        """(사이트, Task) 목록"""
        return [(key, product) for key in cfg.SITES
                for product in self.config["sites"].get(key, {}).get("products", [])]

    def find_task(self, task_id):
        return next(((key, p) for key, p in self.all_tasks() if p.get("id") == task_id), (None, None))

    def stage_of(self, task_id):
        with self.lock:
            return self.stages.get(task_id, ("idle", "", None))

    # Task
    def ready_problem(self, site: str) -> str | None:
        if not self.notifier.webhooks.get("monitor"):
            return "사이드바에서 Task 알림 웹훅(디스코드)을 먼저 저장해 주세요."
        if cfg.payment_of(site) == "네이버페이" and self.engine.naver_state() != "in":
            return "사이드바에서 네이버페이용 네이버 계정에 먼저 로그인해 주세요."
        return None

    def start(self, task_id) -> str | None:
        site, product = self.find_task(task_id)
        if product is None:
            return "Task를 찾을 수 없습니다."
        problem = self.ready_problem(site)
        if problem:
            return problem
        with self.lock:
            self.stages[task_id] = ("check", "창 여는 중", datetime.now())
        task = {**copy.deepcopy(product), "site": site}
        proxy = copy.deepcopy(px.find(self.proxies, product.get("proxy")))
        self.engine.run(self.engine.start_task(task, copy.deepcopy(self.config["sites"][site]), proxy))
        return None

    def stop(self, task_id):
        self.engine.run(self.engine.stop_task(task_id))

    def delete(self, task_id):
        site, product = self.find_task(task_id)
        if product is None:
            return
        self.stop(task_id)
        self.config["sites"][site]["products"].remove(product)
        self.save_config()
        with self.lock:
            self.stages.pop(task_id, None)


@st.cache_resource
def backend() -> Backend:
    return Backend()


# ── 화면 ──────────────────────────────────────────────────────

st.set_page_config(page_title=f"{cfg.APP_NAME} {cfg.APP_VERSION}", page_icon="🛒", layout="wide")
app = backend()


@st.fragment(run_every=timedelta(seconds=1))
def sidebar_clock():
    if servertime.synced():
        st.metric("서버 시각", f"{servertime.now():%H:%M:%S}",
                  delta=f"PC보다 {servertime.offset_ms():+d}ms · {app.clock_source}", delta_color="off")
    else:
        st.metric("PC 시각 (서버 시각 확인 중…)", f"{datetime.now():%H:%M:%S}")


def sidebar():
    with st.sidebar:
        st.title(f"🛒 {cfg.APP_NAME}")
        st.caption(cfg.APP_VERSION)

        sidebar_clock()

        st.subheader("알림 (디스코드 웹훅)")
        secrets = cfg.load_secrets(BASE)
        with st.form("webhooks"):
            monitor = st.text_input("Task 알림 웹훅 *", value=secrets["monitor_webhook"], type="password")
            purchase = st.text_input("구매 성공 웹훅", value=secrets["purchase_webhook"], type="password")
            if st.form_submit_button("저장", width="stretch"):
                bad = [name for name, url in (("Task 알림", monitor), ("구매 성공", purchase))
                       if url.strip() and not is_discord_webhook(url.strip())]
                if bad:
                    st.error(f"{', '.join(bad)} 웹훅 주소가 디스코드 웹훅 형식이 아닙니다.")
                else:
                    cfg.save_secrets(BASE, {"monitor_webhook": monitor, "purchase_webhook": purchase})
                    app.notifier.configure(monitor.strip(), purchase.strip())
                    st.success("저장했습니다.")
        if st.button("🔔 Task 웹훅 테스트", width="stretch"):
            future = app.engine.run(app.notifier.send(f"✅ [{cfg.APP_NAME}] 연결 테스트입니다. ({cfg.APP_VERSION})"))
            try:
                ok = future.result(timeout=15)
            except Exception:
                ok = False
            (st.success if ok else st.error)("보냈습니다." if ok else "보내지 못했습니다. 주소를 확인해 주세요.")

        st.subheader("네이버페이 계정")
        state = app.engine.naver_state()
        st.markdown("● **로그인됨**" if state == "in" else "○ 로그인 필요")
        left, right = st.columns(2)
        if left.button("네이버 로그인", width="stretch"):
            app.engine.run(app.engine.naver_login())
            st.info("PC에 뜬 Chrome 창에서 네이버에 직접 로그인한 뒤, 이 화면을 새로고침하세요.")
        if right.button("연결 해제", width="stretch", disabled=state != "in"):
            app.engine.run(app.engine.naver_logout())
            st.rerun()

        st.subheader("내 크롬")
        if st.button("🔗 내 크롬 열기", width="stretch",
                     help="'내 크롬에서 실행' Task가 쓰는 창. 여기서 쇼핑몰에 한 번 로그인해 두면 유지됩니다. "
                          "내크롬_연결모드.bat으로 켠 크롬이 있으면 그 크롬에 연결합니다."):
            app.engine.run(app.engine.open_my_chrome())
            st.info("PC 화면에 내 크롬 창을 열었습니다.")

        st.subheader("브라우저")
        enabled = st.toggle("Stealth (자동화 흔적 줄이기)", value=bool(app.config.get("stealth", True)),
                            help="navigator.webdriver·'자동화 제어 중' 표시·HeadlessChrome UA를 일반 Chrome처럼 맞춥니다. "
                                 "다음에 여는 창부터 적용됩니다. 보안문자(CAPTCHA)는 우회하지 않습니다.")
        if enabled != app.config.get("stealth", True):
            app.config["stealth"] = enabled
            app.save_config()
            app.engine.set_stealth(enabled)
            st.toast("Stealth " + ("켬" if enabled else "끔") + " — 다음에 여는 창부터 적용")
        if st.button("파일에서 다시 읽기", width="stretch",
                     help="Tkinter 화면 등에서 설정 파일을 바꾼 뒤 누르세요."):
            app.reload()
            st.rerun()


def new_task_form():
    st.subheader("새 Task")
    st.caption("계정 하나 = Chrome 창 하나 = Task 하나. 시간을 정하면 그 전까지 감시하다가 "
               "구매 희망 시각 30초 전부터 2분 뒤까지 1.5초 간격으로 집중 확인하고, 구매 가능해지면 바로 결제를 진행합니다.")
    proxy_names = {"local": None} | {f"{p.get('name') or px.mask(p)}": p["id"] for p in app.proxies}
    with st.form("new_task", clear_on_submit=False):
        a, b = st.columns([3, 1])
        url = a.text_input("상품 URL *", placeholder="https://playshop.co.kr/product/... (무신사는 상품번호만 넣어도 됨)")
        store = b.selectbox("스토어", [AUTO] + [s["title"] for s in cfg.SITES.values()])
        a, b = st.columns(2)
        user_id = a.text_input("아이디 *", placeholder="쇼핑몰 아이디 (Tune은 이메일)")
        password = b.text_input("패스워드 *", type="password",
                                help="accounts.json에 저장됩니다. 이미 저장된 아이디면 비워 둬도 됩니다.")
        a, b, c = st.columns([1, 1, 1])
        use_time = a.checkbox("구매 희망 시간 지정", value=True)
        day = b.date_input("날짜", value=date.today(), min_value=date.today() - timedelta(days=1))
        clock = c.time_input("시각", value=(datetime.now() + timedelta(minutes=10)).time().replace(second=0, microsecond=0),
                             step=60)
        a, b, c, d, e = st.columns(5)
        size = a.text_input("사이즈", placeholder="예: 270 (없으면 비움)")
        name = b.text_input("상품 이름", placeholder="비우면 링크에서 만듦")
        max_price = c.text_input("희망가 (KREAM)", placeholder="예: 150000",
                                 help="이 가격 이하일 때만 구매합니다. KREAM에서만 씁니다.")
        interval = d.number_input("확인 주기(초)", min_value=cfg.MIN_INTERVAL, value=max(30, cfg.MIN_INTERVAL), step=5)
        proxy = e.selectbox("프록시", list(proxy_names), help="네이버 주소는 항상 local로 접속합니다.")
        a, b = st.columns(2)
        my_chrome = a.checkbox("내 크롬 창에서 실행", help="계정 창 대신 '내 크롬'(사이드바)에 새 창을 열어 진행합니다. 프록시는 쓰지 않습니다.")
        start_now = b.checkbox("생성 후 바로 시작", value=True)
        submitted = st.form_submit_button("+ 생성", type="primary", width="stretch")
    if not submitted:
        return

    # 확인
    site_key = next((k for k, s in cfg.SITES.items() if s["title"] == store), None)
    link = cfg.normalize_product(site_key, url) if site_key else url.strip()
    site_key = site_key or cfg.site_for(link)
    user_id = user_id.strip()
    errors = []
    if not site_key:
        errors.append("지원하지 않는 링크입니다. 지원: " + ", ".join(s["domain"] for s in cfg.SITES.values()))
    elif not cfg.is_product_url(site_key, link):
        errors.append(f"{cfg.site_title(site_key)} 상품 주소(https://{cfg.SITES[site_key]['domain']}/...)를 넣어 주세요.")
    saved = next((x for x in app.accounts.get(site_key, []) if x["id"] == user_id), None) if site_key else None
    if not user_id:
        errors.append("아이디를 넣어 주세요.")
    if not password and not saved:
        errors.append("패스워드를 넣어 주세요.")
    when = datetime.combine(day, clock) if use_time else None
    if when and when < servertime.now() - rel.LATE:
        errors.append("구매 희망 시간이 이미 10분 넘게 지났습니다.")
    if len(app.all_tasks()) >= cfg.MAX_TASKS:
        errors.append(f"Task는 최대 {cfg.MAX_TASKS}개입니다. 쓰지 않는 Task를 먼저 삭제해 주세요.")
    if site_key and not saved and len(app.accounts.get(site_key, [])) >= acc.MAX_ACCOUNTS:
        errors.append(f"{cfg.site_title(site_key)} 계정은 최대 {acc.MAX_ACCOUNTS}개입니다.")
    if site_key and any(p["url"] == link and p.get("account") == user_id and p.get("size", "") == size.strip()
                        for p in app.config["sites"][site_key]["products"]):
        errors.append("같은 계정·같은 링크·같은 사이즈의 Task가 이미 있습니다.")
    limit = max_price.replace(",", "").replace("원", "").strip()
    if site_key and not getattr(importlib.import_module(f"sites.{site_key}"), "PRICE_LIMIT", False):
        limit = ""
    if limit and not limit.isdigit():
        errors.append("희망가는 숫자로만 입력해 주세요. (예: 150000)")
    if errors:
        for error in errors:
            st.error(error)
        return

    # 저장
    if password:
        app.accounts[site_key] = acc.merge(app.accounts.get(site_key, []), [{"id": user_id, "password": password}])
        acc.save(BASE, app.accounts)
        app.engine.run(app.engine.set_accounts(copy.deepcopy(app.accounts))).result(timeout=10)
    product = {"id": uuid.uuid4().hex[:8], "name": name.strip() or guess_name(link), "url": link, "account": user_id}
    for key, value in (("size", size.strip()), ("proxy", "" if my_chrome else (proxy_names[proxy] or "")),
                       ("max_price", int(limit) if limit else ""), ("my_chrome", True if my_chrome else ""),
                       ("release_at", rel.format_release(when) if when else ""),
                       ("interval_seconds", int(interval) if int(interval) != 30 else 0)):
        if value:
            product[key] = value
    app.config["sites"][site_key]["products"].append(product)
    app.save_config()
    app.log(f"Task 추가: [{cfg.site_title(site_key)}] {product['name']} · {user_id}")
    st.success(f"Task를 만들었습니다: {product['name']}")
    if start_now:
        problem = app.start(product["id"])
        if problem:
            st.warning(f"만들었지만 시작하지 않았습니다 — {problem}")


@st.fragment(run_every=timedelta(seconds=2))
def task_table():
    tasks = app.all_tasks()
    running = sum(1 for _, p in tasks if app.engine.running(p["id"]))
    head, b1, b2 = st.columns([4, 1, 1])
    head.subheader(f"Tasks  ({len(tasks)}/{cfg.MAX_TASKS} · 실행 중 {running})")
    if b1.button("▶ Start All", width="stretch", disabled=not tasks):
        for _, product in tasks:
            if not app.engine.running(product["id"]):
                problem = app.start(product["id"])
                if problem:
                    st.error(problem)
                    break
    if b2.button("■ Stop All", width="stretch", disabled=not running):
        app.engine.run(app.engine.stop_all())
    if not tasks:
        st.info("아직 Task가 없습니다. 위에서 새 Task를 만들어 주세요.")
        return
    widths = [1, 3, 1.5, 1.6, 3, 1.4]
    for col, title in zip(st.columns(widths), ("스토어", "상품", "계정", "구매 희망", "상태", "")):
        col.markdown(f"**{title}**")
    for site, product in tasks:
        task_id = product["id"]
        stage, note, at = app.stage_of(task_id)
        live = app.engine.running(task_id)
        cols = st.columns(widths)
        cols[0].write(cfg.site_title(site))
        size = f" · {product['size']}" if product.get("size") else ""
        size += f" · ≤{product['max_price']:,}원" if product.get("max_price") else ""
        size += " · 🔗내 크롬" if product.get("my_chrome") else ""
        cols[1].markdown(f"[{product['name']}]({product['url']}){size}")
        cols[2].write(product.get("account", ""))
        cols[3].write(product.get("release_at") or "바로")
        text = f"{STAGE_ICONS.get(stage, '•')} {STAGES.get(stage, stage)}" + (f" — {note}" if note else "")
        if at and stage != "idle":
            text += f"  ·  {at:%H:%M:%S}"
        cols[4].write(text)
        go, rm = cols[5].columns(2)
        if go.button("■" if live else "▶", key=f"toggle_{task_id}", help="정지" if live else "시작"):
            if live:
                app.stop(task_id)
            else:
                problem = app.start(task_id)
                if problem:
                    st.error(problem)
        if rm.button("✕", key=f"del_{task_id}", help="삭제", disabled=live):
            app.delete(task_id)
            st.rerun()
    with st.expander("최근 기록"):
        with app.lock:
            st.code("\n".join(list(app.logs)[:60]) or "(아직 없음)", language=None)


def history_view():
    rows = history.load(BASE / "logs")
    with st.expander(f"📊 구매 기록 ({len(rows)}건 · logs/history.csv)"):
        if not rows:
            st.write("아직 기록이 없습니다. Task가 끝날 때마다(Complete·Decline·정지) 한 줄씩 쌓입니다.")
            return
        summary = history.summarize(rows)
        table = []
        for key, item in summary.items():
            table.append({
                "스토어": "전체" if key == "*" else cfg.site_title(key), "Complete": item["complete"],
                "Decline": item["decline"], "정지": item["stopped"],
                "성공률": f"{item['rate']:.0%}" if item["rate"] is not None else "-",
                "발견→결제창(중앙값)": f"{item['pay_median']:.1f}초" if item["pay_median"] is not None else "-",
                "가장 빠름": f"{item['pay_best']:.1f}초" if item["pay_best"] is not None else "-",
            })
        st.dataframe(table, hide_index=True, width="stretch")
        recent = [{"끝난 시각": r["ended_at"], "스토어": cfg.site_title(r["site"]), "상품": r["product"],
                   "계정": r["account"], "결과": r["result"], "어디까지": STAGES.get(r["reached"], r["reached"]),
                   "이유/주문번호": r["order"] or r["reason"]} for r in reversed(rows[-30:])]
        st.dataframe(recent, hide_index=True, width="stretch")


sidebar()
st.title("자동 구매 Task")
st.caption("결제 단계에서 네이버페이(또는 무신사페이) 비밀번호 키패드가 뜨면 그 Chrome 창이 PC 화면에 나타납니다. "
           "비밀번호는 직접 입력하거나 설치한 확장 프로그램이 입력합니다. KREAM은 결제 화면까지 가서 창을 띄우고, 결제는 직접 누릅니다.")
new_task_form()
st.divider()
task_table()
history_view()
