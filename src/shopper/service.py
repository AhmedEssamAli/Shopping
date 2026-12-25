"""Search every enabled platform for every item, match, and optimise the basket."""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime

from .adapters import Adapter, NotCalibrated
from .config import Settings
from .matching import ValueTip, best_match, value_tip
from .memory import SHOWN, Memory, ProductCard, Recall, brand_of, differences, offer_id, product_cards, second_cards
from .models import ItemRequest, Match, Offer, PlatformFees, Proposal, now_utc
from .optimizer import best_single, optimise
from .rules import SECOND, keep_nearest, line_brand, prefer_second, replacement, same_brand, second_choice, wider_phrase
from .shelf import Memo, Shelf, could_win, memo
from .units import strip_sizes

log = logging.getLogger(__name__)


@dataclass
class ItemResult:
    request: ItemRequest
    matches: dict[str, Match | None] = field(default_factory=dict)  # platform -> best match
    candidates: dict[str, list[Offer]] = field(default_factory=dict)  # raw offers, for the table
    tip: ValueTip | None = None  # a cheaper-per-unit pack of the item chosen in the best plan
    cards: list[ProductCard] = field(default_factory=list)  # distinct products found, for you to pick
    recall: Recall | None = None  # what was remembered for this line
    confidence: float | None = None  # the learner's probability that the plan's offer is the right product

    @property
    def pinned(self) -> bool:
        return bool(self.recall and self.recall.pins)

    @property
    def rule(self) -> str:
        return self.recall.rule if self.recall else "ask"

    @property
    def settled(self) -> bool:
        """The item's rule already answers "which one do you mean?": any brand or pack that fits is fine."""
        return self.rule == "any" or (self.rule == "brand" and bool(line_brand(self.request)))

    @property
    def needs_pick(self) -> bool:
        """More than one distinct product fits the line and you have not chosen yet."""
        # Brands alone do not ask: an empty brand field means any brand, cheapest wins.
        return not self.pinned and not self.settled and bool(self.differ)

    @property
    def shown(self) -> list[ProductCard]:
        """The first cards: they decide whether to ask, and passing them over is an answer."""
        return self.cards[:SHOWN]

    @property
    def differ(self) -> dict[str, list[str]]:
        """Why shopper asks: size, pack type or type, with the values to choose from."""
        return differences([c for c in self.shown if c.exact])

    def others(self, excluded: set[str] = frozenset()) -> list[ProductCard]:
        """What could be your second choice, from the offers already found."""
        if not self.pinned:
            return []
        return second_cards(self.request, self.recall, [o for p, offers in self.candidates.items() if p not in excluded for o in offers])


@dataclass
class CompareResult:
    items: list[ItemResult]
    platforms: list[str]  # the shops that were searched
    proposals: list[Proposal]
    errors: dict[str, str]
    unverified_fees: list[str]
    created_at: datetime = field(default_factory=now_utc)
    max_orders: int | None = None
    exact_only: bool = False
    excluded: set[str] = field(default_factory=set)  # shops you filtered out on the page
    brands: set[str] = field(default_factory=set)  # only these brands, when set (folded names)
    live_fees: dict[str, PlatformFees] = field(default_factory=dict)  # fees the shops gave, kept for later re-plans
    skipped: list[str] = field(default_factory=list)  # slow shops left out: they could not win

    @property
    def shops(self) -> list[str]:
        """The shops the plan may use: searched and not filtered out."""
        return [p for p in self.platforms if p not in self.excluded]

    @property
    def best(self) -> Proposal | None:
        return self.proposals[0] if self.proposals else None

    @property
    def single(self) -> Proposal | None:
        return best_single(self.proposals)


def search_phrase(request: ItemRequest, recall: Recall | None = None) -> str:
    """Catalogue search works better without size tokens; matching still checks the size.
    Once you picked a product, its pack words go into the search too ("... pouch")."""
    text = recall.canonical if recall and recall.canonical else request.query
    return strip_sizes(text) or text


