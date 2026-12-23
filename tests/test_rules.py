"""Replacement rules per item: what shopper may take when a shop does not have your product."""
import pytest
from fastapi.testclient import TestClient

from shopper.bot import check_keyboard, parse_callback, pick_keyboard
from shopper.models import ItemRequest, Offer
from shopper.web import create_app
from test_memory import core

I = ItemRequest
MILK = I("Juhayna full cream milk 1L")
NONE = {"a": [("Almarai Full Cream Milk 1L", 45.0), ("Juhayna Skimmed Milk 1L", 48.0), ("Juhayna Full Cream Milk 500ml", 30.0),
              ("Almarai Chocolate Milk 1L", 40.0), ("Juhayna Full Cream Milk 200ml", 12.0)]}


def rows(shop, name, price):
    return [Offer(shop, name, price, f"https://{shop}/{price}")]


async def plan(app, line=MILK):
    result, _, rid = await app.run([line])
    return result, rid, (result.best.assignments.get(0) if result.best else None)


@pytest.mark.parametrize("rule,product,why", [
    ("brand", "Juhayna Skimmed Milk 1L", "another type or pack"),
    ("any", "Almarai Full Cream Milk 1L", "another brand"),
    ("size", "Juhayna Full Cream Milk 500ml", "another size"),
    ("skip", None, None)])
async def test_each_rule_takes_only_what_it_allows(tmp_path, rule, product, why):
    app = core(tmp_path, NONE)
    app.memory.set_rule(MILK, rule)
    _, _, m = await plan(app)
    assert (m.offer.name if m else None) == product
    if m:
        assert not m.exact and m.replaced == why


async def test_your_own_product_always_wins_over_a_cheaper_replacement(tmp_path):
    app = core(tmp_path, {**NONE, "b": [("Juhayna Full Cream Milk 1L", 60.0)]})
    for rule in ("brand", "any", "size", "skip"):
        app.memory.set_rule(MILK, rule)
        _, _, m = await plan(app)
        assert (m.offer.name, m.exact) == ("Juhayna Full Cream Milk 1L", True), rule


async def test_a_flavour_never_replaces_the_plain_product(tmp_path):
    app = core(tmp_path, {"a": [("Juhayna Chocolate Milk 1L", 40.0), ("Almarai Chocolate Milk 1L", 39.0)]})
    for rule in ("brand", "any"):
        app.memory.set_rule(MILK, rule)
        assert (await plan(app))[2] is None, rule


async def test_default_rule_own_rule_and_back(tmp_path):
    app = core(tmp_path, NONE)
    assert app.memory.default_rule() == "ask" and app.memory.set_rule(None, "any")
    assert (await plan(app))[2].replaced == "another brand"
    app.memory.set_rule(MILK, "skip")
    assert (await plan(app))[2] is None
    app.memory.set_rule(MILK, "")  # follows the default again
    assert (await plan(app))[2].replaced == "another brand"
    assert not app.memory.set_rule(None, "") and not app.memory.set_rule(MILK, "whatever")


async def test_rule_change_replans_without_a_search_and_survives_a_restart(tmp_path):
    app = core(tmp_path, NONE)
    _, rid, _ = await plan(app)
    assert app.set_rule(rid, 0, MILK.query, "any") == "ok"
    assert app.results[rid].best.assignments[0].replaced == "another brand"
    assert app.set_rule(rid, 0, "another line", "any") == "stale" and app.set_rule("nope", 0, MILK.query, "any") == "gone"
    again = core(tmp_path, NONE)
    assert again.results[rid].items[0].rule == "any" and again.results[rid].best.assignments[0].replaced == "another brand"


async def test_wider_search_only_where_the_rule_found_nothing(tmp_path):
    app = core(tmp_path, {"a": [], "b": [("Juhayna Full Cream Milk 1L", 60.0)]})
    asked = {"a": [], "b": []}

    def shop(name, own):
        async def search(query, limit=12):
            asked[name].append(query)
            return own if len(asked[name]) == 1 else NONE_OFFERS
        return search
    NONE_OFFERS = rows("a", "Almarai Full Cream Milk 1L", 45.0)
    app.adapters["a"].search = shop("a", [])
    app.adapters["b"].search = shop("b", rows("b", "Juhayna Full Cream Milk 1L", 60.0))
    app.memory.set_rule(MILK, "any")
    result, _, _ = await plan(app)
    assert len(asked["a"]) == 2 and "Juhayna" not in asked["a"][1] and len(asked["b"]) == 1
    assert result.items[0].matches["a"].replaced == "another brand" and result.best.assignments[0].exact


async def test_second_search_failure_keeps_the_first_prices(tmp_path):
    app = core(tmp_path, NONE)
    calls = []

    async def search(query, limit=12):
        calls.append(query)
        if len(calls) > 1:
            raise RuntimeError("the shop is down")
        return rows("a", "Almarai Chocolate Milk 1L", 40.0)
    app.adapters["a"].search = search
    app.memory.set_rule(MILK, "any")
    result, _, m = await plan(app)
    assert len(calls) == 2 and m is None and result.items[0].candidates["a"]


