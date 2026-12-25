"""What shopper remembers: forgetting, undo, group answers, the second choice, and when it asks."""
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from shopper.memory import OLD_DAYS, differences, meaning, product_cards
from shopper.models import ItemRequest, Offer, now_utc
from shopper.stats import measures
from shopper.web import create_app
from test_browser_cdp import CHROMIUM
from test_memory import COFFEE, core
from test_saving import live  # noqa: F401

MILK = ItemRequest("milk 1L")
MILKS = {
    "a": [("Juhayna Full Cream Milk 1L", 45.0), ("Juhayna Skimmed Milk 1L", 44.0), ("Almarai Full Cream Milk 1L", 43.0)],
    "b": [("Almarai Full Cream Milk 1L", 42.0), ("Lamar Skimmed Milk 1L", 41.0), ("Almarai Full Cream Milk 200ml", 9.0)],
}
RICE = {"a": [("Tilda Basmati Rice 1kg", 120.0), ("Al Doha Egyptian Rice 1kg", 40.0)],
        "b": [("Al Doha Basmati Rice 1kg", 90.0), ("Al Doha Egyptian Rice 1kg", 42.0), ("Sunbulah Jasmine Rice 1kg", 95.0)]}


def card(result, text, i=0):
    return next(c.key for c in result.items[i].cards if text in c.name)


async def picked(app, line=COFFEE, text="Jar - 200gm"):
    result, _, rid = await app.run([line])
    assert app.feedback(rid, "pick", 0, card=card(result, text)) == "ok"
    return result, rid


# ---- forgetting ----
async def test_forget_one_item_and_bring_it_back(tmp_path):
    app = core(tmp_path)
    await picked(app)
    await app.run([ItemRequest("rice 1kg")])
    [e] = app.memory.everything()
    assert e["line"] == COFFEE.query and {p["shop"] for p in e["picks"]} == {"gourmet", "seoudi"} and e["picks"][0]["price"] == 300.0
    assert app.memory.forget_item(e["key"]) and not app.memory.everything() and not app.memory.forget_item(e["key"])
    again, _, _ = await app.run([COFFEE])
    assert again.items[0].needs_pick
    number = app.memory.last_forgotten()[0]
    assert app.memory.undo(number) and not app.memory.undo(number)  # a double tap brings back one thing once
    back, _, _ = await app.run([COFFEE])
    assert back.items[0].pinned and back.best.assignments[0].offer.price == 300.0


async def test_clear_all_keeps_everything_else(tmp_path):
    app = core(tmp_path)
    result, rid = await picked(app)
    app.memory.set_rule(ItemRequest("rice 1kg"), "skip")  # a setting, not an answer
    app.memory.set_rule(ItemRequest("tea 250g"), "any")  # "any of these is fine"
    app.add_to_list([MILK])
    history, answers = len(app.store.recent_names()), app.learner.answers
    assert app.forget_all() > 0 and app.memory.everything() == []
    assert app.memory.rule_of(ItemRequest("rice 1kg")) == "skip" and app.memory.rule_of(ItemRequest("tea 250g")) == ""
    assert len(app.store.recent_names()) == history and app.list_items() == [MILK] and app.learner.answers == answers
    assert result.items[0].pinned and app.results[rid].best  # an open comparison keeps its plan
    assert len(list(app.settings.backups.glob("before-clear-*.sqlite3"))) == 1


async def test_clear_the_learning_too_and_undo_keeps_newer_answers(tmp_path):
    app = core(tmp_path)
    await picked(app)
    await picked(app, ItemRequest("Nescafe 200g"))  # sachet and pouch passed over twice
    assert set(app.memory.avoided()) == {"sachet", "pouch"}
    n, before = app.learner.answers, dict(app.learner.w)
    app.forget_all(learned=True)
    assert app.memory.avoided() == [] and app.learner.answers == 0 and app.learner.w != before
    result, _, rid = await app.run([COFFEE])
    app.feedback(rid, "pick", 0, card=card(result, "Pouch"))  # a new answer before the undo
    new = app.learner.answers
    assert app.memory.undo(app.memory.last_forgotten()[0], app.learner)
    assert app.learner.answers == n + new  # the old answers and the new ones
    assert app.memory.avoided() == ["sachet"]  # you chose a pouch since
    assert "Pouch" in next(e for e in app.memory.everything() if e["line"] == COFFEE.query)["picks"][0]["name"]
    again = core(tmp_path)
    assert again.learner.answers == n + new and again.learner.w == pytest.approx(app.learner.w)


