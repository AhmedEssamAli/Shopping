"""The app without a terminal or Telegram: launcher, background search, phone link, notifications, fees, savings."""
import asyncio
import base64
import json
import os
import sys
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from shopper import desktop, notify, panel, phone
from shopper.models import ItemRequest, Offer, PlatformFees, now_utc
from shopper.stats import spending
from shopper.store import Store
from shopper.watcher import Alert
from shopper.web import create_app, row_values
from test_browser_cdp import free_port
from test_memory import core
from test_saving import MILK, RICE, SHOPS, live, restart  # noqa: F401 - live is a fixture


# --- the launcher ---

def wait_for(ok, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if ok():
            return True
        time.sleep(0.2)
    return False


def test_launcher_starts_restarts_and_stops_the_server(tmp_path, monkeypatch):
    port = free_port()
    for k, v in {"SHOPPER_HOME": str(tmp_path), "WEB_PORT": str(port), "WEB_TOKEN": "k", "BROWSER_CDP_URL": "http://127.0.0.1:1",
                 "TELEGRAM_BOT_TOKEN": "", "WEB_BASE_URL": ""}.items():
        monkeypatch.setenv(k, v)
    s = desktop.load_settings()
    url = desktop.local_url(s)
    assert not desktop.ping(url)
    try:
        assert desktop.ensure_server(s) is None and desktop.ping(url)
        assert desktop.ensure_server(s) is None  # a second click on the icon starts no second server
        boot = httpx.get(f"{url}/ping", trust_env=False).json()["boot"]
        page = httpx.post(f"{url}/app/restart?t=k", trust_env=False)
        assert "Restarting shopper" in page.text and boot in page.text

        def new_boot():
            try:
                return httpx.get(f"{url}/ping", trust_env=False).json()["boot"] != boot
            except httpx.HTTPError:
                return False
        assert wait_for(new_boot)
    finally:
        httpx.post(f"{url}/app/stop?t=k", trust_env=False)
    assert wait_for(lambda: not desktop.port_taken(s))
    assert (tmp_path / "serve.log").read_text().count("shopper starts") == 2  # it did not come back after Stop


def test_keeper_restarts_after_a_crash_and_updates(tmp_path, monkeypatch):
    monkeypatch.setenv("SHOPPER_HOME", str(tmp_path))
    monkeypatch.setattr(desktop.time, "sleep", lambda s: None)
    updates = []
    monkeypatch.setattr(desktop, "update", lambda home: updates.append(1) or "pulled")
    script = ("import sys,pathlib;p=pathlib.Path(sys.argv[1]);n=len(p.read_text()) if p.exists() else 0;"
              "p.write_text('x'*(n+1));sys.exit([1,76,75,0][n])")
    assert desktop.keep([sys.executable, "-c", script, str(tmp_path / "n")]) == 0
    assert (tmp_path / "n").read_text() == "xxxx" and updates == [1]
    assert desktop.keep([sys.executable, "-c", "raise SystemExit(3)"]) == 3  # it gives up; the launcher shows the log


def test_update_keeps_the_old_version_when_it_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop, "REPO_ROOT", tmp_path)  # not a git folder
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    desktop.update(tmp_path)
    state = json.loads((tmp_path / "update.json").read_text())
    assert not state["ok"] and "still running" in state["text"]


def test_another_program_on_the_port_is_named(tmp_path, monkeypatch):
    import socket
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        monkeypatch.setenv("WEB_PORT", str(other.getsockname()[1]))
        monkeypatch.setenv("SHOPPER_HOME", str(tmp_path))
        assert "Another program uses port" in desktop.ensure_server(desktop.load_settings())


# --- a search that goes on by itself ---

