"""Wires settings, store, browser profile and adapters together for the CLI, bot and web."""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
import time
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from urllib.parse import quote

from .adapters import build_adapters
from .adapters.appshop import PriceBook
from .browser import BrowserSession
from .learner import Learner
from . import notify, saved
from .memory import Memory, fits, offer_id, offer_key
from .config import Settings, load_settings
from .models import ItemRequest, PlatformFees
from .parsing import parse_list
from .report import label, to_chat, to_html, to_text
from .service import CompareResult, all_offers, assemble, chance, compare, plan_options, search_line, search_rest
from .restock import Restock, item_key
from .shelf import Shelf
from .store import Store


log = logging.getLogger(__name__)
HOUSEHOLD = 0  # one shared list for every allowed Telegram chat and the web page


def _lines_key(lines) -> tuple:
    return tuple(sorted((o.platform, o.url, o.name, qty) for o, qty in lines))


def _plan_key(result) -> dict[str, tuple]:
    """Each shop's lines in the best plan, to see what a re-plan changed."""
    best = result.best
    if not best:
        return {}
    return {p: _lines_key([(m.offer, m.request.qty) for m in best.assignments.values() if m.offer.platform == p])
            for p in best.platforms}


def _tuples(x):
    """JSON gives lists back; the plan and cart fingerprints are tuples."""
    return tuple(_tuples(i) for i in x) if isinstance(x, list) else x


ADDING = ("Adding to your carts now…", "Adding to your cart now…")  # a push that is still running
STOPPED = "shopper stopped while it was adding. Check this cart yourself before you order."


class Results(dict):
    """Open comparisons by id. One that is not in memory (after a restart) is loaded from SQLite."""

    def __init__(self, exists, load):
        super().__init__()
        self._exists, self._load = exists, load

    def __contains__(self, rid) -> bool:
        return super().__contains__(rid) or self._exists(rid)

    def __missing__(self, rid):
        result = self._load(rid)
        if result is None:
            raise KeyError(rid)
        return result

    def get(self, rid, default=None):
        try:
            return self[rid]
        except KeyError:
            return default


@dataclass
class Job:
    """One comparison that searches in the background, so the page can close and the phone can lock."""
    id: str
    lines: list[str]
    shops: dict[str, int]  # shop -> lines it has answered so far
    started: float = field(default_factory=time.monotonic)
    found: list[int] = field(default_factory=list)  # prices found so far, per line
    watched: float = 0.0  # when a page last asked how far it is
    rid: str | None = None  # the finished comparison
    error: str | None = None
    of: str | None = None  # an open comparison that this search completes
    task: asyncio.Task | None = None

    @property
    def running(self) -> bool:
        return self.rid is None and self.error is None

    @property
    def answered(self) -> int:
        return sum(n >= len(self.lines) for n in self.shops.values())