async def test_nothing_is_cleared_without_a_backup(tmp_path):
    app = core(tmp_path)
    await picked(app)
    app.settings.backups.parent.mkdir(exist_ok=True)
    app.settings.backups.write_text("a file, not a folder")
    page = TestClient(create_app(app)).post("/memory/clear?t=k", data={"what": "learned"}, follow_redirects=True)
    assert "Nothing was cleared" in page.text and app.memory.everything() and app.learner.answers


async def test_the_page(tmp_path):
    app = core(tmp_path)
    c = TestClient(create_app(app))
    assert c.get("/memory").status_code == 404 and c.post("/memory/clear", data={"what": "choices"}).status_code == 404  # the access key
    assert "Nothing yet" in c.get("/memory?t=k").text and "What shopper remembers" in c.get("/?t=k").text
    result, _, rid = await app.run([COFFEE])
    m = result.items[0].matches["noon"]
    from shopper.memory import offer_key
    app.feedback(rid, "reject", 0, platform="noon", offer=offer_key(m.offer))
    app.feedback(rid, "pick", 0, card=card(result, "Pouch"))
    page = c.get("/memory?t=k").text
    assert "Nescafe Classic Instant Coffee Pouch 200g" in page and "1 product</summary>" not in page and "1 product you turned down" in page
    [e] = app.memory.everything()
    r = e["rejects"][0]
    c.post("/memory/allow?t=k", data={"key": e["key"], "shop": r["shop"], "id": r["id"]})
    assert not app.memory.everything()[0]["rejects"]
    page = c.post("/memory/forget?t=k", data={"key": e["key"]}, follow_redirects=True).text
    assert "Forgotten: Nescafe classic 200g" in page and "Bring it back" in page
    c.post("/memory/undo?t=k", data={"number": app.memory.last_forgotten()[0]})
    assert app.memory.everything()
    assert "already done" in c.post("/memory/forget?t=k", data={"key": "x"}, follow_redirects=True).text
    assert c.post("/memory/clear?t=k", data={"what": "prices"}).status_code == 404


def test_names_are_escaped(tmp_path):
    app = core(tmp_path)
    r = ItemRequest("tea <b>x</b> 1kg")
    o = Offer("noon", "<script>1</script>", 5.0, "https://x/'\"><i>", image="https://x/'><i>")
    app.memory.pick(r, product_cards(ItemRequest("script 1"), [o])[0], [])
    page = TestClient(create_app(app)).get("/memory?t=k").text
    assert "<script>1" not in page and "tea <b>" not in page and "'><i>" not in page


# ---- when it asks ----
def cards_of(line, *names):
    return [c for c in product_cards(ItemRequest(line), [Offer("a", n, 10.0 + i, "https://x") for i, n in enumerate(names)]) if c.exact]


def test_pointless_differences_do_not_ask():
    assert not differences(cards_of("chicken 1kg", "Koki Chicken Fillet 1kg", "Koki Chicken Fillets 1kg"))
    assert not differences(cards_of("yogurt", "Juhayna Yogurt 105g", "Almarai Yogurt 106g"))
    assert not differences(cards_of("sugar 1kg", "Egyptian Sugar 1kg", "Al Osra Sugar 1kg"))
    assert not differences(cards_of("Nescafe 200g", "Nescafe 200g", "Nescafe Jar 200g"))  # one shop does not say "jar"
    assert differences(cards_of("Nescafe 200g", "Nescafe 200g", "Nescafe Jar 200g", "Nescafe Pouch 200g")) == {"pack": ["jar", "pouch"]}
    assert differences(cards_of("rice 1kg", "Al Doha Egyptian Rice 1kg", "Tilda Basmati Rice 1kg")) == {"type": ["basmati", "egyptian"]}


async def test_the_same_line_in_other_words_does_not_ask_again(tmp_path):
    assert meaning("30 eggs") == meaning("eggs 30 pcs") != meaning("15 eggs")
    assert meaning("almond milk 1L") != meaning("soy milk 1L") and meaning("socks") is None
    app = core(tmp_path, RICE)
    result, _, rid = await app.run([ItemRequest("rice 1kg")])
    assert result.items[0].needs_pick
    app.feedback(rid, "pick", 0, card=card(result, "Tilda"))
    other = ItemRequest("rice 1 kilo pack of 1")
    if meaning(other.query) != meaning("rice 1kg"):
        other = ItemRequest("1000 g rice")
    again, _, rid2 = await app.run([other])
    assert again.items[0].pinned and "Tilda" in again.best.assignments[0].offer.name
    assert app.feedback(rid2, "forget", 0) == "ok" and not app.memory.everything()  # "change" finds the first wording too


