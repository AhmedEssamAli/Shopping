"""Any talabat grocery shop (talabat Mart, Carrefour, Spinneys, Metro, Lulu, ...) for one
branch, read from talabat's own Next.js data routes.

Verified 2026-10-18 from a capture on the home PC and live from the cloud: the area's
grocery listing names every shop that delivers to you; each branch menu lists
categories, and each sub-category pages its items (20 per page) with title, price,
originalPrice, sku and stockAmount. talabat's web has no item search for these shops, so
the adapter snapshots each branch catalogue at most once per ``max_age_hours`` and
searches it locally. talabat Mart is ~9,000 items (~550 requests, ~3.5 min).

Since 2026-12-25 talabat answers item requests from the cloud with a bot check (Cloudflare, 403); the shop list and the
menus still come. shopper does not go around it: the download stops at the first one and waits BLOCK_PAUSE. Prices that
could not be read again keep the day they were read (``at`` on the item) and are dropped after KEEP_OLD.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

import httpx

from ..matching import has_word, tokens
from ..models import Offer, PlatformFees, now_utc
from .base import Adapter

log = logging.getLogger(__name__)
DATA = "https://www.talabat.com/_next/data/manifests"
SITE = "https://www.talabat.com/egypt/grocery"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Safari/537.36"
# talabat answers 429 when several catalogues download at once (seen on the home PC,
# 2026-10-19). So: one shop at a time, 2 requests in flight, a gap after each, and
# back off on 429 / 5xx.
REQUEST_GAP_S = 0.3
RETRIES = 6
BLOCK_PAUSE = timedelta(hours=6)  # after a bot check, before asking again (`shopper refresh talabat` asks at once)
KEEP_OLD = timedelta(days=7)  # a price that could not be read again for this long is not used any more
_locks: dict[int, asyncio.Lock] = {}


class Blocked(RuntimeError):
    """talabat wants to see a person. Stop; never go around it."""


def _download_lock() -> asyncio.Lock:
    """One catalogue download at a time across all talabat shops (per event loop)."""
    loop = asyncio.get_running_loop()
    return _locks.setdefault(id(loop), asyncio.Lock())


def _first_image(item: dict) -> str:
    """The item's photo URL. The field name in talabat's data is not verified, so a few are tried."""
    for k in ("image", "imageUrl", "image_url", "images", "imageUrls"):
        v = item.get(k)
        if isinstance(v, list):
            v = v[0] if v else None
        if isinstance(v, dict):
            v = v.get("url") or v.get("src")
        if isinstance(v, str) and v.startswith("http"):
            return v
    return ""


class TalabatShopAdapter(Adapter):
    needs_browser = False

    def __init__(self, name: str, label: str, area_id: int, branch_id: int, branch_slug: str, cache_dir: Path,
                 max_age_hours: float = 24, concurrency: int = 2, skip_categories: tuple[str, ...] = ()):
        self.name, self.label = name, label
        self.area_id, self.branch_id, self.branch_slug = area_id, branch_id, branch_slug
        self.cache_path = cache_dir / f"talabat_{branch_id}.json"
        self.max_age = timedelta(hours=max_age_hours)
        self.concurrency = concurrency
        self.skip = set(skip_categories)
        self.login_url = f"{SITE}/{branch_id}/{branch_slug}?aid={area_id}"
        self._snapshot: dict | None = None
        self._bg: asyncio.Task | None = None
        self._client: httpx.AsyncClient | None = None

    # ---- talabat data routes -------------------------------------------------
    def _params(self, **extra) -> dict:
        return {"aid": self.area_id, "countrySlug": "egypt", "vertical": "grocery",
                "branchId": self.branch_id, "branchSlug": self.branch_slug, **extra}

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=30, headers={"User-Agent": UA}, follow_redirects=False)
        return self._client

    async def _get(self, route: str, **extra) -> dict:
        for attempt in range(RETRIES):
            try:
                r = await self._http().get(f"{DATA}/{route}", params=self._params(**extra))
            except httpx.TransportError:
                if attempt == RETRIES - 1:
                    raise
                await asyncio.sleep(2 * 2 ** attempt)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                if attempt == RETRIES - 1:
                    r.raise_for_status()
                wait = r.headers.get("Retry-After", "")
                await asyncio.sleep(float(wait) if wait.isdigit() else min(60.0, 3 * 2 ** attempt))
                continue
            if r.status_code == 403:
                raise Blocked("talabat shows a bot check")
            r.raise_for_status()
            return r.json()["pageProps"]
        raise RuntimeError("unreachable")

    @staticmethod
    def parse_menu(props: dict) -> tuple[dict, list[tuple[str, str, int]]]:
        st = props["initialState"]
        subs = [(c["slug"], s["slug"], s.get("count", 0)) for c in st["categories"] for s in c.get("subCategories") or []]
        return st.get("groceryStore") or {}, subs

    @staticmethod
    def parse_items(props: dict) -> tuple[list[dict], int]:
        data = (props.get("initialState") or {}).get("itemsData")
        if not data:  # talabat redirects past the last page
            return [], 0
        keep = ("title", "slug", "price", "originalPrice", "sku", "stockAmount")
        return [{**{k: i.get(k) for k in keep}, "image": _first_image(i)} for i in data["items"]], int(data.get("pageCount") or 1)

    async def refresh(self) -> dict:
        """Download the whole branch catalogue and save it to the cache file."""
        async with _download_lock():
            return await self._refresh()

    async def _refresh(self) -> dict:
        old = self._snapshot or self._cached() or {}
        blocked = False
        try:
            store, subs = self.parse_menu(await self._get("menu.json"))
        except Blocked:
            store, subs, blocked = old.get("store") or {}, [], True
        sem = asyncio.Semaphore(self.concurrency)
        items: dict[str, dict] = {}
        failed: list[str] = []

        async def page(cat: str, sub: str, n: int) -> int:
            async with sem:
                if blocked:
                    raise Blocked("stopped after a bot check")
                got, pages = self.parse_items(await self._get("grocery-items.json", categorySlug=cat,
                                                              subCategorySlug=sub, page=n))
                await asyncio.sleep(REQUEST_GAP_S)
            for it in got:
                items.setdefault(str(it["sku"]), it)
            return pages

        async def sub_all(cat: str, sub: str) -> None:
            nonlocal blocked
            try:
                pages = await page(cat, sub, 1)
                await asyncio.gather(*(page(cat, sub, n) for n in range(2, pages + 1)))
            except Exception as e:  # one broken aisle must not lose the rest
                blocked = blocked or isinstance(e, Blocked)
                failed.append(f"{cat}/{sub}")
                log.debug("talabat %s %s/%s failed: %s", self.label, cat, sub, e)

        await asyncio.gather(*(sub_all(c, s) for c, s, _ in subs if c not in self.skip))
        now = now_utc()
        if failed or blocked:
            # Before 2026-12-25 a failed download gave old prices a new date. When most aisles had failed, no date is right.
            undated = "blocked" not in old and old.get("failed", 0) > len(subs) / 2
            for it in [] if undated else old.get("items", []):  # last known prices for aisles that failed
                at = it.get("at") or old["fetched_at"]
                if now - datetime.fromisoformat(at) < KEEP_OLD:
                    items.setdefault(str(it["sku"]), {**it, "at": at})
            log.warning("%s: %s; kept the older prices that have a date and will try again later.", self.label,
                        "talabat shows a bot check" if blocked else f"{len(failed)} of {len(subs)} aisles failed (talabat rate limit?)")
        snap = {"fetched_at": now.isoformat(), "store": store, "items": list(items.values()),
                "failed": len(failed), "aisles": len(subs), "blocked": blocked}
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        self.cache_path.write_text(json.dumps(snap, ensure_ascii=False), encoding="utf-8")
        log.info("%s snapshot: %d items", self.label, len(items))
        return snap

    def _cached(self) -> dict | None:
        return json.loads(self.cache_path.read_text(encoding="utf-8")) if self.cache_path.exists() else None

    def _paused(self, snap: dict) -> bool:
        return bool(snap.get("blocked")) and now_utc() - datetime.fromisoformat(snap["fetched_at"]) < BLOCK_PAUSE

    def _is_fresh(self, snap: dict | None) -> bool:
        """Fresh = recent and complete. A snapshot with failed aisles is retried (in the background)."""
        return (bool(snap) and not snap.get("failed")
                and now_utc() - datetime.fromisoformat(snap["fetched_at"]) < self.max_age)

    async def snapshot(self, wait: bool = False) -> dict:
        """The cached catalogue. A stale copy is served while a new one downloads in the background.

        With no copy yet, the download starts in the background and a search is told to try
        later, so one shop's first download (minutes for talabat Mart) never holds up a whole
        comparison. ``wait=True`` (start-up warm-up) waits for it instead.
        """
        if self._snapshot is None and self.cache_path.exists():
            self._snapshot = self._cached()
        downloading = self._bg is not None and not self._bg.done()
        if self._snapshot is None:
            if not downloading:
                self._bg = asyncio.create_task(self._refresh_bg())
            if wait:
                await asyncio.shield(self._bg)
                if self._snapshot is not None:
                    return self._snapshot
                raise RuntimeError(f"{self.label}: catalogue download failed; see the log, then retry.")
            raise RuntimeError(f"{self.label}: catalogue still downloading (first run). "
                               "Try again in a few minutes, or run `shopper refresh talabat` once.")
        if not self._is_fresh(self._snapshot) and not self._paused(self._snapshot) and not downloading:
            self._bg = asyncio.create_task(self._refresh_bg())
        return self._snapshot

    async def _refresh_bg(self) -> None:
        try:
            self._snapshot = await self.refresh()
        except Exception:
            log.exception("talabat background refresh failed; keeping the old snapshot")

    def titles(self) -> list[str]:
        """The product names shopper has of this shop now."""
        return [i["title"] for i in (self._snapshot or {}).get("items", [])]

    # ---- Adapter -------------------------------------------------------------
    def offers_from(self, snap: dict) -> list[Offer]:
        read, now = datetime.fromisoformat(snap["fetched_at"]), now_utc()
        base = f"{SITE}/{self.branch_id}/{self.branch_slug}/product"
        out = []
        for it in snap["items"]:
            if it.get("price") is None:
                continue
            at = datetime.fromisoformat(it["at"]) if it.get("at") else read
            if it.get("at") and now - at >= KEEP_OLD:
                continue
            reg = it.get("originalPrice")
            out.append(Offer(
                platform=self.name, name=" ".join(it["title"].split()), price=float(it["price"]),
                regular_price=float(reg) if reg else None,
                url=f"{base}/{it['slug']}/s/{it['sku']}?aid={self.area_id}",
                sku=str(it["sku"]), in_stock=(it.get("stockAmount") or 0) > 0, fetched_at=at, image=it.get("image") or "",
            ))
        return out

    async def search(self, query: str, limit: int = 12) -> list[Offer]:
        want = tokens(query)
        if not want:
            return []
        scored = []
        snap = await self.snapshot()
        offers = self.offers_from(snap)
        if not offers and (snap.get("failed") or snap.get("blocked")):  # no prices is not the same as "does not sell it"
            raise RuntimeError(self.warning() or "talabat did not send this shop's prices. shopper tries again with the next search.")
        for o in offers:
            have = tokens(o.name)
            hit = sum(has_word(w, have) for w in want) / len(want)
            if hit >= 0.6:
                scored.append((hit, o))
        scored.sort(key=lambda x: (-x[0], x[1].price))
        return [o for _, o in scored[: max(limit, 30)]]

    def warning(self) -> str:
        if not (self._snapshot or {}).get("blocked"):
            return ""
        dates = [o.fetched_at for o in self.offers_from(self._snapshot)]
        kept = (f"The prices here are from {min(dates).astimezone():%d %b} or later, and are dropped after {KEEP_OLD.days} days."
                if dates else "There are no usable prices for this shop now.")
        return f"talabat shows a bot check, so shopper could not read new prices. {kept}"

    def live_fees(self) -> PlatformFees | None:
        store = (self._snapshot or {}).get("store")
        if not store or store.get("deliveryFee") is None:
            return None
        return PlatformFees(delivery_fee=float(store["deliveryFee"]),
                            min_order=float(store.get("minimumOrderValue") or 0), verified=True)

    async def close(self) -> None:
        if self._bg and not self._bg.done():
            self._bg.cancel()
        if self._client:
            await self._client.aclose()
            self._client = None


async def list_shops(area_id: int, area_slug: str) -> list[dict]:
    """Every grocery shop talabat delivers from to this area (all listing pages)."""
    out: dict[int, dict] = {}
    async with httpx.AsyncClient(timeout=30, headers={"User-Agent": UA}) as http:
        for page in range(1, 20):
            r = await http.get(f"{DATA}/vertical/vertical-area.json", params={
                "countrySlug": "egypt", "vertical": "groceries", "areaId": area_id, "areaSlug": area_slug, "page": page})
            r.raise_for_status()
            vendors = r.json()["pageProps"].get("vendors") or []
            if not vendors:
                break
            for v in vendors:
                out.setdefault(int(v["branchId"]), {
                    "branch_id": int(v["branchId"]), "slug": v["branchSlug"], "name": v["name"],
                    "kind": v.get("cuisineString", ""), "delivery_fee": v.get("deliveryFee"),
                    "min_order": v.get("minimumOrderAmount")})
    return list(out.values())
