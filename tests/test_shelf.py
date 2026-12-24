"""Slow shops are searched only while they can still win, and the page says which were left out."""
import asyncio
import random
from datetime import timedelta

from fastapi.testclient import TestClient

import shopper.shelf as shelf_module
from shopper.adapters.instashop import InstashopAdapter
from shopper.models import ItemRequest, PlatformFees, now_utc
from shopper.service import compare, plan_options
from shopper.shelf import KEEP_DAYS
from shopper.stats import measures
from shopper.watcher import check_watches
from shopper.web import create_app
from test_memory import core

LINES = ["milk 1L", "rice 5kg", "tuna 185g", "sugar 1kg"]


def shop(price: float, *lines: str) -> list:
    return [(f"Brand {x}", price) for x in lines or LINES]


def slow_core(tmp_path, catalogue, slow):
    """An App whose shops only return what the query asks for, and count their searches."""
    app = core(tmp_path, catalogue)
    for name, a in app.adapters.items():
        a.slow, a.asked, plain = name in slow, [], a.search

        async def search(q, limit=12, a=a, plain=plain):
            a.asked.append(q)
            await asyncio.sleep(0)
            return [o for o in await plain(q) if q.split()[0].lower() in o.name.lower()]
        a.search = search
    return app


def a_week_later(app):
    app.shelf.db.execute("UPDATE shelf SET at=?", ((now_utc() - timedelta(days=7)).isoformat(),))


def asked(app, name) -> list[str]:
    out, app.adapters[name].asked[:] = list(app.adapters[name].asked), []
    return out


def basket(*lines):
    return [ItemRequest(x) for x in lines or LINES]


def test_only_instashop_is_slow():
    assert InstashopAdapter.slow and not core.__globals__["Fake"].slow


async def test_a_shop_that_cannot_win_is_left_out(tmp_path):
    app = slow_core(tmp_path, {"a": shop(50), "b": shop(52), "dear": shop(70), "cheap": shop(40)}, {"dear", "cheap"})
    first, _, _ = await app.run(basket())
    assert len(asked(app, "cheap")) == 4 and first.best.platforms == ("cheap",) and "cheap" in first.platforms
    assert asked(app, "dear")  # nothing was known of it
    a_week_later(app)
    second, text, rid = await app.run(basket())
    assert second.skipped == ["dear"] and asked(app, "dear") == [] and len(asked(app, "cheap")) == 4
    assert second.best.total == 160 and "dear" not in second.platforms
    assert "Not searched: Dear. At its last known prices, even 10% lower, it does not beat this plan." in text
    page = TestClient(create_app(app)).get(f"/r/{rid}?t=k").text
    assert "1 Instashop shop not searched, to save time." in page and "Search it now" in page
    assert not any("dear" in r.candidates for r in second.items)  # half a shop would look like missing items


async def test_a_price_a_little_too_high_is_checked_again(tmp_path):
    app = slow_core(tmp_path, {"a": shop(50), "slow": shop(54)}, {"slow"})
    await app.run(basket())
    asked(app, "slow")
    a_week_later(app)
    app.adapters["slow"].catalogue = shop(45)
    result, _, _ = await app.run(basket())  # 54 less 10% beats 50, so shopper looks, and finds the offer
    assert result.best.platforms == ("slow",) and result.best.total == 180


async def test_a_new_item_is_asked_first_and_can_settle_it(tmp_path):
    app = slow_core(tmp_path, {"a": shop(50, *LINES, "honey 500g"), "slow": shop(80, *LINES, "honey 500g")}, {"slow"})
    await app.run(basket())
    asked(app, "slow")
    result, _, _ = await app.run(basket(*LINES, "honey 500g"))
    assert asked(app, "slow") in ([], ["honey"]) and result.skipped == ["slow"]


async def test_an_item_only_the_slow_shop_has(tmp_path):
    app = slow_core(tmp_path, {"a": shop(50, *LINES[:3]), "slow": shop(90)}, {"slow"})
    for _ in range(2):
        result, _, _ = await app.run(basket())
        assert not result.best.missing and "slow" in result.platforms


async def test_an_item_the_shop_does_not_sell_is_not_waited_for(tmp_path):
    app = slow_core(tmp_path, {"a": shop(50), "slow": shop(30, *LINES[:3])}, {"slow"})
    for _ in range(2):
        await app.run(basket())
        assert "sugar" in asked(app, "slow")  # one empty answer can be bad luck
    await app.run(basket())
    assert sorted(asked(app, "slow")) == ["milk", "rice", "tuna"]
    result, _, _ = await app.run(basket(), everything=True)
    assert len(asked(app, "slow")) == 4 and not result.skipped


async def test_a_shop_dropped_halfway_is_not_offered_again_at_once(tmp_path):
    """The lines just read there are real prices: taking 10% off them again would say "could win now" on a new result."""
    app = slow_core(tmp_path, {"a": shop(50, *LINES, "honey 500g"), "slow": shop(53, *LINES, "honey 500g")}, {"slow"})
    for n in ("a", "slow"):
        app.settings.platforms[n].fees = PlatformFees(delivery_fee=20, verified=True)
    result, _, rid = await app.run(basket(*LINES, "honey 500g"))
    assert result.skipped == ["slow"] and 0 < len(asked(app, "slow")) < 5
    assert "could win now" not in TestClient(create_app(app)).get(f"/r/{rid}?t=k").text


