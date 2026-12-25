"""Installable phone app (PWA) for the web page: manifest, icons and an offline notice.

Installed from the phone browser ("Add to Home screen" / "Install app") over the
Tailscale https address, it opens full screen like an app. The work still runs on the
home PC; when the PC is off, the app shows a short notice instead of a browser error.
"""
from __future__ import annotations

import json
import struct
from urllib.parse import quote
import zlib
from functools import lru_cache

from .icons import icon
from .theme import LIGHT, THEME

SERVICE_WORKER = """const OFFLINE = '/offline';
self.addEventListener('install', e => e.waitUntil(caches.open('shopper').then(c => c.add(OFFLINE)).then(() => self.skipWaiting())));
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
// Network only: prices must be live. Navigations that fail get the offline notice.
self.addEventListener('fetch', e => {
  if (e.request.mode !== 'navigate') return;
  e.respondWith(fetch(e.request).catch(() => caches.match(OFFLINE)));
});
self.addEventListener('push', e => {
  const m = e.data ? e.data.json() : {title: 'shopper', body: '', url: '/'};
  e.waitUntil(self.registration.showNotification(m.title, {body: m.body, icon: '/icon-192.png', data: m.url}));
});
self.addEventListener('notificationclick', e => {
  e.notification.close();
  e.waitUntil(self.clients.openWindow(e.notification.data || '/'));
});
"""

OFFLINE_BODY = ("<div class='panel plan'><p>The home PC did not answer. Check that it is on, "
                "awake and signed in to Tailscale, and that shopper is open on it.</p>"
                "<p>The list you were typing is kept on this phone.</p>"
                "<p><button onclick='location.reload()'>Retry</button></p></div>")


def manifest(token: str | None) -> str:
    start = f"/?t={quote(token)}" if token else "/"
    return json.dumps({
        "name": "shopper", "short_name": "shopper", "description": "Best basket price in New Cairo",
        "start_url": start, "scope": "/", "display": "standalone",
        "background_color": LIGHT["page"], "theme_color": THEME,
        "icons": [{"src": f"/icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png", "purpose": "any maskable"}
                  for n in (192, 512)],
        # Android: shopper is in the share menu, so a list from WhatsApp opens in Check your list.
        "share_target": {"action": f"/share?t={quote(token)}" if token else "/share", "method": "POST",
                         "enctype": "multipart/form-data", "params": {"title": "title", "text": "text", "url": "url"}},
        "shortcuts": [{"name": name, "url": f"{start}#go-{key}"} for key, name in (("lists", "My list"), ("orders", "Orders"))],
    })


TABS = (("shop", "Shop", "shopping-basket"), ("lists", "Lists", "list-checks"), ("orders", "Orders", "receipt-text"),
        ("prices", "Prices", "trending-down"), ("settings", "Settings", "sliders-horizontal"))


def tabs_html(token: str | None, unseen: int = 0) -> str:
    """The app's own navigation: an app window has no address bar and no back button."""
    q = f"?t={quote(token)}" if token else ""
    return f"<nav class=tabs aria-label=shopper><span class=brand>{icon('shopping-basket')}shopper</span>" + "".join(
        f"<a href='/{q}#go-{key}' data-go={key}>{icon(sign)}{name}"
        + (f"<b class=badge>{unseen}<span class=sr> new</span></b>" if key == "prices" and unseen else "") + "</a>"
        for key, name, sign in TABS) + "</nav>"


def head_tags(token: str | None) -> str:
    q = f"?t={quote(token)}" if token else ""
    return (f"<link rel=manifest href='/manifest.webmanifest{q}'><meta name=theme-color content='{THEME}'>"
            "<link rel=apple-touch-icon href='/icon-192.png'><meta name=apple-mobile-web-app-capable content=yes>"
            "<meta name=apple-mobile-web-app-title content=shopper>"
            "<script>if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js')</script>")


def add_head(html: str, token: str | None, unseen: int = 0) -> str:
    return html.replace("</head><body>", head_tags(token) + "</head><body>" + tabs_html(token, unseen), 1)


@lru_cache(maxsize=4)
def icon_png(size: int) -> bytes:
    """A white basket on bottle green with the mango price label, drawn in code so the repo carries no binary files."""
    s = size / 100  # draw on a 100-unit grid; content stays inside the maskable safe zone
    rgb = lambda h: tuple(int(h[k:k + 2], 16) for k in (1, 3, 5))  # noqa: E731
    green, white, mango = rgb(THEME), rgb("#F2F8F4"), rgb(LIGHT["label"])

    def colour(x: float, y: float) -> tuple[int, int, int]:
        if (x - 67) ** 2 + (y - 35) ** 2 <= 12.5 ** 2:  # the label, with its hole
            return green if (x - 67) ** 2 + (y - 35) ** 2 <= 3.6 ** 2 else mango
        if (x - 67) ** 2 + (y - 35) ** 2 <= 16 ** 2:
            return green
        if 46 <= y <= 53 and 22 <= x <= 78:  # rim
            return white
        if 53 < y <= 76 and 28 + (y - 53) * 0.2 <= x <= 72 - (y - 53) * 0.2:  # basket with three gaps
            return green if 58 <= y <= 70 and any(abs(x - c) <= 1.8 for c in (40, 50, 60)) else white
        if 27 <= y <= 46 and abs(x - (43 - (y - 27) * 0.55)) <= 3:  # handle
            return white
        return green

    def pixel(x: int, y: int) -> bytes:
        dots = [colour((x + a) / s, (y + b) / s) for a in (0.25, 0.75) for b in (0.25, 0.75)]
        return bytes(sum(d[k] for d in dots) // 4 for k in range(3))

    rows = b"".join(b"\x00" + b"".join(pixel(x, y) for x in range(size)) for y in range(size))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))