async def test_group_answer(tmp_path):
    app = core(tmp_path, RICE)
    line = ItemRequest("rice 1kg", 2)
    result, _, rid = await app.run([line])
    assert app.pick_group(rid, 0, line.query, {"type": "purple"}) == "stale" and app.pick_group(rid, 0, "tea", {"type": "basmati"}) == "stale"
    assert app.pick_group(rid, 0, line.query, {"type": "basmati"}) == "ok"
    m = result.best.assignments[0]
    assert m.offer.name == "Al Doha Basmati Rice 1kg" and m.exact and not m.pinned and not result.items[0].needs_pick
    again, _, rid2 = await app.run([line])  # and next time, also at a new price
    assert again.items[0].recall.group and again.best.assignments[0].offer.price == 90.0
    page = TestClient(create_app(app)).get(f"/r/{rid2}?t=k").text
    assert "any basmati" in page and "Right product?" not in page
    app.memory.set_rule(line, "size")  # a rule for an answer without a brand
    assert (await app.run([line]))[0].best.assignments[0].exact
    assert app.pick_group("gone", 0, line.query, {"type": "basmati"}) == "gone"


async def test_answers_lead_to_the_next_question(tmp_path):
    app = core(tmp_path, {k: RICE.get(k, []) + v for k, v in {**{"a": [], "b": []}, "c": [
        ("Nescafe Classic Jar 200g", 300.0), ("Nescafe Classic Pouch 200g", 260.0)]}.items()})
    c = TestClient(create_app(app))
    result, _, rid = await app.run([ItemRequest("rice 1kg"), COFFEE])
    page = c.get(f"/r/{rid}?t=k").text
    assert "question 1 of 2" in page and "the pack type differs: <b>jar or pouch</b>" in page and "lowest per kg" in page
    r = c.post(f"/r/{rid}/group?t=k", data={"item": 0, "line": "rice 1kg", "type": "basmati"}, follow_redirects=False)
    assert r.headers["location"].endswith("#pick-1")
    r = c.post(f"/r/{rid}/pick?t=k", data={"item": 1, "card": card(result, "Jar", 1)}, follow_redirects=False)
    assert r.headers["location"].endswith("#plan")
    m = measures(app.store.events())
    assert m["questions_per_comparison"] == 2 and m["questions_per_comparison_before"] is None


# ---- second choice ----
async def test_second_choice_only_where_yours_is_missing(tmp_path):
    app = core(tmp_path, MILKS)
    line = ItemRequest("Juhayna full cream milk 1L")
    result, _, rid = await app.run([line])
    assert app.feedback(rid, "second", 0, card="x") == "stale"  # no first choice yet
    app.feedback(rid, "pick", 0, card=card(result, "Juhayna Full"))
    options = result.items[0].others()
    assert {c.name for c in options} >= {"Almarai Full Cream Milk 1L"} and all("Juhayna Full" not in c.name for c in options)
    assert app.feedback(rid, "second", 0, card=next(c.key for c in options if c.name == "Almarai Full Cream Milk 1L")) == "ok"
    assert result.best.assignments[0].offer.name == "Juhayna Full Cream Milk 1L"  # dearer, but yours
    assert result.items[0].matches["b"].replaced == "your second choice"
    app.adapters["a"].catalogue = MILKS["a"][1:]  # shop a is out of your milk
    again, text, rid2 = await app.run([line])
    m = again.best.assignments[0]
    assert (m.offer.name, m.offer.price, m.replaced) == ("Almarai Full Cream Milk 1L", 42.0, "your second choice")
    assert "replacement: your second choice" in text
    app._save(rid2)  # and after a restart
    app.results.clear()
    assert app.results.get(rid2).best.assignments[0].replaced == "your second choice"
    page = TestClient(create_app(app)).get(f"/r/{rid2}?t=k").text
    assert "If it is missing: <b>Almarai Full Cream Milk 1L</b>" in page and "Replacement, your second choice" in page
    assert app.feedback(rid2, "nosecond", 0) == "ok" and not app.results[rid2].items[0].recall.second


