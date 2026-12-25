"""talabat Mart and Carrefour, read aisle by aisle in a real browser against a copy of the pages. The copy is made from the
saved data route; the live page itself was not seen yet (see the notes in talabat_pages.py)."""
import json
import os
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

from shopper.adapters import build_adapters, talabat_pages
from shopper.adapters.talabat import BLOCK_PAUSE, TalabatShopAdapter
from shopper.adapters.talabat_pages import TalabatPageAdapter, aisle_map
from shopper.browser import BrowserSession
from shopper.catalog import tree
from shopper.config import load_settings
from shopper.matching import best_match
from shopper.models import ItemRequest, now_utc

CHROMIUM = os.environ.get("BROWSER_EXECUTABLE", "/opt/pw-browsers/chromium")
FIX = Path(__file__).parent / "fixtures"
MILK = json.loads((FIX / "talabat_items_long_life_milk.json").read_text(encoding="utf-8"))["pageProps"]["initialState"]["itemsData"]
SUBS = [("milk", "fresh-milk", 35), ("milk", "long-life-milk", 23), ("dairy-eggs", "cheese", 162), ("dairy-eggs", "eggs", 3),
        ("cooking-baking", "rice", 5), ("stationery-games", "stationery", 9), ("tobacco", "nicotine-pouches", 9)]
CHECK = "<html><head><title>Just a moment...</title></head><body><form id=challenge-form></form></body></html>"
needs_browser = pytest.mark.skipif(not Path(CHROMIUM).exists(), reason="needs a Chromium binary")


def item(sku, title, price=50.0, stock=5):
    return {"title": title, "slug": f"p-{sku}", "price": price, "originalPrice": price, "sku": str(sku), "stockAmount": stock}


def page_of(items, n=1, pages=1, sub=None):
    data = {"props": {"pageProps": {"initialState": {"itemsData": {"items": items, "currentPage": n, "pageCount": pages}}}},
            "query": {"subCategorySlug": sub} if sub else {}}
    return f"<html><head><title>talabat</title></head><body><script id=__NEXT_DATA__ type='application/json'>{json.dumps(data)}</script></body></html>"


class Site:
    """talabat.com: ``aisles`` maps "category/aisle" to its pages of items. Remembers every page that was opened."""

    def __init__(self, aisles):
        self.aisles, self.opened, self.answer = aisles, [], None

    async def handle(self, route):
        url = urlparse(route.request.url)
        if route.request.resource_type != "document":
            return await route.abort()
        aisle, q = "/".join(url.path.split("/")[5:7]), parse_qs(url.query)
        n = int(q.get("page", ["1"])[0])
        assert q["aid"] == ["8192"]
        self.opened.append((url.path.split("/")[3], aisle, n))
        status, body = self.answer or (200, None)
        pages = self.aisles.get(aisle, [[]])
        await route.fulfill(status=status, content_type="text/html", body=body or page_of(pages[n - 1], n, len(pages), aisle.split("/")[1]))


@pytest.fixture
async def shop(tmp_path, monkeypatch):
    """Two shops in one Chromium, with a site of your own."""
    from playwright.async_api import async_playwright
    monkeypatch.setattr(talabat_pages, "PAGE_GAP_S", 0)

    async def menu(self, route, **_):
        assert route == "menu.json"  # products are never asked from the data route
        cats = {}
        for c, s, n in SUBS:
            cats.setdefault(c, []).append({"slug": s, "count": n})
        return {"initialState": {"groceryStore": {"deliveryFee": 9.0, "minimumOrderValue": 40},
                                 "categories": [{"slug": c, "subCategories": subs} for c, subs in cats.items()]}}

    monkeypatch.setattr(TalabatShopAdapter, "_get", menu)
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path=CHROMIUM)
        ctx = await b.new_context()
        site = Site({"milk/fresh-milk": [[item(1, "Juhayna Full Cream Fresh Milk 1L", 58)]], "milk/long-life-milk": [MILK["items"]],
                     "dairy-eggs/eggs": [[item(7, "White Eggs 30 Pieces", 140)]]})
        await ctx.route("**/*", site.handle)
        session = SimpleNamespace(new_page=ctx.new_page, settings=SimpleNamespace(captures_dir=tmp_path / "captures"))

        def make(branch=793312, **kw):
            return TalabatPageAdapter(f"talabat_{branch}", "talabat Mart", 8192, branch, "a-shop", tmp_path, session=session, wait_s=1,
                                      skip_categories=("tobacco",), **kw)
        yield SimpleNamespace(site=site, make=make, home=tmp_path)
        await b.close()


