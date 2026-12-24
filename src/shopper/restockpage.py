"""The restock list on the page: what runs out this week, and one form to compare it, correct it or stop it."""
from __future__ import annotations

from datetime import date, datetime
from html import escape

from fastapi import FastAPI, Form, HTTPException, Query
from fastapi.responses import RedirectResponse

from .app import App
from .icons import icon, item_mark
from .models import ItemRequest
from .restock import Habit, item_key, next_day, slot

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _day(d: date) -> str:
    return f"{d:%a} {d.day} {d:%b}"


def _n(k: float, what: str) -> str:
    k = round(k)
    return f"{k} {what}{'' if k == 1 else 's'}"


def _why(h: Habit, today: date) -> str:
    """Why it is on the list, in one line. A guess says that it is one."""
    if h.piece is None:
        return f"Bought once, on {_day(h.last)}." if h.last else ""
    lasts = f"One lasts about {_n(max(1, h.piece), 'day')}"
    if h.typed:
        source = f"{lasts}, as you typed."
    else:
        source = f"{lasts}, from {_n(len(h.trips), 'purchase')}." + ("" if h.sure else " A first guess.")
    if not h.trips:
        return f"Not bought through shopper yet. {source}"
    return f"{'Runs out' if h.out >= today else 'Ran out'} about {_day(h.out)}. {source}"


def _button(action: str, q: str, h: Habit, text: str) -> str:
    return (f"<button class='quiet small' formaction='/restock/{action}{q}' name=one value='{escape(h.line)}' "
            f"aria-label='{text}: {escape(h.line)}'>{text}</button>")


def _row(h: Habit, q: str, today: date, ticked: bool, listed: set[str]) -> str:
    line = escape(h.line)
    days = "" if h.piece is None else f"{h.piece:.3g}"
    note = " <span class=on>On your list</span>" if h.key in listed else ""
    acts = (_button("undo", q, h, "Undo I bought it") if h.by_hand else _button("bought", q, h, "I bought it"))
    acts += _button("back", q, h, "List it again") if h.off else _button("wait", q, h, "Not this week") if ticked else ""
    acts += "" if h.off else _button("stop", q, h, "Never list it")
    return (f"<li><input type=checkbox name=pick value='{line}' aria-label='Buy {line}'{' checked' if ticked else ''}>{item_mark(h.line)}"
            f"<div class=what><b>{line}</b>{note}<p>{_why(h, today)}</p></div>"
            f"<label class=howmany><span>Buy</span><input type=number name=qty min=1 max=99 value={h.need()} aria-label='How many {line}'></label>"
            f"<input type=hidden name=line value='{line}'>"
            f"<details class='choose below'><summary>Change</summary><div class=rowactions>{acts}</div>"
            f"<div class=lasts><label>One lasts <input type=number name=days min=0.2 max=730 step=any value='{days}' "
            f"onkeydown=\"if(event.key==='Enter'){{event.preventDefault();this.closest('.lasts').querySelector('button').click()}}\"> days</label>"
            f"{_button('lasts', q, h, 'Save')}</div></details></li>")


def when_html(core: App, q: str) -> str:
    at = slot(core.store)
    day, hour = at or (3, 18)
    days = "".join(f"<option value={i}{' selected' if i == day else ''}>{d}</option>" for i, d in enumerate(DAYS))
    hours = "".join(f"<option value={i}{' selected' if i == hour else ''}>{i:02d}:00</option>" for i in range(24))
    said = f"{DAYS[day]} at {hour:02d}:00" if at else "off"
    return (f"<details class=choose><summary>Weekly notification: {said}</summary><form method=post action='/restock/when{q}' class=weekly>"
            f"<label>Day<select name=day>{days}</select></label><label>Time<select name=hour>{hours}</select></label>"
            f"<div class=rowactions><button class='quiet small'>Save</button>"
            + (f"<button class=link formaction='/restock/quiet{q}'>Turn off</button>" if at else "")
            + "</div><p class='muted small'>shopper must be open at that time, or within the next 36 hours. Turn on notifications in "
              "<a href='#app'>Settings</a> to get it on your phone.</p></form></details>")


