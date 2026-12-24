"""What each shop had the last time, and which slow shops can still win.

An Instashop search is a page in Shopping Chrome: some seconds for each line, and the longest wait is for an item the shop
does not sell. So shopper keeps the last answer of every shop and searches a slow shop only while it can still change the
plan. "Can" is generous on purpose:

- a price seen in the last KEEP_DAYS counts as KNOWN times that price (10% lower than it was), and as it is when it was
  read for this comparison or less than NEW before it;
- a line never searched there counts as an exact match at GUESS times the best price found elsewhere, so a new item is
  looked for. Once ENOUGH lines of the basket are known, the shop's own best bargain takes the place of GUESS;
- a line the shop did not have in MISSES searches in a row counts as not sold there, until the answer is KEEP_DAYS old;
- minimum orders and free-delivery limits count lower too, so a low guess cannot hide a shop behind its own minimum.

With those numbers the planner runs as usual. A shop that is in no plan better than the best real one is left out, and
the page says so. A price that fell by more than 10% since the last look is the case this can miss.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from .models import ItemRequest, Match, Offer, PlatformFees, now_utc
from .optimizer import optimise

KEEP_DAYS = 30
KNOWN, GUESS = 0.90, 0.75
MISSES = 2
NEW = timedelta(hours=1)  # an answer this fresh is the price
ENOUGH = 4  # known lines before a shop's own price level replaces GUESS
FIELDS = ("name", "price", "url", "sku", "in_stock")


@dataclass
class Seen:
    times: int  # searches in a row, inside KEEP_DAYS
    offers: list[Offer]
    at: datetime


class Shelf:
    """The last answer of every shop for every search phrase."""

    def __init__(self, db: sqlite3.Connection):
        self.db = db
        db.execute("CREATE TABLE IF NOT EXISTS shelf (shop TEXT, phrase TEXT, at TEXT, times INTEGER, offers TEXT, PRIMARY KEY (shop, phrase))")

    def save(self, shop: str, phrase: str, offers: list[Offer], now: datetime | None = None) -> None:
        now = now or now_utc()
        old = self.db.execute("SELECT times FROM shelf WHERE shop=? AND phrase=? AND at>=?", (shop, phrase, _since(now))).fetchone()
        self.db.execute("INSERT OR REPLACE INTO shelf VALUES (?,?,?,?,?)", (shop, phrase, now.isoformat(), (old[0] if old else 0) + 1,
                        json.dumps([[getattr(o, f) for f in FIELDS] for o in offers], ensure_ascii=False)))

    def commit(self, now: datetime | None = None) -> None:
        self.db.execute("DELETE FROM shelf WHERE at<?", (_since(now or now_utc()),))
        self.db.commit()

    def load(self, phrases: set[str], now: datetime | None = None) -> dict[tuple[str, str], Seen]:
        marks = ",".join("?" * len(phrases))
        rows = self.db.execute(f"SELECT shop, phrase, times, offers, at FROM shelf WHERE at>=? AND phrase IN ({marks})", (_since(now or now_utc()), *phrases))
        return {(shop, phrase): Seen(times, [Offer(shop, **dict(zip(FIELDS, row))) for row in json.loads(offers)], datetime.fromisoformat(at))
                for shop, phrase, times, offers, at in rows}


def _since(now: datetime) -> str:
    return (now - timedelta(days=KEEP_DAYS)).isoformat()


@dataclass
class Memo:
    """What one shop's last answers say about this basket."""
    matches: dict[int, Match]
    unknown: list[int]  # never searched there, or too long ago
    absent: list[int]  # not sold there, as far as shopper knows

    fresh: set[int] = field(default_factory=set)  # searched in this comparison: the price is the price

    def copy(self) -> "Memo":
        return Memo(dict(self.matches), list(self.unknown), list(self.absent), set(self.fresh))

    def learn(self, matches: dict[int, Match], searched: set[int]) -> None:
        self.fresh |= searched
        self.unknown = [i for i in self.unknown if i not in searched]
        self.matches = {**{i: m for i, m in self.matches.items() if i not in searched}, **matches}

    def guess(self, best: dict[int, float]) -> float:
        """How cheap a line never searched here may be, against the best price elsewhere: as cheap as this shop's best
        bargain in the basket, once enough lines are known."""
        ratios = [m.offer.price / best[i] for i, m in self.matches.items() if m.exact and best.get(i)]
        return max(GUESS, min(1.0, min(ratios) * KNOWN)) if len(ratios) >= ENOUGH else GUESS

    def hope(self, best: dict[int, float], requests: list[ItemRequest], shop: str) -> dict[int, Match]:
        """The best this shop can be expected to offer."""
        low = {i: m if i in self.fresh else replace(m, offer=replace(m.offer, price=m.offer.price * KNOWN)) for i, m in self.matches.items()}
        guess = self.guess(best)
        for i in self.unknown:
            low[i] = Match(requests[i], Offer(shop, "", best.get(i, 0.0) * guess, ""), 100.0, True)
        return low

    def next_line(self, lines: set[int], best: dict[int, float], requests: list[ItemRequest]) -> int:
        """The line whose real price can settle most: what nobody has, then new lines, then the largest amounts."""
        def weight(i: int) -> tuple:
            price = best.get(i, self.matches[i].offer.price if i in self.matches else 0.0)
            return i in best, i not in self.unknown, -price * requests[i].qty, i
        return min(lines, key=weight)