@needs_browser
async def test_only_the_aisles_of_the_item_are_opened_and_kept_for_a_day(shop):
    a = shop.make()
    m = best_match(ItemRequest("Almarai full fat milk 1L"), await a.search("Almarai full fat milk"))
    assert m.exact and m.offer.price == 55 and "/a-shop/product/" in m.offer.url and m.offer.fetched_at > now_utc() - timedelta(minutes=1)
    assert [x[1] for x in shop.site.opened] == ["milk/fresh-milk", "milk/long-life-milk"]
    assert a.live_fees().delivery_fee == 9 and a.live_fees().min_order == 40 and not a.warning()
    again = shop.make()  # after a restart
    assert await again.search("skimmed milk") is not None and len(shop.site.opened) == 2
    assert "Juhayna Full Cream Fresh Milk 1L" in again.titles()
    for x in again._state()["aisles"].values():
        x["at"] = (now_utc() - timedelta(hours=25)).isoformat()
    await again.search("milk")
    assert len(shop.site.opened) == 4


@needs_browser
async def test_a_bot_check_stops_every_talabat_shop(shop):
    mart, carrefour = shop.make(), shop.make(743103)
    await mart.search("eggs")
    for x in mart._state()["aisles"].values():
        x["at"] = (now_utc() - timedelta(days=2)).isoformat()
    for answer in ((403, CHECK), (200, CHECK), (429, "slow down")):
        shop.site.answer, before = answer, len(shop.site.opened)
        (shop.home / "talabat_check.json").unlink(missing_ok=True)
        with pytest.raises(RuntimeError, match="bot check in Shopping Chrome"):
            await mart.search("milk")
        assert len(shop.site.opened) == before + 1  # one page, no second try
        with pytest.raises(RuntimeError, match="bot check"):
            await carrefour.search("milk")
        assert len(shop.site.opened) == before + 1  # and the other shop does not try
    mart.keep_page = True  # --debug: a check of this run still stops it, an earlier one does not
    with pytest.raises(RuntimeError, match="bot check"):
        await mart.search("milk")
    assert len(shop.site.opened) == before + 1
    mart._began = now_utc()
    with pytest.raises(RuntimeError, match="bot check"):
        await mart.search("milk")
    assert len(shop.site.opened) == before + 2
    mart.keep_page = False
    eggs = await mart.search("eggs")
    assert eggs[0].price == 140 and eggs[0].fetched_at < now_utc() - timedelta(days=1)  # the older price, with its own date
    assert "does not go around it" in mart.warning()
    shop.site.answer = None
    (shop.home / "talabat_check.json").write_text(json.dumps({"at": (now_utc() - BLOCK_PAUSE).isoformat()}))
    assert await carrefour.search("milk") and not carrefour.warning() and not mart.warning()


@needs_browser
async def test_a_page_without_product_data_is_saved_and_not_tried_for_every_line(shop):
    a = shop.make()
    shop.site.answer = (200, "<html><head><title>talabat</title></head><body>New design</body></html>")
    with pytest.raises(RuntimeError, match="send me that folder"):
        await a.search("milk")
    with pytest.raises(RuntimeError, match="send me that folder"):
        await a.search("eggs")
    assert len(shop.site.opened) == 1 and len(list(shop.home.glob("captures/*/failed-search-*/page.html"))) == 1
    assert not (shop.home / "talabat_check.json").exists()


@needs_browser
async def test_long_aisles_are_read_page_by_page_and_the_limit_is_said(shop, monkeypatch):
    monkeypatch.setattr(talabat_pages, "MAX_PAGES", 3)
    shop.site.aisles["dairy-eggs/cheese"] = [[item(100 + n, f"Domty Feta Cheese {n}00g", 40 + n)] for n in range(1, 6)]
    a = shop.make()
    assert len(await a.search("feta cheese")) == 3 and [x[2] for x in shop.site.opened] == [1, 2, 3]
    assert "cheese (3 of 5 pages)" in a.warning()
    a._partly.clear()
    assert not a.warning()


@needs_browser
async def test_a_second_page_that_shows_the_first_again_is_not_counted(shop, monkeypatch):
    first = page_of([item(1, "Egyptian Rice 1kg", 30)], 1, 3, "rice")
    shop.site.answer = (200, first)
    a = shop.make()
    assert len(await a.search("rice")) == 1 and "rice (1 of 3 pages)" in a.warning()


@needs_browser
async def test_items_outside_the_tree(shop):
    a = shop.make()
    shop.site.aisles["stationery-games/stationery"] = [[item(9, "Stationery Set", 20)]]
    assert (await a.search("stationery set"))[0].price == 20
    with pytest.raises(RuntimeError, match="does not know in which talabat aisle"):
        await a.search("qwertyuiop")
    assert await a.aisles_for("nicotine pouches chocolate") == []  # a known kind that this shop has no aisle for


def test_every_kind_has_an_aisle():
    kinds = {k.name for k in tree().kinds.values()}
    assert set(aisle_map()) <= kinds and kinds - set(aisle_map()) <= {"ice"}


def test_mart_and_carrefour_are_read_in_chrome_when_there_is_one():
    s = load_settings()
    with_chrome = build_adapters(s, BrowserSession(s))
    pages = {n for n, a in with_chrome.items() if isinstance(a, TalabatPageAdapter)}
    assert pages == {"talabat_793312", "talabat_743103"} and all(with_chrome[n].slow for n in pages)
    assert not any(isinstance(a, TalabatPageAdapter) for a in build_adapters(s, None).values())