class App:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or load_settings()
        self.store = Store(self.settings.db_path)
        self.memory = Memory(self.store.db)
        self.shelf = Shelf(self.store.db)  # what each shop had the last time, to leave out slow shops that cannot win
        self.restock = Restock(self.store.db)  # what you bought and how long it lasts
        self.restock.learn_past()
        self.store.merge_lists_into(HOUSEHOLD)
        needs_browser = any(p.status == "browser" for p in self.settings.enabled())
        self.browser = BrowserSession(self.settings) if needs_browser else None
        self.learner = Learner(self.store.db)  # learns from your answers which matches are right
        self.prices = PriceBook(self.store.db)  # prices typed in from app-only shops
        self.adapters = build_adapters(self.settings, self.browser, self.prices)
        self.store.prune_snapshots(saved.SNAPSHOT_DAYS)
        self.results: dict[str, CompareResult] = Results(self.store.has_snapshot, self._load)
        self.push_log: dict[str, list[str]] = {}  # result id -> what its cart push reported, from bot or web
        self.push_said: dict[str, list[str]] = {}  # the last whole-plan report, also when a shop failed
        self.removed: dict[str, tuple[int, object]] = {}  # result id -> last line removed there, for Undo
        self.shop_pushes: dict[tuple[str, str], list[str]] = {}  # (result id, shop) -> what one order card's push did
        self.done: dict[str, set[str]] = {}  # result id -> shops whose order you ticked as placed
        self.pushed_lines: dict[tuple[str, str], tuple] = {}  # what each card push put in the cart
        self.in_cart: dict[tuple[str, str], tuple] = {}  # lines an earlier push left in the cart before a re-plan
        self.jobs: dict[str, Job] = {}
        self.tasks: set[asyncio.Task] = set()  # keeps background work alive until it ends
        self.exit_codes: list[int] = []
        self.boot = secrets.token_hex(4)  # a new one per start, so a page can see that a restart is over
        self.stop = None  # set by `shopper serve`: ends the server with an exit code
        for name, text in self.store.prefs("fees:").items():  # fees you typed in the app beat platforms.toml
            if name in self.settings.platforms:
                self.settings.platforms[name].fees = PlatformFees(**json.loads(text))
        for name, a in self.adapters.items():  # the delivery area you chose on the home page
            area = self.store.pref(f"area:{name}")
            if area and hasattr(a, "use_area"):
                a.use_area(json.loads(area))

    # Per Telegram chat: the comparison that /push means.
    def set_last(self, chat_id: int, rid: str) -> None:
        self.store.set_pref(f"last:{chat_id}", rid)

    def last(self, chat_id: int) -> str | None:
        return self.store.pref(f"last:{chat_id}")

    def _save(self, rid: str) -> None:
        """Keep this comparison and its order state, so a restart does not close it."""
        mine = lambda d: [[shop, v] for (r, shop), v in d.items() if r == rid]  # noqa: E731
        self.store.save_snapshot(rid, saved.dump(self.results[rid], {
            "done": sorted(self.done.get(rid, ())), "push_log": self.push_log.get(rid),
            "shop_pushes": mine(self.shop_pushes), "pushed_lines": mine(self.pushed_lines),
            "in_cart": mine(self.in_cart), "removed": self.removed.get(rid), "plan": _plan_key(self.results[rid])}))

    def _load(self, rid: str) -> CompareResult | None:
        """Open a saved comparison again: plan it from its saved offers and put back its order state."""
        text = self.store.get_snapshot(rid)
        try:
            found = saved.load(text) if text else None
        except (KeyError, TypeError, ValueError):  # from a version this code cannot read: it stays as history
            log.warning("Could not open the saved comparison %s", rid, exc_info=True)
            found = None
        if not found:
            return None
        result, state = found
        assemble(result, self.settings, self.adapters, learner=self.learner)
        self.results[rid] = result
        # A push that was running when shopper stopped may have added some items. Never repeat it.
        ended = lambda lines: [STOPPED] if lines and lines[0] in ADDING else lines  # noqa: E731
        self.done[rid] = set(state["done"])
        if state["push_log"]:
            self.push_log[rid] = ended(state["push_log"])
        self.shop_pushes.update({(rid, s): ended(v) for s, v in state["shop_pushes"]})
        self.pushed_lines.update({(rid, s): _tuples(v) for s, v in state["pushed_lines"]})
        self.in_cart.update({(rid, s): _tuples(v) for s, v in state["in_cart"]})
        if state["removed"]:
            self.removed[rid] = state["removed"]
        self._settle(rid, {s: _tuples(v) for s, v in state["plan"].items()})
        self._render(rid)  # the saved page may show a push as still running, or a plan that changed
        return result

    async def set_area(self, shop: str, district_id: str) -> dict | None:
        """Choose the shop's delivery district (Seoudi). Returns the area, or None if unknown."""
        a = self.adapters.get(shop)
        if not a or not hasattr(a, "areas"):
            return None
        area = next((x for x in await a.areas() if x["id"] == district_id), None)
        if area:
            a.use_area(area)
            self.store.set_pref(f"area:{shop}", json.dumps(area))
        return area

    def result_url(self, rid: str) -> str:
        token = f"?t={quote(self.settings.web_token)}" if self.settings.web_token else ""
        return f"{self.settings.web_base_url}/r/{rid}{token}"

    def parse(self, text: str) -> list[ItemRequest]:
        return parse_list(text, self.settings.anthropic_key)

    async def parse_async(self, text: str) -> list[ItemRequest]:
        """The Claude call blocks; run it off the event loop so the bot and the page stay responsive."""
        return await asyncio.to_thread(self.parse, text)

    def pushable(self, result: CompareResult) -> list[str]:
        """Shops in the best plan whose carts shopper can fill."""
        best = result.best
        return [p for p in (best.platforms if best else []) if p in self.adapters and self.adapters[p].supports_cart_push]

    # Fees: known when you typed a delivery fee (0 counts), or when the shop gives them itself.
    def set_fees(self, shop: str, fees: PlatformFees | None) -> bool:
        """Save a shop's fees; None forgets them. Comparisons use them from their next plan."""
        p = self.settings.platforms.get(shop)
        if p is None:
            return False
        p.fees = replace(fees, verified=True) if fees else PlatformFees()
        self.store.set_pref(f"fees:{shop}", json.dumps(asdict(p.fees)))
        return True

    def replan(self, rid: str) -> bool:
        if self.results.get(rid) is None:
            return False
        self._replan(rid)
        return True

    # Work that goes on after the page is closed
    def background(self, work) -> asyncio.Task:
        task = asyncio.create_task(work)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return task

    async def notify(self, title: str, body: str, path: str, keep: bool = True) -> None:
        """Tell the household: in the app, and on every device with notifications on. ``path``: a page of the app, or a
        product address."""
        if keep:
            self.store.add_notice(title, body, path)
        if path.startswith("/"):
            path += f"?t={quote(self.settings.web_token)}" if self.settings.web_token else ""
        try:
            await notify.send(self.store, title, body, path)
        except Exception:
            log.exception("notification failed")

    def start(self, requests: list[ItemRequest], then=None, **kw) -> Job:
        """Compare in the background. ``then(rid)`` runs when it is done. The same list twice is one search."""
        lines = [f"{r.qty} × {r.query}" for r in requests]
        for job in self.jobs.values():
            if job.running and job.lines == lines and not job.of:
                return job
        shops = {p.name: 0 for p in self.settings.enabled() if p.name in self.adapters}

        async def search(progress) -> str:
            _, _, rid = await self.run(requests, progress=progress, **kw)
            return rid

        return self._launch(lines, shops, search, then)

    def start_rest(self, rid: str) -> Job | None:
        """Search the slow shops an open comparison left out, in the background. None when it is closed or complete."""
        result = self.results.get(rid)
        if result is None or not result.skipped:
            return None
        for job in self.jobs.values():
            if job.running and job.of == rid:
                return job
        shops = {p: 0 for p in [*result.platforms, *result.skipped] if p in self.adapters and self.adapters[p].slow}

        async def search(progress) -> str:
            new = await search_rest(result, self.adapters, self.shelf, progress)
            self.store.record_offers(new)
            self.store.log("rest", rid, str(len(shops)))
            self.results[rid] = result  # it may have left the memory during a long search
            self._replan(rid)
            return rid

        return self._launch([f"{r.request.qty} × {r.request.query}" for r in result.items], shops, search, of=rid)

    def _launch(self, lines: list[str], shops: dict[str, int], search, then=None, of: str | None = None) -> Job:
        job = Job(secrets.token_urlsafe(6), lines, shops, found=[0] * len(lines), of=of)
        self.jobs[job.id] = job
        for old in [j for j in self.jobs.values() if not j.running][:-20]:
            del self.jobs[old.id]

        def progress(shop: str, line: int, offers: int | None) -> None:
            job.shops[shop] = job.shops.get(shop, 0) + 1
            job.found[line] += offers or 0

        async def work() -> None:
            try:
                rid = await search(progress)
                if then:
                    then(rid)
                job.rid = rid
            except Exception as e:
                log.exception("compare failed")
                job.error = (f"The comparison failed ({type(e).__name__}: {e}). Try again; if it repeats, "
                             "check that Shopping Chrome is open.")
            took = time.monotonic() - job.started
            if took > 5 and time.monotonic() - job.watched > 4:  # nobody is looking at the page any more
                if job.rid:
                    best = self.results[job.rid].best
                    await self.notify("Your comparison is ready", f"Best plan: EGP {best.total:,.2f}" if best else
                                      "No plan yet. Open it to adjust the lines.", f"/r/{job.rid}", keep=False)
                else:
                    await self.notify("The comparison failed", job.error or "", "/", keep=False)

        job.task = self.background(work())
        return job

    async def _health(self, result: CompareResult) -> None:
        """Count comparisons in a row in which a shop failed; say so once, at the third."""
        health = json.loads(self.store.pref("health") or "{}")
        now = datetime.now().astimezone().isoformat()
        for shop in result.platforms:
            h = health.setdefault(shop, {"fails": 0, "ok": None, "error": ""})
            if shop in result.errors and not any(shop in r.candidates for r in result.items):
                h.update(fails=h["fails"] + 1, error=result.errors[shop][:200])
            else:
                h.update(fails=0, ok=now, error="")
        self.store.set_pref("health", json.dumps(health))
        broken = [label(self.settings, p) for p in result.platforms if health[p]["fails"] == 3]
        if broken:
            await self.notify(f"{', '.join(broken[:3])}{' and more' if len(broken) > 3 else ''} did not answer 3 times",
                              "The plan leaves out a shop that does not answer. Open Settings to see why.", "/")

    # Watches made in the app belong to the household, like the list.
    async def price_watch(self, watch_id: int, query: str) -> None:
        from .watcher import best_exact

        m = await best_exact(self, query)
        if m:
            self.store.update_watch(watch_id, m.offer.price, m.offer.platform, m.offer.url)

    async def run(self, requests: list[ItemRequest], max_orders: int | None = None, exact_only: bool = False,
                  progress=None, everything: bool = False) -> tuple[CompareResult, str, str]:
        """Returns (result, chat text, saved result id). ``everything``: also the slow shops that cannot win."""
        began = time.monotonic()
        result = await compare(requests, self.settings, self.adapters, max_orders, exact_only, self.memory, self.learner,
                               progress, self.shelf, everything)
        await self._health(result)
        self.store.record_offers(all_offers(result))
        rid = self.store.save_result("")
        self.store.log("compare", rid, f"{len(requests)}:{len(result.best.platforms) if result.best else 0}")
        self.store.log("asked", rid, f"{sum(r.needs_pick for r in result.items)}:{len(requests)}")
        slow = [p for p in result.platforms if p in self.adapters and self.adapters[p].slow]
        asked = sum(p in r.candidates for r in result.items for p in slow)
        self.store.log("took", rid, f"{time.monotonic() - began:.0f}:{len(result.skipped)}:{len(slow) + len(result.skipped)}:{asked}")
        self.results[rid] = result
        self._render(rid)
        self.store.prune_snapshots(saved.SNAPSHOT_DAYS)  # older pages stay as history, without buttons
        while len(self.results) > 50:  # frees memory; an evicted comparison loads again from SQLite
            self.results.pop(next(iter(self.results)))
        return result, self.text(rid), rid

    def text(self, rid: str) -> str:
        return to_text(self.results[rid], self.settings, self.adapters, self.result_url(rid))

    def chat_text(self, rid: str) -> str:
        """Telegram HTML. The table link only when it opens on a phone (https over Tailscale)."""
        url = self.result_url(rid)
        return to_chat(self.results[rid], self.settings, self.adapters, url if url.startswith("https://") else None)

    def _render(self, rid: str) -> None:
        result = self.results[rid]
        html = to_html(result, self.settings, self.adapters, base=f"/r/{rid}",
                       token=self.settings.web_token, learned={**self.memory.learned(), "answers": self.learner.answers},
                       options=plan_options(result, self.settings, self.adapters), undo=rid in self.removed,
                       orders={"done": self.done.get(rid, set()),
                               "pushed": {s: v for (r, s), v in self.shop_pushes.items() if r == rid},
                               "plan_pushed": self.push_log.get(rid),
                               "paid": {o["shop"]: o["paid"] for o in self.store.orders(rid)}},
                       usual=self.store.usual_price, default_rule=self.memory.default_rule(),
                       chance=chance(result, self.settings, self.adapters, self.shelf, self.learner))
        n = len(result.items)
        lines = ", ".join(r.request.query for r in result.items[:3]) + ("…" if n > 3 else "")
        total = f"EGP {result.best.total:,.2f}" if result.best else "no plan"
        self.store.update_result(rid, html, f"{n} item{'s' if n != 1 else ''}: {lines} — {total}",
                                 [r.request for r in result.items])
        self._save(rid)

    # Change a comparison in place: quantities, lines, order limit. Re-plans from the offers
    # already fetched, so it takes milliseconds and searches no shop.
    def edit_line(self, rid: str, item: int, expect: str | None, qty: int | None = None, remove: bool = False) -> str:
        """Set a line's quantity, or remove it. ``expect`` is the line's text, so a stale page
        cannot change another line. Returns "ok", "stale" or "gone"."""
        result = self.results.get(rid)
        if result is None:
            return "gone"
        if not 0 <= item < len(result.items) or (expect is not None and result.items[item].request.query != expect):
            return "stale"
        if remove or (qty is not None and qty < 1):
            if len(result.items) == 1:
                return "stale"  # a comparison keeps at least one line
            self.removed[rid] = (item, result.items.pop(item))
        elif qty is not None:
            r = result.items[item]
            r.request = ItemRequest(r.request.query, min(qty, 999))
            self.store.log("qty", rid, r.request.query)
        self._replan(rid)
        return "ok"

    async def research_line(self, rid: str, item: int, expect: str | None, request: ItemRequest) -> str:
        """Search all shops again for one line, with the fields you adjusted. Returns "ok", "stale" or "gone"."""
        result = self.results.get(rid)
        if result is None:
            return "gone"
        if not 0 <= item < len(result.items):
            return "stale"
        expect = expect if expect is not None else result.items[item].request.query
        if result.items[item].request.query != expect:
            return "stale"
        line, errors = await search_line(request, self.settings, self.adapters, result.platforms, self.memory)
        # Lines can be removed or changed while the shops are searched: check again.
        if not 0 <= item < len(result.items) or result.items[item].request.query != expect:
            return "stale"
        result.items[item] = line
        for p in line.candidates:  # a shop that answered now has no standing problem
            result.errors.pop(p, None)
        result.errors.update(errors)
        self.store.record_offers([o for offers in line.candidates.values() for o in offers])
        self.store.log("research", rid, request.query)
        self._replan(rid)
        return "ok"

    def undo_remove(self, rid: str) -> bool:
        result, last = self.results.get(rid), self.removed.pop(rid, None)
        if result is None or last is None:
            return False
        i, line = last
        result.items.insert(min(i, len(result.items)), line)
        self._replan(rid)
        return True

    def set_orders(self, rid: str, limit: int) -> bool:
        result = self.results.get(rid)
        if result is None or not 1 <= limit <= 4:
            return False
        result.max_orders = limit
        self._replan(rid)
        return True

    def set_filter(self, rid: str, keep: set[str] | None = None, brands: set[str] | None = None,
                   exact: bool | None = None) -> bool:
        """Filters on the result page: which shops the plan may use, which brands, exact matches only."""
        result = self.results.get(rid)
        if result is None:
            return False
        if keep is not None:
            result.excluded = set(result.platforms) - keep if keep else set()  # nothing ticked: all shops
        if brands is not None:
            result.brands = brands
        if exact is not None:
            result.exact_only = exact
        self.store.log("filter", rid, f"{len(result.excluded)} out, {len(result.brands)} brands, exact={result.exact_only}")
        self._replan(rid)
        return True

    def _replan(self, rid: str, memory: bool = False) -> None:
        """Plan again from the fetched offers."""
        result = self.results[rid]
        before = _plan_key(result)
        assemble(result, self.settings, self.adapters, self.memory if memory else None, learner=self.learner)
        self._settle(rid, before)
        self.store.log("plan", rid, str(len(result.best.platforms) if result.best else 0))
        self._render(rid)

    def _settle(self, rid: str, before: dict[str, tuple]) -> None:
        """After a re-plan: a shop's cart push and Done tick stay only while that shop's lines are
        unchanged; a whole-plan push stays only while the plan is unchanged."""
        after = _plan_key(self.results[rid])
        if after != before:
            self.push_log.pop(rid, None)
        for shop in list(self.done.get(rid, ())):
            if before.get(shop) != after.get(shop):
                self.done[rid].discard(shop)
        for key in [k for k in self.shop_pushes if k[0] == rid and k in self.pushed_lines]:  # not one still running
            if self.pushed_lines[key] != after.get(key[1]):
                self.in_cart[key] = self.pushed_lines.pop(key)  # still in the cart: a new push adds only the rest
                self.shop_pushes.pop(key, None)

    # The household list, shared by Telegram and the web page.
    def list_items(self) -> list[ItemRequest]:
        return self.store.get_list(HOUSEHOLD)

    def add_to_list(self, items: list[ItemRequest]) -> None:
        self.store.add_to_list(HOUSEHOLD, items)

    def restock_list(self, items: list[ItemRequest]) -> None:
        """Items from the restock list. One that is already on the household list stays one line, with the larger number."""
        have = self.list_items()
        at = {item_key(it.query): i for i, it in enumerate(have)}
        for it in items:
            i = at.get(item_key(it.query))
            if i is None:
                have.append(it)
            else:
                have[i] = ItemRequest(have[i].query, max(have[i].qty, it.qty))
        self.save_list(have)

    def save_list(self, items: list[ItemRequest]) -> None:
        self._keep_previous(items)
        self.store.replace_list(HOUSEHOLD, items)

    def _keep_previous(self, new: list[ItemRequest]) -> None:
        """Before lines go away: keep the list as it was, for one "bring back the previous list"."""
        now = self.list_items()
        if now and now != new:
            self.store.set_pref("list_before", json.dumps([[i.query, i.qty] for i in now], ensure_ascii=False))

    def previous_list(self) -> list[ItemRequest]:
        """The list before it was last cleared, replaced or lost a line; empty when there is nothing to undo."""
        items = [ItemRequest(q, n) for q, n in json.loads(self.store.pref("list_before") or "[]")]
        return items if items != self.list_items() else []

    def undo_list(self) -> bool:
        """Swap the list with the previous one, so pressing it twice changes nothing."""
        items = self.previous_list()
        if items:
            self.save_list(items)
        return bool(items)

    def remove_from_list(self, index: int, expect: str | None = None) -> bool:
        """``expect``: the line's text, so a stale button cannot remove a line someone else moved."""
        items = self.list_items()
        if expect is not None and not (0 <= index < len(items) and items[index].query == expect):
            return False
        if 0 <= index < len(items):
            self._keep_previous(items[:index] + items[index + 1:])
        return self.store.remove_from_list(HOUSEHOLD, index)

    def clear_list(self) -> None:
        self._keep_previous([])
        self.store.clear_list(HOUSEHOLD)

    def named_lists(self) -> list[tuple[str, int]]:
        return self.store.named_lists()

    def save_named(self, name: str, items: list[ItemRequest] | None = None) -> bool:
        """Keep a named copy ("Weekly") of these lines, or of the household list."""
        name = " ".join(name.split())[:40]
        items = self.list_items() if items is None else items
        if not name or not items:
            return False
        self.store.save_named(name, items)
        return True

    def named(self, name: str) -> list[ItemRequest]:
        return self.store.get_named(name)

    def use_named(self, name: str) -> bool:
        """Make a saved list the household list."""
        items = self.named(name)
        if items:
            self.save_list(items)
        return bool(items)

    def delete_named(self, name: str) -> None:
        self.store.delete_named(name)

    def set_list_qty(self, index: int, qty: int, expect: str | None = None) -> bool:
        """Change a list line's quantity; below 1 removes the line."""
        items = self.list_items()
        if not 0 <= index < len(items) or (expect is not None and items[index].query != expect):
            return False
        if qty < 1:
            return self.remove_from_list(index)
        items[index] = ItemRequest(items[index].query, min(qty, 999))
        self.store.replace_list(HOUSEHOLD, items)
        return True

    def feedback(self, rid: str, action: str, item: int, card: str | None = None, platform: str | None = None,
                 offer: str | None = None, line: str | None = None) -> str:
        """Apply a pick / second choice / reject / keep / forget, then re-match the offers already fetched (no new
        search) and re-render the page.

        Buttons name a card key or an offer key, never a position, so a double tap or a
        stale page cannot choose or reject a different product. Returns "ok", "stale"
        (nothing matched; nothing changed) or "gone" (the result is no longer in memory).
        """
        result = self.results.get(rid)
        if result is None:
            return "gone"
        if not 0 <= item < len(result.items) or (line is not None and result.items[item].request.query != line):
            return "stale"  # lines can be removed, so a position alone may now name another line
        r = result.items[item]
        m = r.matches.get(platform) if platform else None
        if action == "confirm" and m and not r.pinned and offer_key(m.offer) == offer:
            # "Right product? Yes": choose the card this offer belongs to, as if you had picked it.
            card = next((c.key for c in r.cards if any(offer_id(o) == offer_id(m.offer) for o in c.offers)), None)
            action = "pick"
        elif action == "deny":
            action = "reject"  # "Right product? No" is "not this"
        chosen = next((c for c in r.cards if c.key == card), None)
        pool = [o for offers in r.candidates.values() for o in offers]
        cheapest = min((o.price for o in pool), default=None)
        avoid = r.recall.avoid if r.recall else frozenset()
        if action == "pick" and chosen and not r.pinned:  # a second tap on "This one" is a no-op
            for o in chosen.per_platform().values():
                self.learner.learn(r.request, o, True, cheapest, avoid)
            for other in r.shown:  # exact products you passed over are examples of "not this one"
                if other is not chosen and other.exact:
                    self.learner.learn(r.request, other.cheapest(), False, cheapest, avoid)
            self.memory.pick(r.request, chosen, r.shown)
        elif action == "second" and r.pinned:
            chosen = next((c for c in r.others(result.excluded) if c.key == card), None)
            if not chosen:
                return "stale"
            self.memory.pick_second(r.request, chosen)
        elif action == "nosecond" and r.recall and r.recall.second:
            self.memory.drop_second(r.request)
        elif action == "keep" and r.pinned:
            self.memory.keep(r.request, [x.offer for x in r.matches.values() if x and x.pinned])
        elif action == "reject" and m and not m.pinned and offer_key(m.offer) == offer:
            self.learner.learn(r.request, m.offer, False, cheapest, avoid)
            self.memory.reject(r.request, m.offer)
        elif action == "forget" and r.pinned:
            self.memory.forget(r.request)
        else:
            return "stale"
        self._replan(rid, memory=True)
        return "ok"

    def pick_group(self, rid: str, item: int, line: str, wanted: dict[str, str]) -> str:
        """"Any of these is fine": the cheapest product that has everything in ``wanted`` (brand, type, pack, size), now and
        next time. With nothing in it, every product that fits the line is fine. Returns "ok", "stale" or "gone"."""
        wanted = {k: v for k, v in wanted.items() if v}
        if not wanted:
            return self.set_rule(rid, item, line, "any")
        result = self.results.get(rid)
        if result is None:
            return "gone"
        if not 0 <= item < len(result.items) or result.items[item].request.query != line:
            return "stale"
        r = result.items[item]
        cards = [c for c in r.cards if fits(c, wanted)]
        if r.pinned or not cards:
            return "stale"
        avoid = r.recall.avoid if r.recall else frozenset()
        if not self.memory.pick_group(r.request, wanted, cards, r.shown):
            return "stale"
        self.learner.learn(r.request, min((c.cheapest() for c in cards), key=lambda o: o.price), True, None, avoid)
        self.store.log("group", rid, line)
        self._replan(rid, memory=True)
        return "ok"

    def forget_all(self, learned: bool = False) -> int:
        """Clear every answer to "Which one do you mean?"; ``learned``: also the avoided words and the model. A copy of the
        database is made first: when that fails, nothing is cleared. Open comparisons keep their plan. Returns how many
        rows went."""
        self.store.copy_now(self.settings.backups, "before-clear")
        n = self.memory.forget_all(self.learner if learned else None)
        self.store.log("forgot", "", f"{'learned' if learned else 'choices'}:{n}")
        return n

    # Replacement rules: what shopper may take when a shop does not have your product.
    def set_rule(self, rid: str, item: int, line: str, rule: str) -> str:
        """The rule of one line of an open comparison; "" follows the rule for every item. Plans again at once, from the
        prices already found. Returns "ok", "stale" or "gone"."""
        result = self.results.get(rid)
        if result is None:
            return "gone"
        if not 0 <= item < len(result.items) or result.items[item].request.query != line:
            return "stale"
        if not self.memory.set_rule(result.items[item].request, rule):
            return "stale"
        self.store.log("rule", rid, f"{line}: {rule or 'default'}")
        self._replan(rid, memory=True)
        return "ok"

    async def push_once(self, rid: str) -> list[str]:
        """Push a result's plan at most once, from any interface: a double tap, a refresh, or
        the bot and the page together must not add everything twice."""
        result = self.results.get(rid)
        if result is None:
            return ["This comparison is no longer open. Compare the list again."]
        if rid in self.push_log:
            return ["Already added to your carts:", *self.push_log[rid]]
        if any(r.needs_pick for r in result.items):
            return await self.push_carts(result)  # refuses, and is not recorded, so it can run after the pick
        self.push_log[rid] = [ADDING[0]]  # claimed before the first await, and saved: a restart must not repeat it
        self._save(rid)
        plan = _plan_key(result)
        try:
            lines = await self.push_carts(result, {s for r, s in self.shop_pushes if r == rid}, rid=rid)
        except BaseException:
            self.push_log.pop(rid, None)  # each shop keeps its own record, so a second try skips what was added
            self._save(rid)
            raise
        self.push_said[rid] = lines
        if any("cart push failed" in x for x in lines) or _plan_key(result) != plan:
            self.push_log.pop(rid, None)  # a shop failed, or you changed the plan meanwhile: the rest can still be added
        else:
            self.push_log[rid] = lines
        self._render(rid)
        return lines

    async def push_shop(self, rid: str, shop: str) -> list[str]:
        """One order card's "Add to cart": push that shop's lines once. Refused after a whole-plan push."""
        result = self.results.get(rid)
        if result is None:
            return ["This comparison is no longer open. Compare the list again."]
        if rid in self.push_log:
            return ["Already added with the whole plan:", *self.push_log[rid]]
        if (rid, shop) in self.shop_pushes:
            return self.shop_pushes[(rid, shop)]
        a, best = self.adapters.get(shop), result.best
        if not best or shop not in best.platforms or not (a and a.supports_cart_push):
            return [f"{a.label if a else shop}: shopper cannot fill this cart."]
        if any(r.needs_pick for r in result.items):
            return ["Not added: choose your product first for "
                    + "; ".join(r.request.query for r in result.items if r.needs_pick) + "."]
        return await self._push(rid, shop)

    async def _push(self, rid: str, shop: str) -> list[str]:
        """Fill one shop's cart with its lines of the best plan, less what an earlier push left there.
        Both the order card and the whole-plan button come here, so neither can add an item twice."""
        a, best = self.adapters[shop], self.results[rid].best
        self.shop_pushes[(rid, shop)] = [ADDING[1]]  # claimed before the first await, and saved
        self._save(rid)
        lines = [(m.offer, m.request.qty) for m in best.assignments.values() if m.offer.platform == shop]
        had = {(o_url, name): q for _, o_url, name, q in self.in_cart.get((rid, shop), ())}
        todo = [(o, q - had.get((o.url, o.name), 0)) for o, q in lines if q > had.get((o.url, o.name), 0)]
        fewer = [f"{name}: {q} in the cart, the plan now wants {next((n for o, n in lines if (o.url, o.name) == (u, name)), 0)}"
                 for (u, name), q in had.items() if q > next((n for o, n in lines if (o.url, o.name) == (u, name)), 0)]
        try:
            done_lines = [f"{a.label}: {x}" for x in await a.add_to_cart(todo)] if todo else []
            self.shop_pushes[(rid, shop)] = done_lines + [f"{a.label}: lower this in the cart yourself: {x}" for x in fewer] \
                or [f"{a.label}: the cart already has these items"]
            self.pushed_lines[(rid, shop)] = _lines_key(lines)
            self.in_cart.pop((rid, shop), None)
        except BaseException as e:  # a failed push can be tried again
            if not isinstance(e, Exception):  # cancelled half-way: some items may be in the cart, so no repeat
                self.shop_pushes[(rid, shop)] = [STOPPED]
                raise
            self.shop_pushes.pop((rid, shop), None)
            self._save(rid)
            return [f"{a.label}: cart push failed: {type(e).__name__}: {e}. Try again."]
        self._render(rid)  # filling a cart is not placing the order: you still tick Done
        return self.shop_pushes[(rid, shop)]

    def mark_done(self, rid: str, shop: str, done: bool = True) -> bool:
        result = self.results.get(rid)
        if result is None or not result.best or shop not in result.best.platforms:
            return False
        (self.done.setdefault(rid, set()).add if done else self.done.setdefault(rid, set()).discard)(shop)
        best = result.best
        if done:
            alone = result.single if result.single and not result.single.missing else None
            if best.missing:
                alone = None  # the plan itself is not the whole basket, so there is nothing to compare with
            self.store.place_order(rid, shop, best.subtotals[shop], best.subtotals[shop] + best.fees[shop],
                                   len(best.platforms), alone.total if alone else None)
            self.restock.record(rid, shop, [m.request for m in best.assignments.values() if m.offer.platform == shop])
        else:
            self.store.drop_order(rid, shop)
            self.restock.drop(rid, shop)
        self.store.log("order_done" if done else "order_undone", rid, shop)
        self._render(rid)
        return True

    def set_paid(self, rid: str, shop: str, paid: float | None) -> bool:
        """The total you really paid for one placed order."""
        ok = self.store.set_paid(rid, shop, paid)
        if ok and self.results.get(rid) is not None:
            self._render(rid)
        return ok

    async def push_carts(self, result: CompareResult, skip: set[str] = frozenset(),
                         rid: str | None = None) -> list[str]:
        """Put the best plan into your real carts where the platform allows it; otherwise say how.
        ``skip``: shops already pushed from their order card. ``rid``: record what each cart got."""
        best = result.best
        if not best:
            return ["Nothing to push: no plan."]
        pending = [r.request.query for r in result.items if r.needs_pick]
        if pending:
            return ["Not added: choose your product first for " + "; ".join(pending) + "."]
        out = []
        for platform in best.platforms:
            a = self.adapters.get(platform)
            lines = [(m.offer, m.request.qty) for m in best.assignments.values() if m.offer.platform == platform]
            name = a.label if a else platform
            if platform in skip:
                out.append(f"{name}: already added from its order card")
                continue
            if a and a.supports_cart_push and rid:
                out += await self._push(rid, platform)
            elif a and a.supports_cart_push:
                try:
                    out += [f"{name}: {x}" for x in await a.add_to_cart(lines)]
                except Exception as e:
                    out.append(f"{name}: cart push failed: {type(e).__name__}: {e}")
            else:
                link = a.cart_link(lines) if a else None
                out.append(f"{name}: no cart push; " + (f"open {link}" if link else "add the items from the product links"))
        return out

    async def close(self) -> None:
        for a in self.adapters.values():
            await a.close()
        if self.browser:
            await self.browser.close()
