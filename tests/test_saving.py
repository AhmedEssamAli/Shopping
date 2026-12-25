"""Nothing you did may get lost: restarts, crashes, a cleared list, a locked phone, a broken file."""
import asyncio
import sqlite3
import subprocess
import threading
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from shopper import cli, saved
from shopper.app import ADDING, STOPPED
from shopper.browser import BrowserSession, cdp_info
from shopper.config import Settings
from shopper.models import ItemRequest, PlatformFees
from shopper.store import Store, backups
from shopper.web import create_app
from test_browser_cdp import CHROMIUM, free_port
from test_memory import CATALOGUE, COFFEE, core

MILK, RICE = ItemRequest("Juhayna milk 1L", 2), ItemRequest("rice 5kg", 1)
SHOPS = {"noon": [("Juhayna milk 1L", 50.0), ("rice 5kg", 230.0)], "seoudi": [("Juhayna milk 1L", 60.0), ("rice 5kg", 200.0)]}


def restart(tmp_path, catalogue=SHOPS, old=None):
    if old:
        old.store.db.close()
    return core(tmp_path, catalogue)


# --- comparisons survive a restart ---

async def test_comparison_works_after_a_restart(tmp_path):
    app = core(tmp_path, SHOPS)
    _, _, rid = await app.run([MILK, RICE])
    app.edit_line(rid, 0, MILK.query, qty=3)
    assert app.mark_done(rid, "seoudi")
    total = app.results[rid].best.total
    app = restart(tmp_path, old=app)
    assert rid in app.results and not dict.__contains__(app.results, rid)  # on disk, not loaded yet
    result = app.results.get(rid)
    assert result.best.total == total and result.items[0].request.qty == 3 and app.done[rid] == {"seoudi"}
    page = TestClient(create_app(app)).get(f"/r/{rid}?t=k").text
    assert "From history" not in page and "1 of 2</b> orders placed" in page
    assert app.edit_line(rid, 0, MILK.query, qty=1) == "ok" and app.results[rid].best.total == 250.0


async def test_restart_keeps_picks_filters_undo_and_live_fees(tmp_path):
    app = core(tmp_path)
    app.adapters["gourmet"].live_fees = lambda: PlatformFees(delivery_fee=7, verified=True)
    result, _, rid = await app.run([COFFEE, RICE])
    app.feedback(rid, "pick", 0, card=next(c.key for c in result.items[0].cards if c.detail == "200g, jar"))
    app.edit_line(rid, 1, RICE.query, remove=True)
    app.set_filter(rid, keep={"gourmet", "seoudi"})
    total = result.best.total
    app = restart(tmp_path, CATALOGUE, app)  # its shops give no live fee before a search
    again = app.results[rid]
    assert again.items[0].pinned and again.excluded == {"noon", "amazon"} and again.best.total == total == 307.0
    assert app.undo_remove(rid) and [r.request.query for r in again.items] == [COFFEE.query, RICE.query]


async def test_a_cart_push_is_not_repeated_after_a_restart(tmp_path):
    app = core(tmp_path, SHOPS)
    started, calls = asyncio.Event(), []

    async def add(lines):
        calls.append(lines)
        started.set()
        await asyncio.sleep(60)
    app.adapters["noon"].supports_cart_push, app.adapters["noon"].add_to_cart = True, add
    _, _, rid = await app.run([MILK, RICE])
    task = asyncio.create_task(app.push_shop(rid, "noon"))
    await started.wait()
    data = app.store.get_snapshot(rid)
    assert ADDING[1] in data  # claimed on disk before the shop is touched
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    app.store.save_snapshot(rid, data)  # as after a power cut, in the middle of the push
    app = restart(tmp_path, old=app)
    app.adapters["noon"].supports_cart_push, app.adapters["noon"].add_to_cart = True, add
    assert app.results.get(rid) and await app.push_shop(rid, "noon") == [STOPPED] and len(calls) == 1
    assert STOPPED in app.store.get_result(rid)


async def test_old_or_unreadable_snapshots_become_history(tmp_path):
    app = core(tmp_path, SHOPS)
    _, _, rid = await app.run([MILK, RICE])
    app.store.save_snapshot(rid, '{"v": 99}')
    app = restart(tmp_path, old=app)
    c = TestClient(create_app(app))
    assert "From history" in c.get(f"/r/{rid}?t=k").text
    app.store.db.execute("UPDATE snapshots SET at='2020-01-01'")
    app.store.db.commit()
    app = restart(tmp_path, old=app)
    c = TestClient(create_app(app))
    assert rid not in app.results and "Buy again" in c.get("/?t=k").text  # the lines are kept for good
    review = c.post(f"/r/{rid}/reorder?t=k").text
    assert "Check your list" in review and "rice" in review
    assert c.post(f"/r/{rid}/qty?t=k", data={"item": 0}).status_code == 410