async def test_search_goes_on_when_the_page_closes(live, monkeypatch):  # noqa: F811
    url, app = live
    gate, told = asyncio.Event(), []
    slow = app.adapters["seoudi"].search
    loop_of = {}

    async def search(q, limit=12):
        loop_of["loop"] = asyncio.get_running_loop()
        await gate.wait()
        return await slow(q, limit)
    app.adapters["seoudi"].search = search

    async def said(title, body, path, keep=True):
        told.append((title, path))
    app.notify = said
    async with httpx.AsyncClient(trust_env=False, base_url=url) as http:
        form = {"item": ["Juhayna milk 1L", "rice 5kg"], "max_orders": 2}
        r = await http.post("/compare?t=k", data=form)
        where = r.headers["location"]
        assert where.startswith("/wait/")
        assert (await http.post("/compare?t=k", data=form)).headers["location"] == where  # the same list twice is one search
        assert "Searching the shops" in (await http.get(where)).text and "Show the progress" in (await http.get("/?t=k")).text
        state = (await http.get(where.replace("?", "/state?"))).json()
        assert state["answered"] == 1 and state["shops"] == 2 and state["waiting"] == ["Seoudi"] and state["url"] is None
        job = next(iter(app.jobs.values()))
        job.started -= 60
        job.watched = 0  # the phone was locked a minute ago
        loop_of["loop"].call_soon_threadsafe(gate.set)
        for _ in range(100):
            if told:
                break
            await asyncio.sleep(0.05)
        assert told == [("Your comparison is ready", f"/r/{job.rid}")]
        done = await http.get(where)
        assert done.headers["location"] == f"/r/{job.rid}?t=k"
        assert (await http.get("/wait/gone?t=k")).status_code == 410 and (await http.get("/wait/gone")).status_code == 404


async def test_a_failed_search_says_so(tmp_path):
    app = core(tmp_path, SHOPS)

    async def boom(*a, **kw):
        raise RuntimeError("no net")
    app.run = boom
    job = app.start([MILK])
    await job.task
    assert "no net" in job.error and not job.running


async def test_a_shop_that_stops_answering_is_reported_once(tmp_path):
    app = core(tmp_path, SHOPS)
    good = app.adapters["seoudi"].search

    async def broken(q, limit=12):
        raise RuntimeError("closed")
    app.adapters["seoudi"].search = broken
    for _ in range(4):
        await app.run([RICE])
    assert [n[1] for n in app.store.notices()] == ["Seoudi did not answer 3 times"] and app.store.unseen() == 1
    page = TestClient(create_app(app)).get("/?t=k").text
    assert "Did not answer 4 times in a row" in page and "class=badge" in page
    app.adapters["seoudi"].search = good
    await app.run([RICE])
    assert "Did not answer" not in TestClient(create_app(app)).get("/?t=k").text


# --- fees, real totals, savings, price history ---

async def test_fees_typed_on_the_result_change_the_plan_and_stay(tmp_path):
    app = core(tmp_path, SHOPS)
    _, _, rid = await app.run([MILK, RICE])
    assert app.results[rid].best.total == 300 and len(app.results[rid].best.platforms) == 2
    c = TestClient(create_app(app))
    assert "Enter these fees now" in c.get(f"/r/{rid}?t=k").text
    page = c.post("/fees?t=k", data={"rid": rid, "shop": ["noon", "seoudi"], "delivery": ["35,5", "0"], "free": ["", ""],
                                     "service": ["", ""], "minimum": ["", ""]}).text
    assert app.results[rid].best.total == 320 and app.results[rid].best.platforms == ("seoudi",)
    assert "Fees not known" not in page and "Enter these fees now" not in page
    app = restart(tmp_path, old=app)
    assert app.settings.platforms["noon"].fees == PlatformFees(delivery_fee=35.5, verified=True)
    c = TestClient(create_app(app))
    row = {"shop": "noon", "free": "", "service": "", "minimum": ""}
    assert c.post("/fees?t=k", data={**row, "delivery": "abc"}).status_code == 400
    assert c.post("/fees?t=k", data={**row, "delivery": "", "minimum": "50"}).status_code == 400
    c.post("/fees?t=k", data={**row, "delivery": ""})  # emptied: not known again
    assert not app.settings.platforms["noon"].fees.verified


