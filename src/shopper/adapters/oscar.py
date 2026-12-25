"""Oscar Grand Stores' own website (oscarstores.com), read from its search box.

Verified live from the cloud (2026-12-25): the search box posts ``txtsearch`` to ``/search`` and gets one piece of HTML back
with every result ("Showing 848 results"): name with size, price, old price, photo, product link, and either "ADD TO CART"
or "Sold Out". No login. It takes 1 to 10 seconds. The site has no robots.txt, and its terms say nothing about automatic
reading. The site matches any word and does not put the best first: for "milk", baby cereal comes before milk, and three
in four results are sold out. So the whole answer is read and ranked here.
Not verified: the delivery fee, the minimum order, and whether prices differ by branch. The site says "Delivery within 2 Days".
"""
from __future__ import annotations

import asyncio
import html
import re

import httpx

from ..catalog import read
from ..matching import has_word, tokens
from ..models import Offer
from .base import Adapter

BASE = "https://www.oscarstores.com"
AT_ONCE = 2  # searches in flight: a small shop's server, and one search is heavy for it
KEEP = 80  # offers per search, best first
_CARD = '<div class="product_thumb">'
_FIELDS = {
    "url": re.compile(r'href="(/product/(\d+)/[^"]*)"'), "name": re.compile(r'<h4 class="product_name">(.*?)</h4>', re.S),
    "now": re.compile(r'<span class="current_price">(.*?)</span>', re.S), "was": re.compile(r'<span class="old_price">(.*?)</span>', re.S),
    "image": re.compile(r'<img[^>]*src="([^"]+)"'),
}
_COUNT = re.compile(r"Showing\s+(\d+)\s+results")
_NUM = re.compile(r"\d+(?:\.\d+)?")


def _text(raw: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", raw)).split())


def _price(text: str) -> float | None:
    m = _NUM.search(text.replace(",", ""))
    return float(m.group()) if m else None


class OscarAdapter(Adapter):
    login_url = BASE

    def __init__(self, name: str = "oscar", label: str = "Oscar"):
        self.name, self.label = name, label
        self._client: httpx.AsyncClient | None = None
        self._gate = asyncio.Semaphore(AT_ONCE)

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=45, follow_redirects=True, headers={
                "User-Agent": "Mozilla/5.0 (shopper personal price check)", "X-Requested-With": "XMLHttpRequest"})
        return self._client

    async def search(self, query: str, limit: int = 12) -> list[Offer]:
        async with self._gate:
            r = await self._http().post(f"{BASE}/search", data={"txtsearch": query})
        r.raise_for_status()
        return await asyncio.to_thread(self.best, query, r.text)  # up to 4 MB: keep the app answering meanwhile

    def best(self, query: str, page: str) -> list[Offer]:
        """What is in stock, the closest first: most of the words, then the same kind of item, then the site's order."""
        want, kind = tokens(query), read(query).kind

        def rank(o: Offer) -> tuple[float, bool]:
            have = tokens(o.name)
            found = read(o.name).kind
            return -sum(has_word(w, have) for w in want), not (kind and found and found.name == kind.name)
        return sorted((o for o in self.parse(page) if o.in_stock), key=rank)[:KEEP]

    def parse(self, page: str) -> list[Offer]:
        count = _COUNT.search(page)
        if not count:  # not a results page: an error page must not read as "Oscar does not sell it"
            raise RuntimeError("Oscar sent a page without results. The site may have changed.")
        out = []
        for block in page.split(_CARD)[1:]:  # each card on its own: a missing field never borrows the next card's
            f = {k: rx.search(block) for k, rx in _FIELDS.items()}
            price = _price(_text(f["now"].group(1))) if f["now"] else None
            if not price or not f["name"] or not f["url"]:
                continue
            was = _price(_text(f["was"].group(1))) if f["was"] else None
            out.append(Offer(self.name, _text(f["name"].group(1)), price, BASE + html.unescape(f["url"].group(1)), sku=f["url"].group(2),
                             regular_price=was if was and was > price else None, in_stock="ADD TO CART" in block,
                             image=BASE + html.unescape(f["image"].group(1)) if f["image"] and f["image"].group(1).startswith("/") else ""))
        if int(count.group(1)) and not out:
            raise RuntimeError("Oscar's results could not be read. The site may have changed.")
        return out

    async def close(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None
