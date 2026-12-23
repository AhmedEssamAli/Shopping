"""The item tree and the two ways to enter an item: one line, or separate boxes."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from shopper import catalog
from shopper.catalog import read, tree
from shopper.entry import entry_of, read_entry
from shopper.parsing import parse_local
from shopper.rowform import understand
from shopper.web import create_app
from test_browser_cdp import CHROMIUM
from test_memory import core
from test_saving import live  # noqa: F401


def fields(line):
    e = entry_of(parse_local(line)[0])
    return e.item, e.brand, e.type, e.size, e.pieces, e.qty


def choices(answer):
    return {g["label"]: g["options"] for g in answer["groups"]}


@pytest.mark.parametrize("line,want", [
    ("30 eggs", ("eggs", "", "", "", 30, 1)),
    ("30 red eggs", ("eggs", "", "red", "", 30, 1)),  # a tray, not 30 packs
    ("2 eggs", ("eggs", "", "", "", 2, 1)),
    ("2 Juhayna skimmed milk 1L", ("milk", "Juhayna", "skimmed", "1L", 1, 2)),
    ("juhayna milk full cream 6x1L", ("milk", "Juhayna", "full cream", "1L", 6, 1)),
    ("rice al doha basmati 5kg", ("rice", "Al Doha", "basmati", "5kg", 1, 1)),
    ("sunflower oil crystal 2.2L", ("oil", "Crystal", "sunflower", "2.2L", 1, 1)),
    ("60 pampers size 4", ("pampers", "Pampers", "size 4", "", 60, 1)),
    ("3 diapers", ("diapers", "", "", "", 1, 3)),
    ("100 tea bags lipton", ("tea", "Lipton", "", "", 100, 1)),
    ("lipton green tea 25 bags", ("green tea", "Lipton", "", "", 25, 1)),
    ("socks", ("socks", "", "", "", 1, 1)),  # not in the tree: kept as typed
])
def test_a_line_fills_only_what_it_says(line, want):
    assert fields(line) == want


@pytest.mark.parametrize("line,want", [
    ("30 بيضة", ("eggs", "", "", "", 30, 1)),
    ("٢ لبن جهينة كامل الدسم لتر", ("milk", "Juhayna", "full cream", "1L", 1, 2)),
    ("ارز بسمتي الضحى 5 كيلو", ("rice", "Al Doha", "basmati", "5kg", 1, 1)),
    ("نص كيلو جبنة فيتا دومتي", ("feta cheese", "Domty", "", "500g", 1, 1)),
    ("شاي العروسة", ("tea", "El Arosa", "", "", 1, 1)),
])
def test_arabic_without_a_key(line, want):
    assert fields(line) == want


def test_the_kind_decides_what_a_word_means():
    kind = lambda x: read(x).kind.name  # noqa: E731
    assert (kind("chocolate milk"), kind("milk chocolate"), kind("egg noodles"), kind("tomato paste")) == \
        ("flavoured milk", "chocolate", "noodles", "tomato paste")
    assert read("crystal oil").brand == "Crystal" and read("crystal glasses").brand == ""
    assert kind("tuna in olive oil") == "tuna" and kind("chips salt vinegar") == "chips"
    assert read("Nestle Nescafe Classic Coffee").brand == "Nescafe"
    assert parse_local("yougurt")[0].query == "yogurt" and parse_local("juhayna milk")[0].query == "juhayna milk"  # only a mistake is changed
    assert read_entry("socks").type == ""


def test_choices_are_real_and_narrow():
    eggs = choices(understand("30 eggs"))
    assert "30" in eggs["Pack of"] and "red" in eggs["Type"] and "Size" not in eggs  # eggs have no litres
    milk, mine = choices(understand("milk")), choices(understand("milk juhayna"))
    assert "1L" in milk["Size"] and "plant milk" in milk["Kind"] and len(milk["Brand"]) > 15
    assert "skimmed" in mine["Type"] and len(mine["Type"]) < len(milk["Type"]) and set(mine["Size"]) <= set(milk["Size"])
    assert "Almarai" in mine["Brand"]  # another brand stays one tap away
    assert "yogurt" in choices(understand("yog"))["Item"] and "Juhayna" in choices(understand("juh"))["Brand"]
    assert "milk" in choices(understand("juhayna"))["Item"]
    assert understand("socks")["known"] is False and understand("")["groups"] == []
    f = understand(fields={"item": "30 red eggs", "brand": "", "kind": ""})  # the Item box fills the other boxes
    assert (f["item"], f["kind"], f["pieces"]) == ("eggs", "red", "30")
    for k in tree().kinds.values():  # every kind of the trunk answers
        understand(k.name)


def test_the_tree_grows_with_what_this_pc_has_seen():
    try:
        assert "Zzmilk" not in choices(understand("milk"))["Brand"]
        n = catalog.grow(["Juhayna Skimmed Milk 3L"] * 3 + ["Wool socks"])
        assert n == 3 and "3L" in choices(understand("milk"))["Size"]
    finally:
        catalog.grow([])


def test_names_this_pc_has_seen(tmp_path):
    from shopper.cli import names_seen
    assert names_seen(core(tmp_path)) == []


def test_the_tree_file_holds_no_products_or_prices():
    text = (Path(catalog.__file__).parent / "data" / "catalog.json").read_text(encoding="utf-8")
    assert "EGP" not in text and "http" not in text and len(tree().kinds) > 200


def test_switch_endpoint_and_a_line_sent_unread(tmp_path):
    app = core(tmp_path)
    c = TestClient(create_app(app))
    assert c.get("/tree?line=eggs").status_code == 404 and c.post("/entry/boxes").status_code == 404  # the access key
    assert c.get("/tree?t=k&line=30 eggs").json()["pieces"] == "30"
    assert "data-way=line>" in c.get("/?t=k").text  # one line is the usual way
    assert c.post("/entry/boxes?t=k").status_code == 204 and "data-way=boxes>" in c.get("/?t=k").text
    assert c.post("/entry/other?t=k").status_code == 404
    # Compare pressed before the page had read the line: the server reads it.
    c.post("/list/add?t=k", data={"typed": ["30 eggs", "2 rice 5kg, tea", ""], "item": ["", "", ""], "qty": ["2", "", ""]})
    assert [(i.query, i.qty) for i in app.list_items()] == [("30 eggs", 2), ("rice 5kg", 2), ("tea", 1)]


async def test_both_ways_in_a_browser(live):  # noqa: F811
    from playwright.async_api import async_playwright
    if not Path(CHROMIUM).exists():
        pytest.skip("needs a Chromium binary")
    url, app = live
    async with async_playwright() as pw:
        b = await pw.chromium.launch(executable_path=CHROMIUM)
        page = await b.new_page(viewport={"width": 390, "height": 844})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(f"{url}/?t=k")
        line, val = page.locator("[name=typed]"), lambda n, i: page.locator(f"[name={n}]").nth(i).input_value()
        opt = lambda f, x: page.locator(f".itemrow.on .opt[data-f={f}]").get_by_text(x, exact=True)  # noqa: E731
        await line.first.fill("30 eggs")
        await opt("kind", "red").click()  # a tap writes the line
        await page.wait_for_function("()=>document.querySelector('[name=typed]').value==='red eggs 30 pcs'")
        assert await val("pieces", 0) == "30" and await page.locator(".opt[aria-pressed=true]").all_inner_texts() == ["red", "30"]
        await line.first.press("Enter")  # to the next row
        await page.keyboard.type("3 juhayna milk")
        await opt("size", "1L").click()
        await page.wait_for_function("()=>document.querySelectorAll('[name=typed]')[1].value==='juhayna milk 1L'||document.querySelectorAll('[name=typed]')[1].value==='Juhayna milk 1L'")
        assert await val("qty", 1) == "3"
        assert await page.evaluate("document.documentElement.scrollWidth") <= 390
        await line.nth(1).press("Enter")
        await page.keyboard.type("rice 5kg, tea")  # two items in one line become two rows
        await page.keyboard.press("Enter")
        await page.wait_for_function("()=>document.querySelectorAll('[name=item]')[3]?.value==='tea'")
        await page.click("text=Separate boxes")
        assert [await val(n, 1) for n in ("item", "brand", "amount", "unit", "qty")] == ["milk", "Juhayna", "1", "L", "3"]
        last = page.locator(".itemrow").last
        await last.locator("[name=item]").fill("60 pampers size 4")
        await last.locator("[name=brand]").focus()
        await page.wait_for_function("()=>[...document.querySelectorAll('[name=kind]')].pop().value==='size 4'")
        assert await last.locator("[name=brand]").input_value() == "Pampers" and await last.locator("[name=pieces]").input_value() == "60"
        await page.reload()  # the switch and the list are kept
        assert await page.locator("[name=brand]").nth(1).is_visible() and await val("brand", 1) == "Juhayna"
        await page.click("text=Compare prices")
        await page.wait_for_url("**/r/**")
        lines = [(r.request.query, r.request.qty) for r in list(app.results.values())[-1].items]
        assert lines[:3] == [("red eggs 30 pcs", 1), ("Juhayna milk 1L", 3), ("rice 5kg", 1)] and not errors
        await b.close()
