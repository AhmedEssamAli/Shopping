"""The restock list: learned from orders marked Done, corrected by you, sent once a week."""
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from shopper.app import App
from shopper.models import ItemRequest as Item, now_utc
from shopper.restock import LATE, last_slot, next_day, tell
from shopper.web import create_app
from test_memory import core

MILK, RICE = Item("milk 1L", 2), Item("rice 5kg")
SHOPS = {"noon": [("Juhayna Milk 1L", 50.0), ("Doha Rice 5kg", 400.0)], "seoudi": [("Juhayna Milk 1L", 90.0), ("Doha Rice 5kg", 200.0)]}


def bought(app, line: str, *days_ago: int, qty: int = 1) -> None:
    for n in days_ago:
        app.restock.record(f"{line}{n}", "noon", [Item(line, qty)], now_utc() - timedelta(days=n))


def lines(group) -> list[str]:
    return [h.line for h in group]


def web(app) -> TestClient:
    return TestClient(create_app(app))


async def test_done_records_what_was_bought_and_undone_forgets_it(tmp_path):
    app = core(tmp_path, SHOPS)
    _, _, rid = await app.run([MILK, RICE])
    assert not app.restock.habits()  # comparing is not buying
    app.mark_done(rid, "noon")
    app.mark_done(rid, "noon")  # twice is once
    [milk] = app.restock.habits()
    assert (milk.line, milk.trips[0][1]) == ("milk 1L", 2)
    app.mark_done(rid, "seoudi")
    assert len(app.restock.plan().once) == 2
    app.mark_done(rid, "noon", False)
    assert lines(app.restock.habits()) == ["rice 5kg"]


def test_how_long_one_lasts(tmp_path):
    app = core(tmp_path)
    bought(app, "milk 1L", 40, 20, 0, qty=2)  # two bottles last 20 days
    [h] = app.restock.habits()
    assert (h.piece, h.usual, h.sure) == (10, 2, True) and (h.out - h.last).days == 20
    bought(app, "eggs 30 pcs", 70, 60, 50, 10, 0)  # one long gap, a holiday, does not move it
    assert next(h for h in app.restock.habits() if "eggs" in h.line).piece == 10


def test_other_words_are_the_same_item_and_neighbouring_days_one_trip(tmp_path):
    app = core(tmp_path)
    bought(app, "30 eggs", 21, 20)
    bought(app, "eggs 30 pcs", 0)
    [h] = app.restock.habits()
    assert h.line == "eggs 30 pcs" and [q for _, q in h.trips] == [2, 1]


def test_what_is_due_soon_later_and_stopped(tmp_path):
    app = core(tmp_path)
    bought(app, "milk 1L", 14, 7)  # runs out today
    bought(app, "rice 5kg", 35, 15)  # in 5 days
    bought(app, "sugar 1kg", 31, 1)  # in 29 days
    bought(app, "tuna 185g", 100, 90)  # every 10 days, then nothing for 90
    bought(app, "honey 500g", 3)
    p = app.restock.plan()
    assert [lines(g) for g in (p.now, p.soon, p.later, p.stopped, p.once)] == [
        ["milk 1L"], ["rice 5kg"], ["sugar 1kg"], ["tuna 185g"], ["honey 500g"]]


def test_enough_pieces_to_reach_the_next_list(tmp_path):
    app = core(tmp_path)
    app.restock.lasts("bread", 2)
    app.restock.lasts("milk 1L", 7)
    assert {h.line: h.need() for h in app.restock.habits()} == {"bread": 4, "milk 1L": 1}


def test_orders_from_before_the_update_count_when_all_were_done(tmp_path):
    app = core(tmp_path)
    for rid, of in (("whole", 1), ("half", 2)):
        app.store.db.execute("INSERT INTO results (id, created_at, html, lines) VALUES (?,?,?,?)",
                             (rid, now_utc().isoformat(), "x", f'[["{rid} milk 1L", 3]]'))
        app.store.place_order(rid, "noon", 10, 10, of, None)
    app = App(app.settings)
    assert [(h.line, h.trips[0][1]) for h in app.restock.habits()] == [("whole milk 1L", 3)]
    app.restock.drop("whole", "noon")  # Done taken back later
    assert not app.restock.habits()


