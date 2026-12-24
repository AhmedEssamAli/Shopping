"""The restock list: how long each thing lasts in this house, and what to buy this week.

What is recorded: ticking "Done: order placed" keeps the lines of that order (`bought`). You can also say "bought it" or
type how long one lasts. Comparing is not buying, so a comparison alone teaches nothing.

How long an item lasts: the days between two purchases, divided by the pieces of the first one. Buying two bottles and
coming back after 20 days means 10 days a bottle. The middle value of the latest gaps counts, so one holiday or one big
offer does not move it. Purchases on neighbouring days count as one.

What is on the list: the list comes once a week. An item that runs out within half a week is due now; one that runs out
later in the week is shown, not ticked. Rounding to the nearest list, not always up, keeps the house from filling up.
"""
from __future__ import annotations

import json
import math
import sqlite3
import zlib
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from statistics import median

from .memory import meaning, request_key
from .models import ItemRequest, now_utc

WEEK = 7
DUE = 3  # days: runs out this soon, so buy it now rather than with the next list
GAPS = 6  # the latest gaps that count: habits change
STOPPED = 3  # not bought for this many times its usual gap: you probably stopped
HAND = "hand-"  # the "order" of things you said you bought
SAME_TRIP = 1  # days between purchases that are really one shopping trip
SLOT = (3, 18)  # Thursday 18:00, before the weekend (Monday is 0). An assumption; Settings changes it.

SCHEMA = """
CREATE TABLE IF NOT EXISTS bought (rid TEXT, line TEXT, qty INTEGER, shop TEXT, at TEXT, PRIMARY KEY (rid, line));
CREATE TABLE IF NOT EXISTS restock (line TEXT PRIMARY KEY, days REAL, wait TEXT, off INTEGER DEFAULT 0, at TEXT);
"""


def item_key(line: str) -> str:
    """The same item in other words has the same key. Made when read, never stored: the item tree grows."""
    return f"{zlib.crc32(repr(meaning(line) or request_key(ItemRequest(line))).encode()) & 0xFFFFFFFF:08x}"


@dataclass
class Habit:
    """One item: what you bought, and when it runs out."""
    key: str
    line: str
    trips: list[tuple[date, int]] = field(default_factory=list)  # (day, pieces), oldest first
    typed: float | None = None  # days that one piece lasts, typed by you: beats what is learned
    since: date | None = None  # when you typed it
    wait: date | None = None  # "not now": not before this day
    off: bool = False
    by_hand: bool = False  # the last purchase is an "I bought it" from today, so it can be undone

    @property
    def usual(self) -> int:
        """Pieces you buy at a time."""
        return max(1, round(median(q for _, q in self.trips[-GAPS:]))) if self.trips else 1

    @property
    def gaps(self) -> list[float]:
        """Days that one piece lasted, for each of the latest gaps."""
        return [(b - a).days / q for (a, q), (b, _) in zip(self.trips, self.trips[1:])][-GAPS:]

    @property
    def piece(self) -> float | None:
        """Days one piece lasts."""
        if self.typed:
            return self.typed
        return median(self.gaps) if self.gaps else None

    @property
    def last(self) -> date | None:
        return self.trips[-1][0] if self.trips else None

    @property
    def out(self) -> date | None:
        """The day it runs out, as far as shopper can tell."""
        if self.piece is None:
            return None
        if not self.trips:
            return self.since
        day, qty = self.trips[-1]
        return day + timedelta(days=round(qty * self.piece))

    @property
    def sure(self) -> bool:
        """Learned from at least three purchases, or typed."""
        return bool(self.typed) or len(self.gaps) >= 2

    def need(self) -> int:
        """Pieces to buy: what you usually buy, or enough to reach the next list."""
        return min(99, max(self.usual, math.ceil(WEEK / self.piece - 0.25)) if self.piece else self.usual)

    def stopped(self, today: date) -> bool:
        if self.typed or not self.trips or self.piece is None:
            return False
        day, qty = self.trips[-1]
        return (today - day).days > max(STOPPED * qty * self.piece, 4 * WEEK)


