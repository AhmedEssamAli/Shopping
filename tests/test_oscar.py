"""Oscar's own site, from a real search answer, and prices that could not be read again."""
import json
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest

from shopper.adapters.oscar import OscarAdapter
from shopper.adapters.talabat import BLOCK_PAUSE, KEEP_OLD, Blocked
from shopper.config import load_settings
from shopper.matching import best_match
from shopper.models import ItemRequest, Offer, now_utc
from shopper.report import old_prices, to_chat, to_html, to_text
from test_memory import core
from test_talabat_noon import snap, talabat

PAGE = (Path(__file__).parent / "fixtures" / "oscar_search_juhayna_milk.html").read_text(encoding="utf-8")


def test_oscar_reads_name_price_stock_link_and_photo():
    offers = {o.name: o for o in OscarAdapter().parse(PAGE)}
    assert len(offers) == 6
    o = offers["Juhayna Full Cream Milk 1.5L"]
    assert o.price == 77.95 and o.in_stock and o.url.startswith(f"https://www.oscarstores.com/product/{o.sku}/") and o.image.startswith("https://www.oscarstores.com/")
    assert not offers["Juhayna Full Cream Milk 1L"].in_stock
    assert [o for o in offers.values() if o.regular_price and o.regular_price > o.price]


async def test_oscar_search_ranks_the_item_first_and_leaves_out_sold_out():
    a, sent = OscarAdapter(), []

    def shop(request):
        sent.append(request.content.decode())
        return httpx.Response(200, text=PAGE)
    a._client = httpx.AsyncClient(transport=httpx.MockTransport(shop))
    offers = await a.search("juhayna full cream milk")
    assert sent == ["txtsearch=juhayna+full+cream+milk"] and all(o.in_stock for o in offers)
    assert offers[0].name == "Juhayna Full Cream Milk 1.5L"
    await a.close()


def test_an_error_page_is_not_an_empty_shop():
    a = OscarAdapter()
    assert a.parse("<p>Showing 0 results</p>") == []
    for page in ("<h1>Maintenance</h1>", "<p>Showing 12 results</p><div>new design</div>"):
        with pytest.raises(RuntimeError, match="may have changed"):
            a.parse(page)


def test_rayeb_is_not_milk():
    offers = OscarAdapter().best("juhayna full cream milk", PAGE)
    m = best_match(ItemRequest("Juhayna full cream milk 1L"), offers)
    assert m is None or not m.exact  # 1 L is sold out; rayeb of the same brand and size is another product
    assert best_match(ItemRequest("Juhayna full cream rayeb milk 1L"), offers).exact


def test_quail_eggs_are_not_eggs():
    quail = [Offer("oscar", "Extra Quail Eggs 12Pcs", 32, "u")]
    m = best_match(ItemRequest("eggs 12 pcs"), quail)
    assert m is None or not m.exact
    assert best_match(ItemRequest("quail eggs 12 pcs"), quail).exact


def test_oscar_is_on_and_its_fees_are_marked_as_not_known():
    p = load_settings().platforms["oscar"]
    assert p.enabled and p.status == "live" and not p.fees.verified


# ---- talabat behind a bot check -----------------------------------------------
MENU = {"initialState": {"groceryStore": {"deliveryFee": 0, "minimumOrderValue": 40}, "categories": [
    {"slug": "c", "subCategories": [{"slug": f"s{i}", "count": 1} for i in range(30)]}]}}
MILK = {"title": "Juhayna Milk 1L", "slug": "m", "price": 40, "originalPrice": 40, "sku": "1", "stockAmount": 5}


def behind_check(a, items=None, status=403):
    """talabat as seen from the cloud: the menu comes, the items do not."""
    calls = []

    def site(request):
        calls.append(request.url.path)
        if request.url.path.endswith("menu.json"):
            return httpx.Response(200, json={"pageProps": MENU})
        return httpx.Response(status, headers={"cf-mitigated": "challenge"}, text="Just a moment...")
    a._client = httpx.AsyncClient(transport=httpx.MockTransport(site))
    return calls