def test_the_page_from_empty_to_a_comparison(tmp_path):
    app = core(tmp_path)
    c = web(app)
    assert "To start today, add an item below" in c.get("/?t=k").text
    c.post("/restock/add?t=k", data={"line": "milk <b>1L", "days": "3"})
    page = c.get("/?t=k").text
    assert "milk &lt;b&gt;1L" in page and "<b>1 item running out this week.</b>" in page and "Not bought through shopper yet" in page
    out = c.post("/restock/compare?t=k", data={"line": ["milk 1L", "rice 5kg"], "qty": ["3", "1"], "pick": ["milk 1L"]}).text
    assert "Check your list" in out and "Nothing searched yet" in out and "rice" not in out.split("<form")[1]
    assert c.post("/restock/compare?t=k", data={"line": "milk 1L", "qty": "3"}).status_code == 400
    assert c.post("/restock/add?t=k", data={"line": "milk", "days": "0"}).status_code == 400
    assert c.get("/restock").status_code == 404  # no key
    r = c.get("/restock?t=k", follow_redirects=False)
    assert r.headers["location"] == "/?t=k#restock"


def test_add_to_the_list_keeps_one_line_per_item(tmp_path):
    app = core(tmp_path)
    app.save_list([Item("eggs 30 pcs", 1), Item("salt")])
    web(app).post("/restock/list?t=k", data={"line": ["30 eggs", "milk 1L"], "qty": ["2", "1"], "pick": ["30 eggs", "milk 1L"]})
    assert [(i.query, i.qty) for i in app.list_items()] == [("eggs 30 pcs", 2), ("salt", 1), ("milk 1L", 1)]


def test_corrections(tmp_path):
    app = core(tmp_path)
    bought(app, "milk 1L", 14, 7)
    c = web(app)

    def press(action, **more):
        r = c.post(f"/restock/{action}?t=k", data={"line": "milk 1L", "qty": "2", "days": "7", "one": "milk 1L", **more}, follow_redirects=False)
        assert r.status_code == 303
        return app.restock.plan()
    assert lines(press("wait").waiting) == ["milk 1L"]
    assert lines(app.restock.plan(next_day(datetime.now(), 3, 18)).now) == ["milk 1L"]  # back with the next list
    p = press("bought")
    assert p.later[0].trips[-1][1] == 2 and p.later[0].by_hand and "Undo I bought it" in c.get("/?t=k").text
    assert lines(press("undo").waiting) == ["milk 1L"]
    assert lines(press("stop").off) == ["milk 1L"]
    assert not press("back").off
    assert press("lasts", days="30").later[0].piece == 30
    assert press("lasts", days="").now[0].piece == 7  # emptied: learned again
    assert c.post("/restock/stop?t=k", data={"one": "salt", "line": "milk 1L"}).status_code == 400


async def test_the_weekly_notice_comes_once_and_not_too_late(tmp_path):
    app, said = core(tmp_path), []

    async def notify(title, body, path, keep=True):
        said.append((title, body, path))
    app.notify = notify
    thursday = datetime.now().replace(hour=18, minute=5, second=0, microsecond=0)
    thursday += timedelta(days=(3 - thursday.weekday()) % 7)
    assert not await tell(app, thursday) and not said  # nothing due: silent
    app.restock.lasts("milk 1L", 7)
    assert not await tell(app, thursday)  # this week's moment has passed
    week = thursday + timedelta(days=7)
    assert not await tell(app, week - timedelta(hours=1))
    assert await tell(app, week) and not await tell(app, week + timedelta(minutes=1))
    assert said == [("Your list is ready: 1 item", "milk 1L", "/restock")]
    assert not await tell(app, week + timedelta(days=7) + LATE)  # the PC was off for too long
    app.store.set_pref("restock_when", "off")
    assert not await tell(app, week + timedelta(days=14)) and len(said) == 1


def test_the_time_of_the_list(tmp_path):
    assert last_slot(datetime(2026, 12, 24, 17), 3, 18) == datetime(2026, 12, 17, 18)  # Thursday, one hour before
    assert last_slot(datetime(2026, 12, 24, 18), 3, 18) == datetime(2026, 12, 24, 18)
    assert next_day(datetime(2026, 12, 26, 9), 3, 18) == date(2026, 12, 31)
    assert next_day(datetime(2026, 12, 24, 9), 3, 18) == date(2026, 12, 31)  # the same evening is not "next week"
    app = core(tmp_path)
    c = web(app)
    c.post("/restock/when?t=k", data={"day": 5, "hour": 9})
    assert "Weekly notification: Saturday at 09:00" in c.get("/?t=k").text
    c.post("/restock/quiet?t=k")
    assert "Weekly notification: off" in c.get("/?t=k").text


def test_clearing_the_answers_keeps_the_purchases(tmp_path):
    app = core(tmp_path)
    bought(app, "milk 1L", 14, 7)
    app.memory.forget_all(app.learner)
    assert app.restock.plan().now