async def test_snapshot_round_trip_is_exact(tmp_path):
    app = core(tmp_path)
    result, _, rid = await app.run([COFFEE])
    again, _ = saved.load(app.store.get_snapshot(rid))
    assert again.items[0].candidates == result.items[0].candidates and again.items[0].recall == result.items[0].recall
    assert again.created_at == result.created_at and again.platforms == result.platforms


async def test_last_comparison_for_push_survives(tmp_path):
    app = core(tmp_path, SHOPS)
    app.set_last(42, "abc")
    assert restart(tmp_path, old=app).last(42) == "abc"


# --- the list ---

def test_cleared_or_replaced_list_can_come_back(tmp_path):
    app = core(tmp_path, SHOPS)
    app.save_list([MILK, RICE])
    assert not app.previous_list()
    app.clear_list()
    assert app.previous_list() == [MILK, RICE] and app.undo_list() and app.list_items() == [MILK, RICE]
    app.save_named("Weekly", [RICE])
    app.use_named("Weekly")
    c = TestClient(create_app(app))
    assert "Bring back the previous list (2 lines)" in c.get("/?t=k").text
    c.post("/list/undo?t=k")
    assert app.list_items() == [MILK, RICE]
    app.set_list_qty(0, 5, MILK.query)
    app.set_list_qty(0, 0, MILK.query)  # below 1 removes the line; undo brings it back with its quantity
    assert app.list_items() == [RICE] and app.undo_list() and app.list_items()[0].qty == 5


def test_replacing_the_list_is_all_or_nothing(tmp_path):
    s = Store(tmp_path / "x.sqlite3")
    s.replace_list(0, [MILK, RICE])
    with pytest.raises(sqlite3.Error):
        s.replace_list(0, [RICE, ItemRequest(object())])  # fails half-way
    assert s.get_list(0) == [MILK, RICE]


# --- the file ---

def test_two_processes_can_write(tmp_path):
    a, b = Store(tmp_path / "x.sqlite3"), Store(tmp_path / "x.sqlite3")
    a.db.execute("BEGIN IMMEDIATE")
    threading.Timer(0.5, a.db.commit).start()
    b.set_pref("k", "v")  # waits for the other writer instead of failing
    assert a.pref("k") == "v"


