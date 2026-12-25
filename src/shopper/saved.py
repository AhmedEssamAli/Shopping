"""Saves an open comparison to SQLite, so a restart of `shopper serve` loses nothing.

What is kept, for SNAPSHOT_DAYS: every offer that was fetched, the lines and quantities, the
filters and the order limit, the products you chose, the fees read live from the shops, and
the state of the orders (Done ticks, what each cart push did, the last removed line).

The plan is not stored. It is made again from the offers, and App compares it with the
fingerprint saved here: a Done tick or a cart push stays only if that shop's lines are the same.
"""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime

from .memory import Recall
from .models import ItemRequest, Offer, PlatformFees
from .service import CompareResult, ItemResult

SNAPSHOT_DAYS = 7
VERSION = 1
OFFER = ("platform", "name", "price", "url", "sku", "regular_price", "in_stock", "cart_ref", "image")


def _line_out(r: ItemResult) -> dict:
    c = r.recall
    return {"query": r.request.query, "qty": r.request.qty,
            "offers": {p: [[getattr(o, f) for f in OFFER] + [o.fetched_at.isoformat()] for o in offers]
                       for p, offers in r.candidates.items()},
            "recall": c and {"pins": c.pins, "canonical": c.canonical, "rejected": sorted(map(list, c.rejected)),
                             "avoid": sorted(c.avoid), "rule": c.rule, "own_rule": c.own_rule, "brand": c.brand,
                             "at": c.at, "prices": c.prices, "second": c.second, "second_line": c.second_line, "second_name": c.second_name}}


def _line_in(d: dict) -> ItemResult:
    c = d["recall"]
    recall = c and Recall(c["pins"], c["canonical"], {tuple(x) for x in c["rejected"]}, frozenset(c["avoid"]),
                         c.get("rule", "ask"), c.get("own_rule", False), c.get("brand", ""), c.get("at", ""), c.get("prices", {}), c.get("second", {}),
                         c.get("second_line", ""), c.get("second_name", ""))
    offers = {p: [Offer(**dict(zip(OFFER, row)), fetched_at=datetime.fromisoformat(row[-1])) for row in rows]
              for p, rows in d["offers"].items()}
    return ItemResult(ItemRequest(d["query"], d["qty"]), candidates=offers, recall=recall or None)


def dump(result: CompareResult, state: dict) -> str:
    """``state``: JSON-ready order state from App, plus "removed" as (index, line) or None."""
    state = dict(state)
    if state.get("removed"):
        i, line = state["removed"]
        state["removed"] = [i, _line_out(line)]
    return json.dumps({
        "v": VERSION, "items": [_line_out(r) for r in result.items], "platforms": result.platforms,
        "errors": result.errors, "created_at": result.created_at.isoformat(), "max_orders": result.max_orders,
        "exact_only": result.exact_only, "skipped": result.skipped, "excluded": sorted(result.excluded), "brands": sorted(result.brands),
        "live_fees": {p: asdict(f) for p, f in result.live_fees.items()}, "state": state}, ensure_ascii=False)


def load(text: str) -> tuple[CompareResult, dict] | None:
    """The comparison (not planned yet) and its order state. None for a version this code cannot read."""
    d = json.loads(text)
    if d.get("v") != VERSION:
        return None
    result = CompareResult([_line_in(x) for x in d["items"]], d["platforms"], [], d["errors"], [],
                           created_at=datetime.fromisoformat(d["created_at"]), max_orders=d["max_orders"],
                           exact_only=d["exact_only"], excluded=set(d["excluded"]), brands=set(d["brands"]),
                           live_fees={p: PlatformFees(**f) for p, f in d["live_fees"].items()}, skipped=d.get("skipped", []))
    state = d["state"]
    if state.get("removed"):
        state["removed"] = (state["removed"][0], _line_in(state["removed"][1]))
    return result, state
