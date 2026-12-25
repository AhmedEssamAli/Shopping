"""The spec's measures, read from the event log (see docs/spec-bulk-ordering-and-ui.md).

- time from the review step to "Compare" (how long checking a list takes)
- quantity changes per comparison (each one would have been a new search before)
- share of split plans whose orders were all ticked "Done"
"""
from __future__ import annotations

from datetime import datetime, timedelta
from statistics import median

from .models import now_utc


def spending(orders: list[dict]) -> dict:
    """What the orders you ticked cost, and what splitting them saved.

    Saved = the whole basket at the cheapest single shop that had everything, minus what you spent. A basket counts
    only when all its orders are placed and such a shop existed. A total you did not type counts as planned."""
    baskets: dict[str, list[dict]] = {}
    for o in orders:
        baskets.setdefault(o["rid"], []).append(o)
    month, months, saved_all = datetime.now().astimezone().strftime("%Y-%m"), {}, 0.0
    spent = lambda o: o["paid"] if o["paid"] is not None else o["planned"]  # noqa: E731
    for rows in baskets.values():
        when = datetime.fromisoformat(rows[0]["at"]).astimezone().strftime("%Y-%m")
        m = months.setdefault(when, {"baskets": 0, "spent": 0.0, "saved": 0.0, "counted": 0})
        cost = sum(map(spent, rows))
        m["baskets"] += 1
        m["spent"] += cost
        if rows[-1]["alone"] is not None and len(rows) >= rows[-1]["of"]:
            m["saved"] += rows[-1]["alone"] - cost
            m["counted"] += 1
            saved_all += rows[-1]["alone"] - cost
    shops: dict[str, dict] = {}
    for o in orders:
        if o["paid"] is not None:
            s = shops.setdefault(o["shop"], {"orders": 0, "planned": 0.0, "paid": 0.0, "items": 0.0})
            s["orders"] += 1
            for k in ("planned", "paid", "items"):
                s[k] += o[k]
    planned, paid = sum(s["planned"] for s in shops.values()), sum(s["paid"] for s in shops.values())
    return {"month": months.get(month), "months": months, "saved": saved_all, "shops": shops,
            "gap_pct": round(100 * (paid - planned) / planned, 1) if planned else None}


def questions(events: list[tuple[str, str, str, str]], since: str = "", until: str = "9") -> float | None:
    """How often a comparison asked "Which one do you mean?", on average. None before the first one."""
    n = [int(detail.split(":")[0]) for at, kind, _, detail in events if kind == "asked" and since <= at < until]
    return round(sum(n) / len(n), 1) if n else None


def measures(events: list[tuple[str, str, str, str]], days: int = 30) -> dict:
    since = (now_utc() - timedelta(days=days)).isoformat()
    ev = [(datetime.fromisoformat(at), kind, rid, detail) for at, kind, rid, detail in events if at >= since]
    compares = [(at, rid, detail) for at, kind, rid, detail in ev if kind == "compare"]
    review_secs = []
    for at, kind, _, _ in ev:
        if kind == "review":
            nxt = next((c for c, _, _ in compares if c >= at), None)
            if nxt and (nxt - at).total_seconds() < 3600:
                review_secs.append((nxt - at).total_seconds())
    qty = sum(1 for _, kind, _, _ in ev if kind == "qty")
    asked, asked_before = questions(events, since), questions(events, "", since)
    took = [[int(x) for x in detail.split(":")] for _, kind, _, detail in ev if kind == "took"]  # seconds, left out, slow shops, lines
    done: dict[str, set[str]] = {}
    for _, kind, rid, shop in ev:
        if kind == "order_done":
            done.setdefault(rid, set()).add(shop)
        elif kind == "order_undone":
            done.setdefault(rid, set()).discard(shop)
    orders: dict[str, int] = {}  # each comparison's latest plan size: compare first, then any re-plan
    for _, kind, rid, detail in ev:
        if kind == "compare" and ":" in detail:
            orders[rid] = int(detail.split(":")[1] or 0)
        elif kind == "plan" and detail.isdigit():
            orders[rid] = int(detail)
    split = [(rid, n) for rid, n in orders.items() if n > 1]
    complete = sum(1 for rid, n in split if len(done.get(rid, ())) >= n)
    return {"days": days, "comparisons": len(compares),
            "review_to_compare_s": round(median(review_secs)) if review_secs else None,
            "qty_changes": qty, "qty_changes_per_comparison": round(qty / len(compares), 1) if compares else None,
            "search_s": round(median(t[0] for t in took)) if took else None, "slow_left_out": sum(t[1] for t in took),
            "slow_shops": sum(t[2] for t in took), "questions_per_comparison": asked, "questions_per_comparison_before": asked_before,
            "split_plans": len(split), "split_plans_all_done": complete,
            "all_done_pct": round(100 * complete / len(split)) if split else None}
