"""talabat shops read page by page in your Shopping Chrome: talabat Mart and Carrefour.

On 2026-12-25 talabat answered shopper's own item requests with a bot check, from the cloud and from the home PC, while the
shop's pages open normally in Shopping Chrome. So these shops are read the way you read them: open the aisle, look at the
products. shopper reads the product data that is in the page itself.

- Only the aisle an item is in (``data/talabat_aisles.txt``), only when a search needs it, and it is kept for a day.
- One talabat page at a time, over all shops, with a pause between pages.
- A bot check, a block or "too many requests": shopper stops for all these shops and waits BLOCK_PAUSE. It does not answer,
  click, wait out or go around the check.

The shop's fees and list of aisles still come from talabat's open menu route, with no browser.

Facts: an aisle's address is ``<shop>/<category>/<aisle>?aid=<area>`` (public links, 2026-10-20). Assumption, not yet seen
live: the page carries the same ``itemsData`` as the data route did, and ``&page=2`` opens the second page. When that is
wrong, the search saves the page and says so; ``currentPage`` in the data is checked, so a page is never counted twice.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

from playwright.async_api import Error as PlaywrightError

from ..browser import BrowserSession, dump_page, safe_evaluate
from ..catalog import DATA as LISTS, read
from ..matching import has_word, tokens
from ..models import Offer, now_utc
from .talabat import BLOCK_PAUSE, KEEP_OLD, SITE, Blocked, TalabatShopAdapter

log = logging.getLogger(__name__)
PAGE_GAP_S = 1.0
MAX_PAGES = 10  # 200 products. Longer aisles are read this far, and the page says so
UNREADABLE_PAUSE_S = 900  # after a page without product data: do not open ten more of them for the rest of the list
_locks: dict[int, asyncio.Lock] = {}
PARTLY_S = 600  # how long after a search the page says that an aisle was read only in part


class Unreadable(RuntimeError):
    """A page opened, but its product data is not where shopper looks."""


ITEMS_JS = r"""() => {
  const el = document.getElementById('__NEXT_DATA__');
  if (!el) return null;
  try {
    const d = JSON.parse(el.textContent), s = ((d.props || {}).pageProps || {}).initialState || {};
    return s.itemsData ? {itemsData: s.itemsData, query: d.query || {}} : null;
  } catch (e) { return null; }
}"""

CHECK_JS = r"""() => /just a moment|attention required|access denied|verify you are human/i.test(document.title)
  || !!document.querySelector('#challenge-form, #challenge-running, #challenge-stage, #cf-error-details')"""


def _one_page() -> asyncio.Lock:
    """One talabat page at a time over all shops (per event loop)."""
    return _locks.setdefault(id(asyncio.get_running_loop()), asyncio.Lock())


@lru_cache(maxsize=1)
def aisle_map() -> dict[str, list[list[str]]]:
    """Kind of item -> groups of aisles, the most likely group first."""
    out: dict[str, list[list[str]]] = {}
    for line in (LISTS / "talabat_aisles.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            kinds, _, aisles = line.partition(":")
            groups = [[a.strip() for a in g.split("+")] for g in aisles.split(",")]
            out.update({k.strip(): groups for k in kinds.split(",")})
    return out


class TalabatPageAdapter(TalabatShopAdapter):
    needs_browser = True
    slow = True

    def __init__(self, *args, session: BrowserSession, wait_s: float = 10, **kw):
        super().__init__(*args, **kw)
        self.session = session
        self.wait_s = wait_s
        self.cache_path = self.cache_path.with_name(f"talabat_pages_{self.branch_id}.json")
        self.check_path = self.cache_path.with_name("talabat_check.json")  # shared: a check is for the whole site
        self.keep_page = False  # --debug: read the aisle again and save its first page
        self._began = now_utc()
        self._unreadable = (0.0, "")
        self._partly: dict[str, float] = {}  # aisles read only in part -> when a search last used them
        self._again: set[str] = set()  # aisles read since --debug was set

    # ---- what is kept --------------------------------------------------------
    def _state(self) -> dict:
        if self._snapshot is None:
            self._snapshot = self._cached() or {"fetched_at": None, "store": {}, "subs": [], "aisles": {}}
        return self._snapshot

    def _save(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(self._state(), ensure_ascii=False), encoding="utf-8")

    def _young(self, at: str | None) -> bool:
        return bool(at) and now_utc() - datetime.fromisoformat(at) < self.max_age

    def _checked(self) -> bool:
        """talabat showed a check less than BLOCK_PAUSE ago. With --debug, only a check of this run counts."""
        if not self.check_path.exists():
            return False
        at = datetime.fromisoformat(json.loads(self.check_path.read_text(encoding="utf-8"))["at"])
        return now_utc() - at < BLOCK_PAUSE and not (self.keep_page and at < self._began)

    async def _menu(self) -> list[tuple[str, str, int]]:
        """The shop's aisles, and its fees. Read once a day; an older copy is used when talabat does not answer."""
        st = self._state()
        if not self._young(st["fetched_at"]):
            try:
                store, subs = self.parse_menu(await self._get("menu.json"))
            except Exception as e:
                if not st["subs"]:
                    raise RuntimeError(f"{self.label}: talabat did not send the shop's list of aisles ({e}).") from e
                log.warning("%s: using the older list of aisles: %s", self.label, e)
            else:
                st.update(fetched_at=now_utc().isoformat(), store=store, subs=subs)
                self._save()
        return [tuple(s) for s in st["subs"]]

    async def snapshot(self, wait: bool = False) -> dict:
        """At start-up: only the list of aisles and the fees. No page is opened before a search needs one."""
        await self._menu()
        return self._state()

    async def refresh(self) -> dict:
        raise NotImplementedError("read aisle by aisle, when a search needs it")

    def titles(self) -> list[str]:
        return [i["title"] for a in self._state()["aisles"].values() for i in a["items"]]

    # ---- which aisles ----------------------------------------------------------
    async def aisles_for(self, query: str) -> list[list[str]]:
        """Groups of "category/aisle" of this shop to look in, the most likely group first."""
        subs = [(c, s) for c, s, _ in await self._menu() if c not in self.skip]
        kind = read(query).kind
        groups = aisle_map().get(kind.name) if kind else None
        if groups is None:  # not in the item tree: an aisle whose name is in the line, such as "stationery"
            want = tokens(query)
            named = [f"{c}/{s}" for c, s in subs if any(has_word(w, tokens(s.replace("-", " "))) for w in want)]
            if not named:
                raise RuntimeError(f"shopper does not know in which talabat aisle \"{query}\" is, so it did not look.")
            return [[n] for n in named[:2]]
        here = [[f"{c}/{s}" for name in g for c, s in subs if name in (s, f"{c}/{s}")] for g in groups]
        return [g for g in here if g]

    # ---- reading a page --------------------------------------------------------
    async def _open(self, aisle: str, n: int) -> tuple[list[dict], int]:
        """One page of an aisle, as you would open it: (products, number of pages)."""
        page = await self.session.new_page()
        try:
            r = await page.goto(f"{SITE}/{self.branch_id}/{self.branch_slug}/{aisle}?aid={self.area_id}" + (f"&page={n}" if n > 1 else ""),
                                wait_until="domcontentloaded", timeout=45000)
            if r is not None and r.status in (403, 429):
                raise Blocked("talabat shows a bot check")
            got = None
            for _ in range(int(self.wait_s * 2)):
                got = await safe_evaluate(page, ITEMS_JS, None)
                if got:
                    break
                if await safe_evaluate(page, CHECK_JS, False):
                    raise Blocked("talabat shows a bot check")
                await page.wait_for_timeout(500)
            if self.keep_page and n == 1 or not got:
                kind = "search" if got else "failed-search"
                dump = dump_page(self.session.settings, self.name, aisle, await page.content(), {"url": page.url}, kind=kind)
                log.warning("%s: saved the page of %s to %s", self.label, aisle, dump)
                if not got:
                    raise Unreadable(f"{self.label}: the page of {aisle} has no product data that shopper can read. "
                                       f"Saved the page to {dump} — send me that folder.")
            where = got["query"].get("subCategorySlug")
            if where and where != aisle.split("/")[1]:
                raise RuntimeError(f"{self.label}: talabat opened {where} instead of {aisle}.")
            if n > 1 and int(got["itemsData"].get("currentPage") or 1) != n:
                return [], 0  # talabat showed another page again
            return self.parse_items({"initialState": got})
        finally:
            await page.close()

    async def _aisle(self, aisle: str) -> dict:
        """The aisle's products: the copy of today, or read now. An older copy is used only when talabat cannot be read."""
        kept = self._state()["aisles"].get(aisle)
        fresh = lambda: self._state()["aisles"].get(aisle)  # noqa: E731
        if kept and self._young(kept["at"]) and not (self.keep_page and aisle not in self._again):
            return kept
        async with _one_page():
            if fresh() is not kept:  # read by another line while this one waited
                return fresh()
            try:
                if self._checked():
                    raise Blocked("talabat showed a bot check")
                if time.monotonic() < self._unreadable[0]:
                    raise Unreadable(self._unreadable[1])
                items: dict[str, dict] = {}
                pages, n = 1, 1
                while n <= min(pages, MAX_PAGES):
                    got, of = await self._open(aisle, n)
                    if n == 1:
                        pages = of
                    if not got:
                        break
                    for it in got:
                        items.setdefault(str(it["sku"]), it)
                    n += 1
                    await asyncio.sleep(PAGE_GAP_S)
            except Exception as e:
                if isinstance(e, Blocked):
                    self.check_path.parent.mkdir(parents=True, exist_ok=True)
                    if not self._checked():
                        self.check_path.write_text(json.dumps({"at": now_utc().isoformat()}), encoding="utf-8")
                elif isinstance(e, (Unreadable, PlaywrightError)) and time.monotonic() >= self._unreadable[0]:
                    self._unreadable = (time.monotonic() + UNREADABLE_PAUSE_S, str(e))
                if kept and now_utc() - datetime.fromisoformat(kept["at"]) < KEEP_OLD:
                    log.warning("%s: %s; using the prices of %s", self.label, e, kept["at"][:10])
                    return kept
                if isinstance(e, Blocked):
                    raise RuntimeError(self._stopped()) from e
                raise
            self.check_path.unlink(missing_ok=True)  # talabat opens again
            self._again.add(aisle)
            self._state()["aisles"][aisle] = {"at": now_utc().isoformat(), "pages": pages, "read": n - 1, "items": list(items.values())}
            self._save()
            return fresh()

    # ---- Adapter ---------------------------------------------------------------
    async def search(self, query: str, limit: int = 12) -> list[Offer]:
        want = tokens(query)
        if not want:
            return []
        found: dict[str, tuple[float, Offer]] = {}
        for group in await self.aisles_for(query):
            for aisle in group:
                kept = await self._aisle(aisle)
                if kept["read"] < kept["pages"]:
                    self._partly[aisle] = time.monotonic()
                for o in self.offers_from({"fetched_at": kept["at"], "items": kept["items"]}):
                    have = tokens(o.name)
                    hit = sum(has_word(w, have) for w in want) / len(want)
                    if hit >= 0.6:
                        found.setdefault(o.sku, (hit, o))
            if any(hit == 1 and o.in_stock for hit, o in found.values()):
                break
        return [o for _, o in sorted(found.values(), key=lambda x: (-x[0], x[1].price))[:max(limit, 30)]]

    @staticmethod
    def _stopped() -> str:
        return (f"talabat shows a bot check in Shopping Chrome. shopper stopped and does not go around it. It tries again "
                f"{BLOCK_PAUSE // timedelta(hours=1)} hours after the check.")

    def warning(self) -> str:
        aisles = self._state()["aisles"]
        said = [self._stopped()] if self._checked() else []
        cut = [f"{a.split('/')[1].replace('-', ' ')} ({aisles[a]['read']} of {aisles[a]['pages']} pages)"
               for a, used in self._partly.items() if time.monotonic() - used < PARTLY_S and a in aisles]
        if cut:
            said.append(f"Read only in part, so a product or a lower price can be missing: {', '.join(cut)}.")
        return " ".join(said)