def test_money_is_read_as_people_type_it():
    assert [panel._money(x, "x") for x in ("35", "35.5", "35,5", "EGP 1,250.00", "1,250", "")] == [35, 35.5, 35.5, 1250, 1250, None]
    for bad in ("nan", "inf", "-1", "x"):
        with pytest.raises(Exception, match="must be a number"):
            panel._money(bad, "x")


async def test_done_and_paid_add_up_to_savings(tmp_path):
    app = core(tmp_path, SHOPS)
    _, _, rid = await app.run([MILK, RICE])  # 2 x 50 at noon + 200 at seoudi; everything at seoudi: 320
    c = TestClient(create_app(app))
    c.post(f"/r/{rid}/done?t=k", data={"shop": "seoudi"})
    assert spending(app.store.orders())["saved"] == 0  # one of two orders: not counted yet
    page = c.post(f"/r/{rid}/done?t=k", data={"shop": "noon"}).text
    assert "What did you really pay?" in page and spending(app.store.orders())["saved"] == 20
    page = c.post(f"/r/{rid}/paid?t=k", data={"shop": "noon", "paid": "110"}).text
    assert "value='110.00'" in page
    s = spending(app.store.orders())
    assert s["saved"] == 10 and s["month"]["spent"] == 310 and s["gap_pct"] == 10.0
    assert "EGP 10" in c.get("/?t=k").text
    c.post(f"/r/{rid}/done?t=k", data={"shop": "noon", "done": 0})
    assert len(app.store.orders()) == 1 and c.post(f"/r/{rid}/paid?t=k", data={"shop": "noon", "paid": "9"}).status_code == 410


async def test_plan_says_when_a_price_is_good(tmp_path):
    from datetime import timedelta
    app = core(tmp_path, SHOPS)
    result, _, _ = await app.run([RICE])
    offer = result.best.assignments[0].offer
    offer.sku = "r5"
    for days in (3, 2, 1):
        app.store.record_offers([Offer(offer.platform, offer.name, 250.0, offer.url, sku="r5", fetched_at=now_utc() - timedelta(days=days))])
    assert app.store.usual_price(offer) == (250.0, 250.0, 3)
    from shopper.report import _price_note
    note = lambda price: _price_note(Offer(offer.platform, offer.name, price, "u", sku="r5"), app.store.usual_price)  # noqa: E731
    assert "Lowest in 90 days" in note(200) and note(250) == "" and "Usually 250.00" in note(280)
    assert _price_note(Offer("noon", "other", 5, "u", sku="new"), app.store.usual_price) == ""


# --- watches and notifications without Telegram ---

async def test_watch_from_the_app_alerts_in_the_app(tmp_path, monkeypatch):
    from shopper import bot
    app = core(tmp_path, SHOPS)
    c = TestClient(create_app(app))
    assert c.post("/watch/add?t=k", data={"what": "rice 5kg", "target": "150"}).status_code == 200
    w = app.store.list_watches()[0]
    assert (w.chat_id, w.last_price) == (0, 200.0) and "Tells you at EGP 150.00" in c.get("/?t=k").text

    class Telegram:
        async def send_message(self, *a, **kw):
            raise AssertionError("made in the app, so not for Telegram")

    async def once(app_):
        return [Alert(0, "TARGET REACHED for “rice 5kg” (≤ 150.00)\nSeoudi: rice @ EGP 149.00\nhttps://s/1", "https://s/1", w.id)]
    monkeypatch.setattr(bot, "check_watches", once)
    task = asyncio.create_task(bot.watch_loop(app, type("B", (), {"bot": Telegram()})(), 999, 0))
    await asyncio.sleep(0.05)
    task.cancel()
    assert app.store.notices()[0][1:4] == ("TARGET REACHED for “rice 5kg” (≤ 150.00)", "Seoudi: rice @ EGP 149.00", "https://s/1")
    c.post("/watch/stop?t=k", data={"id": w.id})
    assert not app.store.list_watches()


