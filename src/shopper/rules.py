"""Replacement rules: what shopper may take when a shop does not have your product.

One rule per item, kept with the product you chose for it (``memory.Memory``). An item without its own rule
follows the rule for every item, which is "ask" until you change it.

A replacement never counts as an exact match, so the plan uses it only where your own product is missing: the
optimiser ranks plans by missing items, then by replacements, then by price. Under any rule except "ask", a
product that does not fit the rule stays out of the plan. Nothing is guessed.
"""
from __future__ import annotations

import math

from .entry import read_entry
from .matching import VARIANT_WORDS, score, tokens
from .models import ItemRequest, Match, Offer

RULES = {  # key: (name, what it does)
    "ask": ("Ask me", "Shows the closest product, and you decide"),
    "skip": ("My product only", "Leaves the item out when no shop has it"),
    "brand": ("Same brand", "Another type or pack, same size"),
    "any": ("Any brand", "The cheapest one of the same type and size"),
    "size": ("Nearest size", "The same product in the size closest to yours"),
}
SECOND = "your second choice"  # Match.replaced for the product you named to stand in for yours
REPLACED = {"brand": "another type or pack", "any": "another brand", "size": "another size"}
# Grades of one product, which "same brand" may swap. A flavour is not one: chocolate milk never replaces milk.
GRADES = frozenset({"lactose", "free", "light", "zero", "diet", "organic", "low", "cream", "skimmed", "semi", "half", "full",
                    "fat", "0", "salted", "unsalted", "sugar", "unsweetened"})
LINE_NAMES = {"classic", "gold", "original", "light", "zero", "diet", "decaf"}  # "classic" alone names no product
SIZE_SPAN = 2.0  # the nearest size is at most twice, and at least half, the size you asked for


def same_brand(a: str, b: str) -> bool:
    """"doha" and "al doha" are one brand."""
    x, y = set(tokens(a)), set(tokens(b))
    return bool(x and y) and (x <= y or y <= x)


def line_brand(request: ItemRequest, recall=None) -> str:
    """The brand this item is about: the one in the line, or the one of the product you chose."""
    from .memory import known_brand
    return known_brand(request.query) or (recall.brand if recall else "")


def _size(request: ItemRequest, recall) -> str:
    size = request.size or (ItemRequest(recall.canonical).size if recall and recall.canonical else None)
    return size.label() if size else ""


def looser(request: ItemRequest, recall) -> ItemRequest | None:
    """The request with the part taken out that the rule leaves open; None when nothing can be left open."""
    e, brand = read_entry(request.query), line_brand(request, recall)
    names = set(tokens(brand))
    item = [w for w in tokens(e.item) if w not in names]
    if recall.rule == "brand" and brand:
        flavour = [w for w in tokens(e.type) if w in VARIANT_WORDS - GRADES]
        words = [brand, *flavour, *item]
    elif recall.rule == "any" and set(item) - LINE_NAMES:
        from .memory import KIND_WORDS
        kept = [w for w in tokens(recall.canonical or "") if w in VARIANT_WORDS | KIND_WORDS]  # the kind you chose
        words = [*tokens(e.type), *item, *kept]
    else:
        return None
    return ItemRequest(" ".join([*dict.fromkeys(words), _size(request, recall)]).strip(), request.qty)


def wider_phrase(request: ItemRequest, recall) -> str | None:
    """What to search for when a shop does not have your product and the rule allows another one."""
    from .units import strip_sizes
    loose = looser(request, recall) if recall and recall.rule in ("brand", "any") else None
    return (strip_sizes(loose.query) or None) if loose else None


def replacement(request: ItemRequest, offers: list[Offer], recall) -> Match | None:
    """The best product on one shop that the item's rule allows instead of yours."""
    from .memory import brand_of
    offers = [o for o in offers if o.in_stock]
    target = ItemRequest(recall.canonical or request.query, request.qty)
    brand = line_brand(request, recall)
    if recall.rule == "size":
        want, plain = target.size, ItemRequest(_no_size(target.query), request.qty)
        near = [(abs(math.log(o.size.total / want.total)), o) for o in offers
                if want and o.size and o.size.total and o.size.unit == want.unit and score(plain, o, recall.avoid).exact
                and (not recall.brand or same_brand(brand_of(o.name), recall.brand))]
        near = [(d, o) for d, o in near if d <= math.log(SIZE_SPAN) + 1e-9]
        best = min(near, key=lambda x: (round(x[0], 2), x[1].price))[1] if near else None
    else:
        loose = looser(request, recall)
        if loose is None:
            return None
        allow = GRADES if recall.rule == "brand" else frozenset()
        fit = [o for o in offers if score(loose, o, recall.avoid, allow).exact
               and (recall.rule != "brand" or same_brand(brand_of(o.name), brand))]
        closest = (lambda o: -round(score(target, o, recall.avoid).score, -1)) if recall.rule == "brand" else (lambda o: 0)
        best = min(fit, key=lambda o: (closest(o), o.price), default=None)
    return Match(request, best, 0.0, False, replaced=REPLACED[recall.rule]) if best else None


def second_choice(request: ItemRequest, offers: list[Offer], recall) -> Match | None:
    """The product you named for when yours is missing, on one shop: that listing, or the same product by name."""
    if not recall.second:
        return None
    offers = [o for o in offers if o.in_stock]
    from .memory import offer_id
    line = ItemRequest(recall.second_line, request.qty)
    fit = [o for o in offers if recall.second.get(o.platform) == offer_id(o)] or [o for o in offers if score(line, o, recall.avoid).exact]
    best = min(fit, key=lambda o: o.price, default=None)
    return Match(request, best, 0.0, False, replaced=SECOND) if best else None


def prefer_second(matches: dict[str, Match | None]) -> None:
    """Where a shop has your second choice, a close match at another shop must not win because it is cheaper."""
    if any(m and m.replaced == SECOND for m in matches.values()):
        for p, m in matches.items():
            if m and not m.exact and m.replaced != SECOND:
                matches[p] = None


def _no_size(text: str) -> str:
    from .units import strip_sizes
    return strip_sizes(text) or text


def keep_nearest(matches: dict[str, Match | None], want) -> None:
    """No shop has your size: keep only the size closest to it, or the plan would take the smallest because it is
    the cheapest."""
    near = {p: abs(math.log(m.offer.size.total / want.total)) for p, m in matches.items() if m and m.replaced}
    if near and not any(m and m.exact for m in matches.values()):
        best = min(near.values())
        for p, d in near.items():
            if d > best + 0.02:
                matches[p] = None