def match_on(request: ItemRequest, platform: str, offers: list[Offer], recall: Recall | None, learner=None) -> Match | None:
    """Best offer on one platform, using what you chose and rejected before, and (once
    trained) dropping offers the learner rates as the wrong product."""
    keep = learner.keep(request, offers, recall.avoid if recall else frozenset()) if learner else None
    if not recall:
        return best_match(request, offers, keep=keep)
    offers = [o for o in offers if (o.platform, offer_id(o)) not in recall.rejected]
    pin = recall.pins.get(platform)
    hit = next((o for o in offers if pin and offer_id(o) == pin and o.in_stock), None)
    if hit:
        return Match(request, hit, 100.0, True, pinned=True)
    target = ItemRequest(recall.canonical, request.qty) if recall.canonical else request
    if recall.rule != "ask" and recall.pins and recall.brand:  # with a rule, "your product" includes its brand, also one shopper does not know
        mine = [o for o in offers if same_brand(brand_of(o.name), recall.brand)]
    else:
        mine = offers
    m = best_match(target, mine, recall.avoid, keep)
    second = second_choice(request, offers, recall) if not (m and m.exact) else None
    if second:
        return second
    if recall.rule != "ask" and not (m and m.exact):
        return replacement(request, offers, recall)
    return Match(request, m.offer, m.score, m.exact) if m else None


async def search_shop(a: Adapter, request: ItemRequest, recall: Recall | None) -> list[Offer]:
    """One shop's offers for a line. When it has nothing the line's rule allows, a second search leaves out what the
    rule leaves open: "any brand" of a shop that does not sell Juhayna needs a search without "Juhayna"."""
    first = search_phrase(request, recall)
    offers = await a.search(first)
    second = strip_sizes(recall.second_line) if recall and recall.second else None
    for more, enough in ((second, lambda m: m and (m.exact or m.replaced == SECOND)), (wider_phrase(request, recall), lambda m: m)):
        if not more or more.lower() == first.lower() or enough(match_on(request, a.name, offers, recall)):
            continue
        have = {offer_id(o) for o in offers}
        try:
            offers = offers + [o for o in await a.search(more) if offer_id(o) not in have]
        except Exception:  # the first search worked, so its prices still count
            log.warning("%s: the wider search failed", a.name, exc_info=True)
    return offers


async def compare(
    requests: list[ItemRequest],
    settings: Settings,
    adapters: dict[str, Adapter],
    max_orders: int | None = None,
    exact_only: bool = False,
    memory: Memory | None = None,
    learner=None,
    progress=None,
    shelf: Shelf | None = None,
    everything: bool = False,
) -> CompareResult:
    """``progress(shop, line, offers found or None)`` is called each time a shop answers for a line. With a ``shelf``, slow
    shops are searched only while they can still win; ``everything``: search them all."""
    active = [adapters[p.name] for p in settings.enabled() if p.name in adapters]
    errors: dict[str, str] = {}
    limits = {a.name: asyncio.Semaphore(1 if a.needs_browser else 3) for a in active}
    results = [ItemResult(r, recall=memory.recall(r) if memory else None) for r in requests]

    phrases = [shelf_phrases(r) for r in results]

    async def run(i: int, a: Adapter) -> None:
        async with limits[a.name]:
            try:
                offers = await search_shop(a, requests[i], results[i].recall)
                if shelf:
                    shelf.save(a.name, phrases[i][0], offers)
            except NotCalibrated as e:
                errors[a.name] = str(e)
                offers = None
            except Exception as e:
                log.exception("%s search failed", a.name)
                errors[a.name] = f"{type(e).__name__}: {e}"
                offers = None
        if offers is not None:
            results[i].candidates[a.name] = offers
        if progress:
            progress(a.name, i, None if offers is None else len(offers))

    result = CompareResult(results, [a.name for a in active], [], errors, [], max_orders=max_orders, exact_only=exact_only)
    slow = [a for a in active if a.slow] if shelf and not everything else []
    fast = asyncio.gather(*(run(i, a) for i in range(len(requests)) for a in active if a not in slow))
    try:
        if slow:
            result.skipped = await _slow_shops(result, settings, active, slow, fast, run, shelf, learner)
            result.platforms = [p for p in result.platforms if p not in result.skipped]
        await fast
    finally:
        fast.cancel()  # does nothing once they have all answered
    for a in active:
        if a.name in result.platforms and a.warning():
            errors.setdefault(a.name, a.warning())
    if shelf:
        shelf.commit()
    return assemble(result, settings, adapters, learner=learner)


def shelf_phrases(r: ItemResult) -> list[str]:
    """What a search for this line is kept under: with the product you chose, and the plain line."""
    return [search_phrase(r.request, r.recall).lower(), search_phrase(r.request).lower()]


def _memos(result: CompareResult, shops: list[str], shelf: Shelf, learner) -> dict[str, Memo]:
    phrases = [shelf_phrases(r) for r in result.items]
    known = shelf.load({p for line in phrases for p in line})
    return {s: memo(s, phrases, known, lambda i, offers, s=s: match_on(result.items[i].request, s, offers, result.items[i].recall, learner),
                    result.created_at) for s in shops}