async def test_chosen_size_stays_when_the_line_has_none(tmp_path):
    """A 1L milk chosen for "Juhayna full cream milk" must not become 200 ml at another shop."""
    sizes = lambda a, b: [("Juhayna Full Cream Milk 1L", a), ("Juhayna Full Cream Milk 200ml", b)]  # noqa: E731
    app = core(tmp_path, {"a": sizes(50.0, 12.0), "b": sizes(49.0, 11.0)})
    line = I("Juhayna full cream milk")
    result, rid, _ = await plan(app, line)
    del result.items[0].candidates["b"]  # shop b did not answer on the day of the choice
    app._replan(rid)
    app.feedback(rid, "pick", 0, card=next(c for c in result.items[0].cards if c.size == "1L").key)
    app.memory.db.execute("UPDATE picks SET canonical=?", (line.query,))  # as an older version saved it
    again, _, _ = await plan(app, line)
    assert {m.offer.name for m in again.items[0].matches.values() if m and m.exact} == {"Juhayna Full Cream Milk 1L"}


COFFEE = {"a": [("Nescafe Classic Coffee Jar 200g", 310.0), ("Nescafe Classic Pouch 200g", 250.0)], "b": [("Nescafe Classic Jar 200g", 289.0)]}


async def test_page_controls(tmp_path):
    app = core(tmp_path, COFFEE)
    c = TestClient(create_app(app))
    page = c.post("/compare?t=k", data={"item": ["Nescafe classic 200g"]}, follow_redirects=True)
    rid, line = page.url.path.split("/")[-1], "Nescafe classic 200g"
    assert "Not final" in page.text and "Any of these is fine" in page.text and "If it is missing" in page.text
    done = c.post(f"/r/{rid}/rule?t=k", data={"item": 0, "line": line, "rule": "any"}, follow_redirects=True).text
    assert "Not final" not in done and "Right product?" not in done and "Any of these is fine" not in done
    assert app.results[rid].best.assignments[0].offer.price == 250.0
    c.post(f"/r/{rid}/rule?t=k", data={"item": 0, "line": line, "rule": "size"})
    assert app.memory.rule_of(I(line)) == "size"
    c.post(f"/r/{rid}/rule?t=k", data={"item": 0, "line": line, "rule": "nonsense"})
    assert app.memory.rule_of(I(line)) == "size"  # not one of the rules: nothing changes
    assert c.post(f"/r/{rid}/rule", data={"item": 0, "line": line, "rule": "any"}).status_code == 404  # the key is needed


async def test_rule_on_the_list_and_for_every_item(tmp_path):
    app = core(tmp_path, COFFEE)
    app.add_to_list([I("Juhayna milk 1L"), I("rice")])
    c = TestClient(create_app(app))
    home = c.get("/?t=k").text
    assert home.count("If it is missing") == 2 and "When your product is missing" in home
    assert c.post("/list/rule?t=k", data={"index": 0, "line": "Juhayna milk 1L", "rule": "brand"}).status_code == 200
    assert app.memory.rule_of(I("Juhayna milk 1L")) == "brand" and app.memory.rule_of(I("rice")) == ""
    assert c.post("/list/rule?t=k", data={"index": 0, "line": "rice", "rule": "x"}).status_code == 400
    assert c.post("/rule?t=k", data={"rule": "any"}).status_code == 200 and app.memory.default_rule() == "any"
    assert c.post("/rule?t=k", data={"rule": ""}).status_code == 400 and c.post("/rule", data={"rule": "ask"}).status_code == 404


async def test_left_out_and_replacement_wording(tmp_path):
    app = core(tmp_path, NONE)
    app.memory.set_rule(MILK, "skip")
    _, rid, _ = await plan(app, MILK)
    result, _, rid = await app.run([MILK, I("Almarai chocolate milk 1L")])
    assert "you want only your own product" in app.chat_text(rid) and "Not found anywhere" not in app.chat_text(rid)
    app.set_rule(rid, 0, MILK.query, "any")
    page = TestClient(create_app(app)).get(f"/r/{rid}?t=k").text
    assert "Replacement, another brand" in page and "replacement: another brand" in app.chat_text(rid)


async def test_telegram_any_button(tmp_path):
    app = core(tmp_path, COFFEE)
    result, rid, _ = await plan(app, I("Nescafe classic 200g"))
    data = pick_keyboard(app, result, rid, 0).inline_keyboard[-1][0].callback_data
    action, r, i, tag = parse_callback(data)
    assert (action, r, i) == ("any", rid, 0) and len(data.encode()) <= 64
    app.set_rule(rid, 0, "Nescafe classic 200g", "any")
    assert check_keyboard(result, rid) is None  # nothing left to ask


async def test_telegram_any_then_choose_again(tmp_path):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from telegram.ext import CallbackQueryHandler

    from shopper.bot import build_bot
    app = core(tmp_path, COFFEE)
    app.settings.telegram_token, app.settings.allowed_chat_ids = "123456:TEST", {42}
    result, rid, _ = await plan(app, I("Nescafe classic 200g"))
    handler = next(h for h in build_bot(app).handlers[0] if isinstance(h, CallbackQueryHandler))

    async def press(data):
        query = SimpleNamespace(data=data, answer=AsyncMock(), edit_message_text=AsyncMock())
        await handler.callback(SimpleNamespace(callback_query=query, effective_chat=SimpleNamespace(id=42),
                                               effective_message=SimpleNamespace(reply_text=AsyncMock())), None)
        return query.edit_message_text.call_args
    said = await press(pick_keyboard(app, result, rid, 0).inline_keyboard[-1][0].callback_data)
    assert "any of them, the cheapest" in said.args[0] and app.results[rid].items[0].rule == "any"
    again = said.kwargs["reply_markup"].inline_keyboard[0][0].callback_data
    assert "Which one do you mean?" in (await press(again)).args[0] and app.results[rid].items[0].needs_pick
