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

THEME = "#16A34A"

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

OFFLINE_BODY = ("<h1>shopper is offline</h1><p class=muted>The home PC did not answer. Check that it is on, "
                "awake and signed in to Tailscale, and that shopper is open on it.</p>"
                "<p>The list you were typing is kept on this phone.</p>"
                "<p><button onclick='location.reload()'>Retry</button></p>")


def manifest(token: str | None) -> str:
    start = f"/?t={quote(token)}" if token else "/"
    return json.dumps({
        "name": "shopper", "short_name": "shopper", "description": "Best basket price in New Cairo",
        "start_url": start, "scope": "/", "display": "standalone",
        "background_color": "#F8FAFC", "theme_color": THEME,
        "icons": [{"src": f"/icon-{n}.png", "sizes": f"{n}x{n}", "type": "image/png", "purpose": "any maskable"}
                  for n in (192, 512)],
        # Android: shopper is in the share menu, so a list from WhatsApp opens in Check your list.
        "share_target": {"action": f"/share?t={quote(token)}" if token else "/share", "method": "POST",
                         "enctype": "multipart/form-data", "params": {"title": "title", "text": "text", "url": "url"}},
        "shortcuts": [{"name": name, "url": f"{start}#go-{key}"} for key, name in (("lists", "My list"), ("orders", "Orders"))],
    })


TABS = (("shop", "Shop", "M4 5h2l2.2 10h9.3L20 8H7.2M10 20h.01M17 20h.01"), ("lists", "Lists", "M9 6h11M9 12h11M9 18h11M4 6h.01M4 12h.01M4 18h.01"),
        ("orders", "Orders", "M5 8h14l-1 12H6L5 8zM9 8a3 3 0 0 1 6 0"), ("prices", "Prices", "M4 17l5-6 4 3 7-8M20 11V6h-5"),
        ("settings", "Settings", "M4 7h9M17 7h3M4 17h3M11 17h9M15 4.8v4.4M9 14.8v4.4"))


def tabs_html(token: str | None, unseen: int = 0) -> str:
    """The app's own navigation: an app window has no address bar and no back button."""
    q = f"?t={quote(token)}" if token else ""
    return "<nav class=tabs aria-label=shopper>" + "".join(
        f"<a href='/{q}#go-{key}' data-go={key}><svg viewBox='0 0 24 24' aria-hidden=true><path d='{path}'/></svg>{name}"
        + (f"<b class=badge>{unseen}<span class=sr> new</span></b>" if key == "prices" and unseen else "") + "</a>"
        for key, name, path in TABS) + "</nav>"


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
    """A white cart on green, drawn in code so the repo carries no binary files."""
    s = size / 100  # draw on a 100-unit grid; content stays inside the maskable safe zone

    def inside(x: float, y: float) -> bool:
        x, y = x / s, y / s
        basket = 30 <= y <= 56 and 28 + (y - 30) * 0.25 <= x <= 74 - (y - 30) * 0.25
        handle = 22 <= x <= 32 and 26 <= y <= 31
        wheels = any((x - cx) ** 2 + (y - 66) ** 2 <= 25 for cx in (40, 62))
        return basket or handle or wheels

    green, white = bytes((0x16, 0xA3, 0x4A)), bytes((255, 255, 255))
    rows = b"".join(b"\x00" + b"".join(white if inside(x + 0.5, y + 0.5) else green for x in range(size))
                    for y in range(size))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))