def test_notification_encryption_matches_the_standard():
    """RFC 8291, appendix A: the published example, byte for byte."""
    from cryptography.hazmat.primitives.asymmetric import ec
    key = ec.derive_private_key(int.from_bytes(notify.unb64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
    out = notify.encrypt(b"When I grow up, I want to be a watermelon",
                         "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
                         "BTBZMqHH6r4Tts7J_aSIgg", key, notify.unb64("DGv6ra1nlYgDCS1FRnbzlw"))
    assert notify.b64(out) == ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6Tlz"
                               "AC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")


async def test_notifications_go_out_signed_and_dead_devices_go(tmp_path):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
    store = Store(tmp_path / "x.sqlite3")
    device = notify.b64(notify._point(ec.generate_private_key(ec.SECP256R1())))
    auth = notify.b64(os.urandom(16))
    store.add_device("https://push.test/live", device, auth)
    store.add_device("https://push.test/dead", device, auth)
    seen = []

    def answer(request):
        seen.append(request)
        return httpx.Response(410 if request.url.path == "/dead" else 201)
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        assert await notify.send(store, "Ready", "Best plan: EGP 300.00", "/r/x?t=secret", http) == 1
    assert [d["endpoint"] for d in store.devices()] == ["https://push.test/live"]
    assert b"300.00" not in seen[0].content and b"secret" not in seen[0].content  # the push service cannot read it
    token = seen[0].headers["authorization"].split("t=")[1].split(",")[0]
    head, claims, sig = token.split(".")
    raw = notify.unb64(sig)
    notify.server_key(store).public_key().verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")),
                                                 f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256()))
    assert json.loads(notify.unb64(claims))["aud"] == "https://push.test"


def test_notification_sign_up_refuses_bad_addresses(tmp_path):
    c = TestClient(create_app(core(tmp_path, SHOPS)))
    keys = {"p256dh": base64.urlsafe_b64encode(b"x" * 65).decode(), "auth": "AAAA"}
    for endpoint in ("http://127.0.0.1/x", "https://push.test/x"):
        assert c.post("/notify/on?t=k", json={"endpoint": endpoint, "keys": keys}).status_code == 400
    assert c.post("/notify/on", json={}).status_code == 404  # no access key


# --- the phone ---

STATUS = {"BackendState": "Running", "Self": {"DNSName": "pc.tail1.ts.net."}}
SERVE = {"Web": {"pc.tail1.ts.net:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8765"}}}}}


def fake_tailscale(monkeypatch, serve=None, on=(0, "")):
    monkeypatch.setattr(phone, "tailscale", lambda: "tailscale")

    def run(*args, timeout=15):
        if args[:2] == ("serve", "--bg"):
            return on
        return 0, json.dumps(STATUS if args[0] == "status" else serve or {})
    monkeypatch.setattr(phone, "_run", run)


def test_phone_page_leads_to_a_code_to_scan(tmp_path, monkeypatch):
    app = core(tmp_path, SHOPS)
    c = TestClient(create_app(app))
    monkeypatch.setattr(phone, "tailscale", lambda: None)
    assert "Download it" in c.get("/phone?t=k").text
    fake_tailscale(monkeypatch, on=(124, "To enable, visit:\n  https://login.tailscale.com/f/serve?node=abc\n"))
    page = c.post("/phone/on?t=k").text
    assert "allow it here" in page and "node=abc" in page and "<div class=qr>" not in page
    fake_tailscale(monkeypatch, SERVE)
    page = c.post("/phone/on?t=k").text
    assert "<div class=qr><svg" in page and app.result_url("r1") == "https://pc.tail1.ts.net/r/r1?t=k"
    assert phone.state(9999).url == ""  # forwards to another port, so it is not shopper
    assert c.get("/phone").status_code == 404


def test_list_shared_from_another_app_opens_in_review(tmp_path):
    c = TestClient(create_app(core(tmp_path, SHOPS)))
    target = c.get("/manifest.webmanifest?t=k").json()["share_target"]
    page = c.post(target["action"], data={"text": "2 milk 1L\nrice 5kg"}).text
    assert "Check your list" in page and "rice" in page
    assert "Shop" in c.post(target["action"], data={"text": " "}).text and c.post("/share", data={"text": "x"}).status_code == 404