def html(core: App, q: str, today: date | None = None) -> str:
    today = today or datetime.now().date()
    p = core.restock.plan(today)
    listed = {item_key(i.query) for i in core.list_items()}
    rows = lambda group, ticked=False: "".join(_row(h, q, today, ticked, listed) for h in group)  # noqa: E731
    fold = lambda title, group: (f"<details class='choose group'><summary>{title} ({len(group)})</summary>"  # noqa: E731
                                 f"<ul class='list restock'>{rows(group)}</ul></details>") if group else ""
    known = p.now + p.soon + p.later + p.waiting
    top = (f"<ul class='list restock'>{rows(p.now, True)}</ul>" if p.now else
           f"<p>Nothing runs out in the next days.{f' Next: {escape(p.later[0].line)}, about {_day(p.later[0].out)}.' if p.later and not p.soon else ''}</p>"
           if known else "<p>Nothing to list yet. shopper learns from what you buy: press <b>Done: order placed</b> under an order. After the "
           "second purchase of an item it knows how long it lasts. To start today, add an item below.</p>")
    folds = (fold("May run out before the next list", p.soon) + fold("Not this week", p.waiting) + fold("Later", p.later)
             + fold("Bought once: type how long it lasts, or wait for the second purchase", p.once)
             + fold("Not bought for a long time", p.stopped) + fold("Never listed", p.off))
    acts = (f"<div class=actions><button formaction='/restock/compare{q}'>{icon('search')}Compare the ticked items</button>"
            f"<button class=quiet formaction='/restock/list{q}'>{icon('list-checks')}Add to the list</button></div>") if known or folds else ""
    usual = "".join(f"<option value='{escape(line)}'>" for line, _ in core.store.common_lines(20))
    add = (f"<form method=post action='/restock/add{q}' class=addhabit><label class=grow>Add an item you buy again and again"
           f"<input name=line list=usual placeholder='Juhayna full cream milk 1L' required maxlength=120></label>"
           f"<label>One lasts, days<input type=number name=days min=0.2 max=730 step=any value=7 required></label>"
           f"<button class=quiet>{icon('plus')}Add</button><datalist id=usual>{usual}</datalist></form>")
    form = f"<form method=post action='/restock/compare{q}'>{top}{acts}{folds}</form>" if known or folds else top
    return f"<h2 id=restock>{icon('repeat-2')}Running out this week</h2><div class=panel>{form}{add}{when_html(core, q)}</div>"


def shop_note(core: App) -> str:
    """One line on the Shop tab."""
    n = len(core.restock.plan().now)
    return (f"<p class='notice small'><b>{_n(n, 'item')} running out this week.</b> <a href='#restock'>See the list</a></p>") if n else ""


def register(api: FastAPI, core: App, check, q, review_page) -> None:
    def back(t: str | None) -> RedirectResponse:
        return RedirectResponse(f"/{q(t)}#restock", status_code=303)

    def number(text: str) -> float:
        try:
            x = float(text.replace(",", "."))
        except ValueError:
            x = 0
        if not 0.2 <= x <= 730:
            raise HTTPException(status_code=400, detail="Type how many days one lasts, from 0.2 to 730.")
        return x

    @api.get("/restock")
    async def open_restock(t: str | None = Query(None)):  # the address in the weekly notification
        check(t)
        return back(t)

    @api.post("/restock/{action}")
    async def restock(action: str, pick: list[str] = Form([]), line: list[str] = Form([]), qty: list[str] = Form([]),
                      days: list[str] = Form([]), one: str = Form(""), day: int = Form(3), hour: int = Form(18), t: str | None = Query(None)):
        check(t)
        many = {x: max(1, min(int(n), 99)) for x, n in zip(line, qty) if n.isdigit()}
        habits = core.restock
        if action in ("compare", "list"):
            chosen = [ItemRequest(x, many.get(x, 1)) for x in dict.fromkeys(pick)]
            if not chosen:
                raise HTTPException(status_code=400, detail="Tick at least one item.")
            if action == "compare":
                return review_page(chosen, t, core.settings.max_orders, False)
            core.restock_list(chosen)
            return RedirectResponse(f"/{q(t)}#go-lists", status_code=303)
        if action == "add":
            text = " ".join(line[0].split())[:120] if line else ""
            if not text or not days:
                raise HTTPException(status_code=400, detail="Type an item.")
            habits.lasts(text, number(days[0]))
        elif action == "when":
            if not (0 <= day < 7 and 0 <= hour < 24):
                raise HTTPException(status_code=400, detail="Choose a day and a time.")
            core.store.set_pref("restock_when", f"{day}:{hour}")
        elif action == "quiet":
            core.store.set_pref("restock_when", "off")
        elif one not in line:
            raise HTTPException(status_code=400, detail="Open the list again and press the button once more.")
        elif action == "bought":
            habits.bought_today(one, many.get(one, 1))
        elif action == "undo":
            habits.undo_today(one)
        elif action == "wait":
            habits.not_now(one, next_day(datetime.now(), *(slot(core.store) or (3, 18))))
        elif action == "stop":
            habits.stop(one)
        elif action == "back":
            habits.stop(one, off=False)
        elif action == "lasts":
            text = dict(zip(line, days)).get(one, "").strip()
            habits.lasts(one, number(text) if text else None)
        else:
            raise HTTPException(status_code=404)
        return back(t)