@dataclass
class Plan:
    """What the page shows."""
    now: list[Habit] = field(default_factory=list)  # due: ticked
    soon: list[Habit] = field(default_factory=list)  # may run out before the next list: not ticked
    later: list[Habit] = field(default_factory=list)
    waiting: list[Habit] = field(default_factory=list)  # "not now"
    once: list[Habit] = field(default_factory=list)  # bought once: one more purchase and shopper knows the gap
    stopped: list[Habit] = field(default_factory=list)
    off: list[Habit] = field(default_factory=list)

    def find(self, key: str) -> Habit | None:
        return next((h for group in vars(self).values() for h in group if h.key == key), None)


class Restock:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        db.executescript(SCHEMA)

    # ---- what you bought ----
    def record(self, rid: str, shop: str, lines: list[ItemRequest], at: datetime | None = None) -> None:
        """One placed order. A line counts once per comparison, and keeps its first date when the order is ticked again."""
        first = self.db.execute("SELECT MIN(at) FROM bought WHERE rid=?", (rid,)).fetchone()[0]
        self.drop(rid, shop, commit=False)
        pieces: dict[str, int] = {}
        for r in lines:
            pieces[r.query] = pieces.get(r.query, 0) + r.qty
        self.db.executemany("INSERT OR REPLACE INTO bought VALUES (?,?,?,?,?)",
                            [(rid, q, n, shop, first or (at or now_utc()).isoformat()) for q, n in pieces.items()])
        self.db.commit()

    def drop(self, rid: str, shop: str, commit: bool = True) -> None:
        """The order was not placed after all. Lines read back by ``learn_past`` have no shop, so they all go."""
        self.db.execute("DELETE FROM bought WHERE rid=? AND shop IN (?, '')", (rid, shop))
        if commit:
            self.db.commit()

    def bought_today(self, line: str, qty: int) -> None:
        """Bought outside shopper, or without ticking Done."""
        now = now_utc()
        self.undo_today(line)
        self.db.execute("INSERT OR REPLACE INTO bought VALUES (?,?,?,'',?)", (f"{HAND}{now.astimezone().date()}", line, qty, now.isoformat()))
        self.db.commit()

    def undo_today(self, line: str) -> None:
        rid, key = f"{HAND}{now_utc().astimezone().date()}", item_key(line)
        for (other,) in self.db.execute("SELECT line FROM bought WHERE rid=?", (rid,)).fetchall():
            if item_key(other) == key:
                self.db.execute("DELETE FROM bought WHERE rid=? AND line=?", (rid, other))
        self.db.commit()

    def learn_past(self) -> int:
        """Orders placed before shopper kept their lines: when every order of a comparison was ticked, all its lines were
        bought. A comparison with only some orders ticked does not say which lines, so it is left out."""
        rows = self.db.execute("SELECT o.rid, MIN(o.at), COUNT(*), MAX(o.of), r.lines FROM orders o JOIN results r ON r.id=o.rid "
                               "WHERE r.lines IS NOT NULL AND o.rid NOT IN (SELECT rid FROM bought) GROUP BY o.rid").fetchall()
        done = 0
        for rid, at, n, of, lines in rows:
            if n >= of:
                self.record(rid, "", [ItemRequest(q, k) for q, k in json.loads(lines)], datetime.fromisoformat(at))
                done += 1
        return done

    # ---- what you said ----
    def _set(self, line: str, **values) -> None:
        """Change what you said about an item. Other wordings of it are one item, so their rows go."""
        key, old = item_key(line), None
        for row in self.db.execute("SELECT line, days, wait, off FROM restock ORDER BY at").fetchall():
            if item_key(row[0]) == key:
                old = dict(zip(("days", "wait", "off"), row[1:]))
                self.db.execute("DELETE FROM restock WHERE line=?", (row[0],))
        new = {"days": None, "wait": None, "off": 0, **(old or {}), **values}
        self.db.execute("INSERT INTO restock VALUES (?,?,?,?,?)", (line, new["days"], new["wait"], new["off"], now_utc().isoformat()))
        self.db.commit()

    def lasts(self, line: str, days: float | None) -> None:
        """One piece lasts this many days. None: learn it from what you buy."""
        self._set(line, days=days, off=0, wait=None)

    def not_now(self, line: str, until: date) -> None:
        self._set(line, wait=until.isoformat())

    def stop(self, line: str, off: bool = True) -> None:
        self._set(line, off=int(off), wait=None)

    # ---- the list ----
    def habits(self) -> list[Habit]:
        out: dict[str, Habit] = {}
        for rid, line, qty, at in self.db.execute("SELECT rid, line, qty, at FROM bought ORDER BY at"):
            key, day = item_key(line), datetime.fromisoformat(at).astimezone().date()
            h = out.setdefault(key, Habit(key, line))
            h.line = line  # the newest spelling
            h.by_hand = rid == f"{HAND}{datetime.now().date()}"
            if h.trips and (day - h.trips[-1][0]).days <= SAME_TRIP:
                h.trips[-1] = (h.trips[-1][0], h.trips[-1][1] + qty)
            else:
                h.trips.append((day, qty))
        for line, days, wait, off, at in self.db.execute("SELECT line, days, wait, off, at FROM restock ORDER BY at"):
            key = item_key(line)
            h = out.setdefault(key, Habit(key, line))
            h.typed, h.off = days, bool(off)
            h.wait, h.since = date.fromisoformat(wait) if wait else None, datetime.fromisoformat(at).astimezone().date()
        return list(out.values())

    def plan(self, today: date | None = None) -> Plan:
        today = today or datetime.now().date()
        p = Plan()
        for h in self.habits():
            if h.off:
                p.off.append(h)
            elif h.stopped(today):
                p.stopped.append(h)
            elif h.out is None:
                if h.trips:
                    p.once.append(h)
            else:
                left = (h.out - today).days
                (p.waiting if left < WEEK and h.wait and h.wait > today else p.now if left <= DUE else p.soon if left < WEEK else p.later).append(h)
        for group in (p.now, p.soon, p.later, p.waiting):
            group.sort(key=lambda h: (h.out, h.line.lower()))
        for group in (p.once, p.stopped, p.off):
            group.sort(key=lambda h: (h.last or date.min, h.line.lower()), reverse=True)
        return p