async def test_a_bot_check_stops_the_download_and_old_prices_keep_their_date(tmp_path):
    a = talabat(tmp_path)
    old = snap([MILK], age=timedelta(days=3))
    a.cache_path.write_text(json.dumps(old), encoding="utf-8")
    calls = behind_check(a)
    s = await a.refresh()
    assert len(calls) <= 3  # the menu and at most two aisles already on their way, not all 30
    assert s["blocked"] and s["failed"] == 30 and s["items"][0]["at"] == old["fetched_at"]
    a._snapshot = s
    [o] = await a.search("juhayna milk")
    assert o.fetched_at == datetime.fromisoformat(old["fetched_at"]) and "bot check" in a.warning()
    n = len(calls)
    await a.search("milk")
    assert a._bg is None and len(calls) == n  # it waits before asking again
    s["fetched_at"] = (now_utc() - BLOCK_PAUSE).isoformat()
    await a.snapshot()
    assert a._bg is not None
    await a._bg
    again = await a.refresh()
    assert again["items"][0]["at"] == old["fetched_at"]  # still the first date after more failures
    await a.close()


async def test_old_prices_are_dropped_and_no_prices_is_an_error(tmp_path):
    a = talabat(tmp_path)
    a.cache_path.write_text(json.dumps(snap([MILK], age=KEEP_OLD)), encoding="utf-8")
    behind_check(a)
    a._snapshot = await a.refresh()
    assert a._snapshot["items"] == []
    with pytest.raises(RuntimeError, match="bot check.*no usable prices"):  # not "does not sell it"
        await a.search("milk")
    await a.close()


async def test_prices_with_a_wrong_new_date_from_before_the_fix_are_not_trusted(tmp_path):
    a = talabat(tmp_path)
    a.cache_path.write_text(json.dumps({**snap([MILK]), "failed": 30}), encoding="utf-8")
    behind_check(a)
    assert (await a.refresh())["items"] == []
    a._snapshot = None
    a.cache_path.write_text(json.dumps({**snap([MILK]), "failed": 2}), encoding="utf-8")  # a few aisles: the date is right for most
    assert len((await a.refresh())["items"]) == 1
    await a.close()


async def test_a_check_on_the_menu_keeps_fees_and_prices(tmp_path):
    a = talabat(tmp_path)
    a.cache_path.write_text(json.dumps(snap([MILK], age=timedelta(days=1))), encoding="utf-8")

    async def no(route, **kw):
        raise Blocked("talabat shows a bot check")
    a._get = no
    a._snapshot = await a.refresh()
    assert a._snapshot["blocked"] and len(a._snapshot["items"]) == 1 and a.live_fees().min_order == 40


async def test_the_plan_says_that_its_prices_are_old(tmp_path):
    app = core(tmp_path, {"noon": [("Juhayna Milk 1L", 50.0)], "seoudi": [("Juhayna Milk 1L", 90.0)]})
    shop, plain = app.adapters["noon"], app.adapters["noon"].search

    async def search(q, limit=12):
        offers = await plain(q)
        for o in offers:
            o.fetched_at = now_utc() - timedelta(days=3)
        return offers
    shop.search, shop.warning = search, lambda: "talabat shows a bot check"
    result, text, _ = await app.run([ItemRequest("Juhayna milk 1L")])
    day = (now_utc() - timedelta(days=3)).astimezone().strftime("%d %b")
    assert old_prices(result, result.best, app.settings) == f"Noon ({day})"
    assert "Old prices:" in to_html(result, app.settings, app.adapters) and "Old prices" in to_chat(result, app.settings, app.adapters)
    said = to_text(result, app.settings, app.adapters)
    assert "Old prices, check them in the shop" in said and "bot check" in said
    shop.search = plain
    result, _, _ = await app.run([ItemRequest("Juhayna milk 1L")])
    assert not old_prices(result, result.best, app.settings)