def _most_orders(result: CompareResult, settings: Settings) -> int:
    return max(3, result.max_orders or settings.max_orders)  # the page offers plans for one, two and three orders


async def _slow_shops(result: CompareResult, settings: Settings, active: list[Adapter], slow: list[Adapter], fast: asyncio.Future,
                      run, shelf: Shelf, learner) -> list[str]:
    """Search the slow shops that can still win: one line at a time, the line that can decide it first, and look again after
    each answer. A shop stops as soon as it cannot win any more; one that stays in the running is searched to the end.
    While the fast shops are still answering, their last prices stand in for them, so a likely winner does not wait.
    Returns the shops left out."""
    requests = [r.request for r in result.items]
    memos = _memos(result, [a.name for a in active], shelf, learner)
    todo = {a.name: set(range(len(requests))) - set(memos[a.name].absent) for a in slow}
    adapters, busy = {a.name: a for a in slow}, {}

    def found(shop: str) -> dict[int, Match]:
        hits = {i: match_on(r.request, shop, r.candidates[shop], r.recall, learner) for i, r in enumerate(result.items) if shop in r.candidates}
        return {i: m for i, m in hits.items() if m}

    try:
        while True:
            all_in = fast.done()  # read once: they may finish while the plans are compared
            waiting = {s: memos[s].copy() for s, lines in todo.items() if lines or s in busy.values()}
            ranked = []
            if len(waiting) > len(busy) and len(busy) < settings.browser_tabs:
                real = {a.name: found(a.name) if a.name in todo or all_in else memos[a.name].matches for a in active if a.name not in waiting}
                ranked, best = await asyncio.to_thread(could_win, real, waiting, requests, _fees(result, settings, active),
                                                       _most_orders(result, settings), result.exact_only)
            for s in [s for s in ranked if s not in busy.values()][:settings.browser_tabs - len(busy)]:
                i = memos[s].next_line(todo[s], best, requests)
                todo[s].discard(i)
                busy[asyncio.ensure_future(run(i, adapters[s]))] = s
            if all_in and not busy:
                left = [s for s, lines in todo.items() if lines]
                for r in result.items:
                    for s in left:  # some lines are known now, but half a shop on the page would look like missing items
                        r.candidates.pop(s, None)
                return left
            done, _ = await asyncio.wait({*busy} | (set() if all_in else {fast}), return_when=asyncio.FIRST_COMPLETED)
            for task in done - {fast}:
                shop = busy.pop(task)
                task.result()
                memos[shop].learn(found(shop), {i for i, r in enumerate(result.items) if shop in r.candidates})
    finally:
        for task in busy:
            task.cancel()


def chance(result: CompareResult, settings: Settings, adapters: dict[str, Adapter], shelf: Shelf, learner=None) -> list[str]:
    """The shops left out of an open comparison that could win now: a quantity, a product or a fee changed since."""
    left = [p for p in result.skipped if p in adapters]
    if not left:
        return []
    active = [adapters[p] for p in result.platforms if p in adapters]
    real = {p: {i: r.matches[p] for i, r in enumerate(result.items) if r.matches.get(p)} for p in result.shops}
    fees = _fees(result, settings, active)
    return could_win(real, _memos(result, left, shelf, learner), [r.request for r in result.items], fees, _most_orders(result, settings), result.exact_only)[0]


async def search_rest(result: CompareResult, adapters: dict[str, Adapter], shelf: Shelf, progress=None) -> list[Offer]:
    """Search what a comparison left out: the skipped shops, and the lines a slow shop did not have before."""
    shops = [adapters[p] for p in [*result.platforms, *result.skipped] if p in adapters and adapters[p].slow]
    lines, new = list(result.items), []

    async def search(a: Adapter) -> None:
        for i, r in enumerate(lines):
            offers = None
            if a.name not in r.candidates:
                try:
                    offers = r.candidates[a.name] = await search_shop(a, r.request, r.recall)
                    shelf.save(a.name, shelf_phrases(r)[0], offers)
                    new.extend(offers)
                except Exception as e:
                    log.exception("%s search failed", a.name)
                    result.errors[a.name] = f"{type(e).__name__}: {e}"
            if progress:
                progress(a.name, i, len(offers or []))

    await asyncio.gather(*(search(a) for a in shops))
    shelf.commit()
    result.platforms += [p for p in result.skipped if p in adapters]
    result.skipped = []
    return new