def last_slot(now: datetime, day: int, hour: int) -> datetime:
    """The latest moment the weekly list was due."""
    at = (now - timedelta(days=(now.weekday() - day) % WEEK)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return at if at <= now else at - timedelta(days=WEEK)


def next_day(now: datetime, day: int, hour: int) -> date:
    """The day "Not this week" ends: the next weekly list, or the one after when the next is less than half a week away."""
    at = (last_slot(now, day, hour) + timedelta(days=WEEK)).date()
    return at if (at - now.date()).days > DUE else at + timedelta(days=WEEK)


def slot(store) -> tuple[int, int] | None:
    """When the list comes, as (day, hour); None when you turned it off."""
    text = store.pref("restock_when")
    if text == "off":
        return None
    return tuple(int(x) for x in text.split(":")) if text else SLOT


LATE = timedelta(hours=36)  # the PC was off: still useful the next day, not three days later


async def tell(app, now: datetime | None = None) -> bool:
    """Send this week's list once, when its time has come and something is due."""
    now, when = now or datetime.now(), slot(app.store)
    if when is None:
        return False
    at = last_slot(now, *when)
    if (app.store.pref("restock_told") or "") >= at.isoformat() or now - at > LATE:
        return False
    app.store.set_pref("restock_told", at.isoformat())  # first, so a failure cannot send it every minute
    due = app.restock.plan(now.date()).now
    if not due:
        return False
    names = ", ".join(h.line for h in due[:4]) + (f" and {len(due) - 4} more" if len(due) > 4 else "")
    await app.notify(f"Your list is ready: {len(due)} item{'s' if len(due) != 1 else ''}", names, "/restock")
    return True