async def test_old_answers_are_asked_again(tmp_path, monkeypatch):
    app = slow_core(tmp_path, {"a": shop(50), "slow": shop(80)}, {"slow"})
    await app.run(basket())
    await app.run(basket())
    asked(app, "slow")
    later = now_utc() + timedelta(days=KEEP_DAYS + 1)
    monkeypatch.setattr(shelf_module, "now_utc", lambda: later)
    await app.run(basket())
    assert asked(app, "slow")


async def test_a_minimum_order_does_not_hide_a_shop(tmp_path):
    app = slow_core(tmp_path, {"a": shop(60), "slow": shop(50)}, {"slow"})
    app.settings.platforms["slow"].fees = PlatformFees(min_order=195, verified=True)
    for _ in range(2):  # 4 x 50 meets the minimum; 10% less would not
        result, _, _ = await app.run(basket())
        assert result.best.platforms == ("slow",)


async def test_search_them_now_and_after_a_restart(tmp_path):
    app = slow_core(tmp_path, {"a": shop(50), "slow": shop(80)}, {"slow"})
    await app.run(basket())
    _, _, rid = await app.run(basket())
    asked(app, "slow")
    app.results.clear()  # a restart
    assert app.results[rid].skipped == ["slow"]
    app.adapters["slow"].catalogue = shop(20)  # a drop too big to expect
    with TestClient(create_app(app)) as c:
        assert c.post(f"/r/{rid}/rest").status_code == 404  # the access key
        page = c.post(f"/r/{rid}/rest?t=k").text
        assert len(asked(app, "slow")) == 4 and "not searched" not in page and "80.00" in page
        assert app.results[rid].best.platforms == ("slow",) and app.results[rid].platforms == ["a", "slow"]
        c.post(f"/r/{rid}/rest?t=k")  # a second tap searches nothing
        assert asked(app, "slow") == []
        assert c.post("/r/none/rest?t=k").status_code == 410


async def test_a_change_that_gives_a_left_out_shop_a_chance_is_said(tmp_path):
    app = slow_core(tmp_path, {"a": shop(50, *LINES[:3]) + shop(20, LINES[3]), "slow": shop(58, *LINES[:3]) + shop(10, LINES[3])}, {"slow"})
    app.settings.platforms["slow"].fees = PlatformFees(delivery_fee=30, verified=True)
    await app.run(basket())
    result, _, rid = await app.run(basket())
    assert result.skipped == ["slow"]
    c = TestClient(create_app(app))
    assert "could win now" not in c.get(f"/r/{rid}?t=k").text
    app.edit_line(rid, 3, LINES[3], qty=20)  # 20 x sugar, 10 cheaper there
    assert "could win now" in c.get(f"/r/{rid}?t=k").text


async def test_a_broken_slow_shop_is_reported_not_hidden(tmp_path):
    app = slow_core(tmp_path, {"a": shop(50), "slow": shop(40)}, {"slow"})

    async def closed(q, limit=12):
        raise RuntimeError("closed")
    app.adapters["slow"].search = closed
    for _ in range(2):
        result, _, _ = await app.run(basket())
        assert "closed" in result.errors["slow"] and result.best.platforms == ("a",) and not result.skipped


async def test_watches_ask_every_shop_and_stats_count(tmp_path):
    app = slow_core(tmp_path, {"a": shop(50), "slow": shop(80)}, {"slow"})
    await app.run(basket())
    await app.run(basket())
    asked(app, "slow")
    app.store.add_watch(1, LINES[0], None)
    await check_watches(app)
    assert asked(app, "slow") == ["milk"]
    m = measures(app.store.events())
    assert (m["slow_left_out"], m["slow_shops"]) == (1, 2) and m["search_s"] is not None


async def test_same_plans_as_a_full_search(tmp_path):
    """Random baskets over eight weeks: prices move up to 9% a week, so the rule must find the plans a full search finds."""
    rnd = random.Random(4)
    lines = [f"{w} 1kg" for w in "rice sugar flour honey dates beans pasta salt cocoa oats".split()]
    app = slow_core(tmp_path, {n: [] for n in ("a", "b", "c", "s1", "s2", "s3", "s4", "s5")}, {"s1", "s2", "s3", "s4", "s5"})
    base = {n: {x: rnd.uniform(40, 60) for x in lines if rnd.random() < 0.8} for n in app.adapters}
    count = {True: 0, False: 0}
    for week in range(8):
        a_week_later(app)
        for n, a in app.adapters.items():
            a.catalogue = [(f"Brand {x}", round(p * rnd.uniform(0.96, 1.04), 2)) for x, p in base[n].items()]
        wanted = basket(*rnd.sample(lines, 6))
        totals = {}
        for everything in (False, True):
            shelf = None if everything else app.shelf  # a full search must not teach the shelf
            result = await compare(wanted, app.settings, app.adapters, 2, shelf=shelf)
            totals[everything] = [round(p.total, 2) for p in plan_options(result, app.settings, app.adapters).values()]
            count[everything] += sum(len(asked(app, f"s{k}")) for k in range(1, 6))
        assert totals[False] == totals[True]
    assert count[False] < count[True]  # these shops cost nearly the same, the hardest case: few can be left out