async def search_line(request: ItemRequest, settings: Settings, adapters: dict[str, Adapter], platforms: list[str],
                      memory: Memory | None = None) -> tuple[ItemResult, dict[str, str]]:
    """Search every given shop for one line (the "Search again" of a line). Returns the line and errors."""
    r = ItemResult(request, recall=memory.recall(request) if memory else None)
    errors: dict[str, str] = {}
    active = [adapters[p] for p in platforms if p in adapters]
    limits = {a.name: asyncio.Semaphore(1) for a in active}

    async def run(a: Adapter) -> None:
        async with limits[a.name]:
            try:
                r.candidates[a.name] = await search_shop(a, request, r.recall)
            except NotCalibrated as e:
                errors[a.name] = str(e)
            except Exception as e:
                log.exception("%s search failed", a.name)
                errors[a.name] = f"{type(e).__name__}: {e}"

    await asyncio.gather(*(run(a) for a in active))
    return r, errors


def assemble(result: CompareResult, settings: Settings, adapters: dict[str, Adapter],
             memory: Memory | None = None, learner=None) -> CompareResult:
    """Match, group and optimise the offers already fetched. Runs again, without searching,
    after you pick or reject a product (pass ``memory`` to re-read what you chose)."""
    active = [adapters[p] for p in result.shops if p in adapters]
    for r in result.items:
        if memory:
            r.recall = memory.recall(r.request)
        wanted = line_brands(r, result.brands)
        r.matches = {p: match_on(r.request, p, brand_filter(offers, wanted), r.recall, learner)
                     for p, offers in r.candidates.items() if p not in result.excluded}
        if r.rule == "size":
            want = ItemRequest(r.recall.canonical or r.request.query).size
            if want:
                keep_nearest(r.matches, want)
        prefer_second(r.matches)
        rejected = r.recall.rejected if r.recall else set()
        r.cards = product_cards(r.request, [o for p, offers in r.candidates.items() if p not in result.excluded
                                            for o in brand_filter(offers, wanted)],
                                r.recall.avoid if r.recall else frozenset(), rejected)
    matches, fees = _matches(result, active), _fees(result, settings, active)
    result.proposals = optimise(matches, len(result.items), fees, result.max_orders or settings.max_orders,
                                result.exact_only)
    result.unverified_fees = [a.name for a in active if not (a.name in fees and fees[a.name].verified)]
    for i, r in enumerate(result.items):
        rejected = r.recall.rejected if r.recall else set()
        pool = [o for p, offers in r.candidates.items() if p not in result.excluded
                for o in brand_filter(offers, line_brands(r, result.brands)) if (o.platform, offer_id(o)) not in rejected]
        r.tip = value_tip(r.request, result.proposals[0].assignments.get(i), pool) if result.proposals else None
        chosen = result.proposals[0].assignments.get(i) if result.proposals else None
        r.confidence = (1.0 if chosen.pinned else learner.confidence(r.request, chosen.offer, pool)) if (chosen and learner) else None
    return result


def brand_filter(offers: list[Offer], brands: set[str]) -> list[Offer]:
    if not brands:
        return offers
    return [o for o in offers if brand_of(o.name) in brands]


def line_brands(r: "ItemResult", brands: set[str]) -> set[str]:
    """The brand filter applies to a line only if that line has a listing of a ticked brand:
    ticking Juhayna for the milk must not empty the rice."""
    if not brands:
        return brands
    return brands if any(brand_of(o.name) in brands for offers in r.candidates.values() for o in offers) else set()


def _matches(result: CompareResult, active: list[Adapter]) -> dict[str, dict[int, Match]]:
    return {a.name: {i: r.matches[a.name] for i, r in enumerate(result.items) if r.matches.get(a.name)} for a in active}


def _fees(result: CompareResult, settings: Settings, active: list[Adapter]) -> dict:
    fees = settings.fees()
    for a in active:  # a platform's own numbers beat what is typed in platforms.toml
        live = a.live_fees() or result.live_fees.get(a.name)
        if live:
            fees[a.name] = result.live_fees[a.name] = live
    return fees


def plan_options(result: CompareResult, settings: Settings, adapters: dict[str, Adapter],
                 limits: tuple[int, ...] = (1, 2, 3)) -> dict[int, Proposal | None]:
    """Best total for each order limit ("1 shop", "up to 2", "up to 3"), from the matches already made."""
    active = [adapters[p] for p in result.shops if p in adapters]
    matches, fees = _matches(result, active), _fees(result, settings, active)
    out = {}
    for k in limits:
        best = optimise(matches, len(result.items), fees, k, result.exact_only)
        out[k] = best[0] if best else None
    return out


def all_offers(result: CompareResult) -> list[Offer]:
    return [o for r in result.items for offers in r.candidates.values() for o in offers]