def memo(shop: str, phrases: list[list[str]], known: dict[tuple[str, str], Seen], match, began: datetime) -> Memo:
    """``phrases``: per line, the phrase the search uses, then the plain one of the line. ``match(line, offers)``: the
    offer shopper would take, or None. ``began``: when this comparison did."""
    out = Memo({}, [], [])
    for i, (first, *rest) in enumerate(phrases):
        seen = used = known.get((shop, first))
        m = match(i, seen.offers) if seen else None
        if not seen:  # you chose a product since: the plain search helps only when it has that product
            used = next((known[shop, p] for p in rest if (shop, p) in known), None)
            m = match(i, used.offers) if used else None
            m = m if m and m.exact else None
        if m:
            out.matches[i] = m
            if used.at >= began - NEW:
                out.fresh.add(i)
        elif seen and (seen.times >= MISSES or seen.at >= began):  # one empty answer can be bad luck, but not twice in one comparison
            out.absent.append(i)
        else:
            out.unknown.append(i)
    return out


def could_win(real: dict[str, dict[int, Match]], waiting: dict[str, Memo], requests: list[ItemRequest], fees: dict[str, PlatformFees],
              max_orders: int, exact_only: bool = False) -> tuple[list[str], dict[int, float]]:
    """The waiting shops that are in a plan better than the best real plan, the strongest first: for one order, for two, up
    to ``max_orders``, because the page offers each of them. Also the best real price per line."""
    best: dict[int, float] = {}
    for found in real.values():
        for i, m in found.items():
            if m.exact:
                best[i] = min(best.get(i, m.offer.price), m.offer.price)
    hope = {s: w.hope(best, requests, s) for s, w in waiting.items()}
    low = {s: _lower(fees.get(s, PlatformFees())) for s in waiting}
    proposals = optimise({**real, **hope}, len(requests), {**fees, **low}, max_orders, exact_only)
    out: dict[str, None] = {}
    for k in range(max_orders, 0, -1):
        for p in proposals:
            if len(p.platforms) <= k:
                new = [s for s in p.platforms if s in waiting]
                if not new:
                    break
                out.update(dict.fromkeys(new))
    return list(out), best


def _lower(f: PlatformFees) -> PlatformFees:
    less = lambda v: v * GUESS if v is not None else None  # noqa: E731
    return replace(f, min_order=f.min_order * GUESS, free_delivery_over=less(f.free_delivery_over), small_order_below=less(f.small_order_below))