# ---- old choices ----
async def test_an_old_or_dearer_choice_is_checked_not_dropped(tmp_path):
    app = core(tmp_path)
    await picked(app)
    app.adapters["gourmet"].catalogue = [(n, p * 1.4) for n, p in app.adapters["gourmet"].catalogue]
    app.adapters["seoudi"].catalogue = []
    result, _, rid = await app.run([COFFEE])
    c = TestClient(create_app(app))
    assert "It cost 300.00 when you chose it. Now it is 420.00, 40% more." in c.get(f"/r/{rid}?t=k").text and result.items[0].pinned
    c.post(f"/r/{rid}/keep?t=k", data={"item": 0, "line": COFFEE.query})
    assert "when you chose it" not in c.get(f"/r/{rid}?t=k").text
    app.store.db.execute("UPDATE picks SET at=?", ((now_utc() - timedelta(days=OLD_DAYS + 5)).isoformat(),))
    _, _, rid = await app.run([COFFEE])
    assert "You chose this 6 months ago." in c.get(f"/r/{rid}?t=k").text and "old, check it" in c.get("/memory?t=k").text


def test_answers_from_an_older_version_still_count(tmp_path):
    import sqlite3
    from shopper.memory import Memory, request_key
    db = sqlite3.connect(tmp_path / "old.sqlite3")
    db.executescript("CREATE TABLE picks (key TEXT, platform TEXT, offer_id TEXT, name TEXT, canonical TEXT, at TEXT);"
                     "CREATE TABLE rejects (key TEXT, platform TEXT, offer_id TEXT, name TEXT, at TEXT);"
                     "CREATE TABLE rules (key TEXT PRIMARY KEY, rule TEXT);")
    db.execute("INSERT INTO picks VALUES (?,?,?,?,?,?)", (request_key(COFFEE), "noon", "1", "Nescafe Jar 200g", "Nescafe classic 200g jar", "2026-01-01T00:00:00+00:00"))
    db.execute("INSERT INTO rejects VALUES (?,?,?,?,?)", (request_key(COFFEE), "noon", "2", "Sachet", "2026-01-01T00:00:00+00:00"))
    db.execute("INSERT INTO rules VALUES (?,?)", (request_key(MILK), "any"))
    m = Memory(db)
    assert m.recall(COFFEE).pins == {"noon": "1"} and m.recall(COFFEE).rejected == {("noon", "2")} and m.recall(MILK).rule == "any"
    assert len(m.everything()) == 2 and m.forget_all() == 3 and m.undo(m.last_forgotten()[0]) and m.recall(COFFEE).pins


async def test_narrow_and_clear_in_a_browser(live):  # noqa: F811
    from playwright.async_api import async_playwright
    from test_service import Fake
    if not Path(CHROMIUM).exists():
        pytest.skip("needs a Chromium binary")
    url, app = live
    names = list(app.adapters)
    app.adapters[names[0]] = Fake(names[0], RICE["a"] + RICE["b"])
    _, _, rid = await app.run([ItemRequest("rice 1kg")])
    async with async_playwright() as pw:
        b = await pw.chromium.launch(executable_path=CHROMIUM)
        page = await b.new_page(viewport={"width": 390, "height": 844})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(f"{url}/r/{rid}?t=k")
        shown = lambda: page.locator(".choice:visible").count()  # noqa: E731
        every = await shown()
        await page.locator(".opt[data-v=basmati]").click()
        assert 0 < await shown() < every and await page.locator(".anyfit button").inner_text() == "Any basmati is fine"
        assert await page.locator(".opt[data-v=egyptian]").is_visible()  # you can switch
        assert not await page.locator(".opt[data-v=Sunbulah]").is_visible()  # no basmati of this brand
        assert await page.locator(".opt[data-v=Tilda] small").inner_text() == "from 120"
        await page.locator(".opt[data-v=basmati]").click()  # tap again: all of them
        assert "from 40" in await page.locator(".opt[data-v='Al Doha']").inner_text()
        await page.locator(".opt[data-v=basmati]").click()
        assert "from 90" in await page.locator(".opt[data-v='Al Doha']").inner_text()  # the price of what is left
        await page.locator(".opt[data-v=basmati]").click()
        assert await shown() == every
        await page.locator(".opt[data-v=basmati]").click()
        await page.locator(".anyfit button").click()
        await page.wait_for_url("**#plan")
        assert app.results[rid].items[0].recall.group
        assert await page.evaluate("document.documentElement.scrollWidth") <= 390
        await page.goto(f"{url}/memory?t=k")
        assert await page.evaluate("document.documentElement.scrollWidth") <= 390
        await page.click("text=Forget all choices >> nth=0")
        await page.click("button:has-text('Forget 1 item')")
        await page.click("text=Bring it back")
        await page.wait_for_selector(".remembered li")
        assert app.memory.everything() and not errors
        await b.close()