def test_program_buttons_only_work_under_the_launcher(tmp_path):
    app = core(tmp_path, SHOPS)
    c = TestClient(create_app(app))
    assert c.post("/app/stop?t=k").status_code == 404 and "Started by hand" in c.get("/?t=k").text
    c.post("/app/awake?t=k")
    assert app.store.pref("keep_awake") == "1" and "Let the PC sleep again" in c.get("/?t=k").text


def test_usual_items_carry_their_fields():
    assert json.loads(row_values("Juhayna skimmed milk 6x1L")) == ["milk", "Juhayna", "skimmed", "1", "L", "6"]


async def test_tabs_and_one_tap_items_in_a_browser(live):  # noqa: F811
    from playwright.async_api import async_playwright
    from test_browser_cdp import CHROMIUM
    if not os.path.exists(CHROMIUM):
        pytest.skip("needs a Chromium binary")
    url, app = live
    app.store.update_result(app.store.save_result("x"), "x", "s", [MILK, RICE])
    async with async_playwright() as pw:
        b = await pw.chromium.launch(executable_path=CHROMIUM)
        page = await b.new_page(viewport={"width": 390, "height": 844})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(f"{url}/?t=k")
        for name in ("lists", "orders", "prices", "settings", "shop"):
            await page.click(f".tabs [data-go={name}]")
            await page.wait_for_function(f"document.documentElement.dataset.tab=='{name}'")  # hashchange comes a moment later
            shown = await page.evaluate("[...document.querySelectorAll('.tab')].filter(x=>x.offsetHeight).map(x=>x.id)")
            assert shown == [f"tab-{name}"]
            assert await page.evaluate("document.documentElement.scrollWidth") <= 390, name
        chip = page.locator(".chip", has_text="rice 5kg")
        await chip.click()
        await chip.click()
        first = page.locator(".itemrow").first
        assert await first.locator("[name=item]").input_value() == "rice" and await first.locator("[name=qty]").input_value() == "2"
        assert "2 × rice, 5kg, any brand" in await first.locator(".preview").inner_text()
        await page.goto(f"{url}/?t=k#fees")  # an address inside a tab opens that tab
        assert await page.is_visible("#fees") and not errors
        await b.close()


if sys.platform == "win32":
    def test_windows_shortcuts_come_and_go(tmp_path, monkeypatch):
        monkeypatch.setenv("SHOPPER_HOME", str(tmp_path))
        from shopper.store import Store
        desk, programs, startup = desktop._powershell(desktop._FOLDERS + "$d.Desktop;$d.Programs;$d.Startup").splitlines()
        # What older versions and an older guide left in the Startup folder, and a program that is not ours.
        old = {desktop.SHORTCUT: "$env:windir\\notepad.exe", "shopping chrome test.lnk": str(desktop.REPO_ROOT / "scripts" / "windows" / "start-shopping-chrome.cmd"),
               "not-ours-test.lnk": "$env:windir\\notepad.exe"}
        for name, target in old.items():
            desktop._powershell(f"$l=(New-Object -ComObject WScript.Shell).CreateShortcut('{os.path.join(startup, name)}');$l.TargetPath=\"{target}\";$l.Save()")
        here = lambda folder, name=desktop.SHORTCUT: os.path.exists(os.path.join(folder, name))  # noqa: E731
        assert all(here(startup, n) for n in old)
        desktop.install()
        assert here(desk) and here(programs) and (tmp_path / "shopper.ico").stat().st_size > 100
        assert not here(startup) and not here(startup, "shopping chrome test.lnk") and here(startup, "not-ours-test.lnk")
        os.remove(os.path.join(startup, "not-ours-test.lnk"))
        assert Store(desktop.load_settings().db_path).pref("autostart") == "0"
        assert desktop.set_autostart(tmp_path, True) and here(startup)
        desktop.install()  # again: keeps your choice
        assert here(startup)
        links = [os.path.join(p, desktop.SHORTCUT) for p in (desk, programs, startup)]
        desktop.uninstall()
        assert not any(map(os.path.exists, links))