def test_daily_backups_rotate_and_restore(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SHOPPER_HOME", str(tmp_path))
    monkeypatch.delenv("BACKUP_DIR", raising=False)
    s = Store(tmp_path / "shopper.sqlite3")
    s.replace_list(0, [MILK])
    folder = tmp_path / "backups"
    folder.mkdir()
    for day in range(1, 20):
        (folder / f"shopper-2020-01-{day:02}.sqlite3").write_bytes(b"")
    cli.main(["backup"])
    kept = backups(folder)
    assert len(kept) == 14 and kept[-1].name == "shopper-2020-01-07.sqlite3" and not list(folder.glob("*.part"))
    s.clear_list(0)
    with pytest.raises(SystemExit, match="not a good shopper backup"):
        cli.main(["restore", str(kept[-1])])
    cli.main(["restore", str(kept[0])])
    assert Store(tmp_path / "shopper.sqlite3").get_list(0) == [MILK] and list(tmp_path.glob("before-restore-*"))
    assert "data       ok" in cli.data_report(cli.load_settings())


# --- the browser ---

@pytest.mark.skipif(not Path(CHROMIUM).exists(), reason="needs a Chromium binary")
async def test_attaches_again_after_shopping_chrome_restarts(tmp_path, monkeypatch):
    port = free_port()
    monkeypatch.setenv("BROWSER_CDP_URL", f"http://127.0.0.1:{port}")

    async def chrome():
        p = subprocess.Popen([CHROMIUM, "--headless=new", "--no-sandbox", f"--remote-debugging-port={port}",
                              f"--user-data-dir={tmp_path / 'chrome'}", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if await cdp_info(f"http://127.0.0.1:{port}"):
                return p
            await asyncio.sleep(0.1)
        raise AssertionError("Chromium did not start")
    s, p = BrowserSession(Settings(home=tmp_path, platforms={})), await chrome()
    try:
        await (await s.new_page()).close()
        p.terminate()
        p.wait(10)
        await asyncio.sleep(0.5)
        p = await chrome()
        await (await s.new_page()).close()
        await s.close()
    finally:
        p.terminate()
        p.wait(10)


@pytest.fixture
def live(tmp_path):
    """The real pages on a real port, for a real browser."""
    import uvicorn
    port = free_port()
    app = core(tmp_path, SHOPS)
    server = uvicorn.Server(uvicorn.Config(create_app(app), port=port, log_level="error"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        try:
            httpx.get(f"http://127.0.0.1:{port}/offline", trust_env=False)
            break
        except httpx.HTTPError:
            time.sleep(0.05)
    yield f"http://127.0.0.1:{port}", app
    server.should_exit = True
    t.join(10)


@pytest.mark.skipif(not Path(CHROMIUM).exists(), reason="needs a Chromium binary")
async def test_typed_list_survives_a_reload_and_goes_after_the_result(live):
    from playwright.async_api import async_playwright
    url, app = live
    async with async_playwright() as pw:
        b = await pw.chromium.launch(executable_path=CHROMIUM)
        page = await b.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(f"{url}/?t=k")
        assert await page.is_hidden("#kept")
        await page.click("text=Separate boxes")
        for i, name in enumerate(("Juhayna milk", "rice", "eggs")):
            if i == 2:
                await page.click("#addrow")
            await page.locator("[name=item]").nth(i).fill(name)
        await page.locator(".itemrow .inc").first.click()
        await page.wait_for_function("()=>document.querySelector('[name=brand]').value==='Juhayna'")  # the Item box filled the Brand box
        await page.reload()  # the phone dropped the page
        assert await page.is_visible("#kept")
        assert [await x.input_value() for x in await page.locator("[name=item]").all()] == ["milk", "rice", "eggs"]
        assert await page.locator("[name=qty]").first.input_value() == "2"
        assert "2 × Juhayna milk" in await page.locator(".preview").first.inner_text()
        # A double tap on Compare searches once.
        await page.evaluate("()=>{const b=[...document.querySelectorAll('button')].find(b=>b.textContent=='Compare prices');b.click();b.click()}")
        await page.wait_for_url("**/r/**")
        assert len(app.store.recent_results(9)) == 1
        await page.goto(f"{url}/?t=k")
        assert await page.is_hidden("#kept") and await page.locator("[name=item]").first.input_value() == ""
        # Added to the household list: safe there, so the draft goes too.
        await page.locator("[name=item]").first.fill("tea")
        await page.click("text=Add to the list")
        await page.wait_for_function("()=>!location.search.includes('added')")
        assert await page.is_hidden("#kept") and app.list_items()[-1].query == "tea"
        assert not errors
        await b.close()


async def test_whole_plan_push_then_a_change_adds_only_the_difference(tmp_path):
    app = core(tmp_path, SHOPS)
    cart = []
    for name in SHOPS:
        app.adapters[name].supports_cart_push = True

        async def add(lines, shop=name):
            cart.extend((shop, o.name, q) for o, q in lines)
            return [f"{o.name} x{q}: added" for o, q in lines]
        app.adapters[name].add_to_cart = add
    _, _, rid = await app.run([MILK, RICE])
    await app.push_once(rid)
    assert sorted(cart) == [("noon", "Juhayna milk 1L", 2), ("seoudi", "rice 5kg", 1)]
    app = restart(tmp_path, old=app)
    for name in SHOPS:
        app.adapters[name].supports_cart_push = True
        app.adapters[name].add_to_cart = lambda lines, shop=name: add(lines, shop)
    app.edit_line(rid, 0, MILK.query, qty=5)
    cart.clear()
    await app.push_shop(rid, "noon")
    assert cart == [("noon", "Juhayna milk 1L", 3)]
    app.edit_line(rid, 1, RICE.query, qty=2)
    cart.clear()
    await app.push_once(rid)
    assert cart == [("seoudi", "rice 5kg", 1)]


async def test_after_one_shop_fails_a_second_try_adds_only_that_shop(tmp_path):
    app = core(tmp_path, SHOPS)
    cart, broken = [], {"seoudi"}
    for name in SHOPS:
        async def add(lines, shop=name):
            if shop in broken:
                raise RuntimeError("offline")
            cart.append(shop)
            return ["added"]
        app.adapters[name].supports_cart_push, app.adapters[name].add_to_cart = True, add
    _, _, rid = await app.run([MILK, RICE])
    page = TestClient(create_app(app)).post(f"/r/{rid}/push?t=k")  # follows to the report
    assert page.status_code == 200 and "cart push failed" in page.text and cart == ["noon"]
    broken.clear()
    await app.push_once(rid)
    assert cart == ["noon", "seoudi"]
    assert (await app.push_once(rid))[0] == "Already added to your carts:" and len(cart) == 2
