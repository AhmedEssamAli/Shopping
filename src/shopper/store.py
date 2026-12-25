"""SQLite: price history, comparisons, lists, watches and settings, with daily backups.

Every change that replaces rows runs in one transaction, so a crash cannot leave half a list."""
from __future__ import annotations

import json
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .models import ItemRequest, Offer, now_utc

SCHEMA = """
CREATE TABLE IF NOT EXISTS offers (
  platform TEXT, sku TEXT, name TEXT, price REAL, regular_price REAL, url TEXT, fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS offers_sku ON offers(platform, sku);
CREATE TABLE IF NOT EXISTS results (id TEXT PRIMARY KEY, created_at TEXT, html TEXT);
CREATE TABLE IF NOT EXISTS lists (chat_id INTEGER, pos INTEGER, query TEXT, qty INTEGER);
CREATE TABLE IF NOT EXISTS prefs (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS named_lists (name TEXT, pos INTEGER, query TEXT, qty INTEGER);
CREATE TABLE IF NOT EXISTS events (at TEXT, kind TEXT, rid TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS snapshots (id TEXT PRIMARY KEY, at TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS orders (
  rid TEXT, shop TEXT, at TEXT, items REAL, planned REAL, paid REAL, of INTEGER, alone REAL, PRIMARY KEY (rid, shop)
);
CREATE TABLE IF NOT EXISTS notices (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, title TEXT, body TEXT, url TEXT, seen INTEGER);
CREATE TABLE IF NOT EXISTS devices (endpoint TEXT PRIMARY KEY, p256dh TEXT, auth TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS watches (
  id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, query TEXT, target REAL,
  last_price REAL, last_platform TEXT, last_url TEXT, checked_at TEXT
);
"""



def copy_database(source: sqlite3.Connection, path: Path) -> None:
    """SQLite's own online copy: consistent even while another process writes."""
    target = sqlite3.connect(path)
    try:
        source.backup(target)
    finally:
        target.close()


def backups(folder: Path) -> list[Path]:
    """Daily backups, newest first."""
    return sorted(folder.glob("shopper-????-??-??.sqlite3"), reverse=True)


@dataclass
class Watch:
    id: int
    chat_id: int
    query: str
    target: float | None
    last_price: float | None
    last_platform: str | None
    last_url: str | None
    checked_at: str | None


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        # One asyncio thread uses this; TestClient and uvicorn may hand calls to another thread.
        self.db = sqlite3.connect(path, check_same_thread=False)
        # The CLI and `shopper serve` can write at the same time: wait for the other one, and let
        # readers work during a write.
        self.db.execute("PRAGMA busy_timeout=10000")
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        for column in ("summary", "lines"):  # added after the first release
            try:
                self.db.execute(f"ALTER TABLE results ADD COLUMN {column} TEXT")
            except sqlite3.OperationalError:
                pass

    def pref(self, key: str) -> str | None:
        row = self.db.execute("SELECT value FROM prefs WHERE key=?", (key,)).fetchone()
        return row[0] if row else None

    def set_pref(self, key: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO prefs VALUES (?,?)", (key, value))
        self.db.commit()

    def prefs(self, prefix: str) -> dict[str, str]:
        """Every setting that starts with ``prefix``, by the rest of its name."""
        return {k[len(prefix):]: v for k, v in self.db.execute("SELECT key, value FROM prefs") if k.startswith(prefix)}

    def recent_names(self, limit: int = 6000) -> list[str]:
        """Listing names seen before, newest first: they grow the item tree."""
        rows = self.db.execute("SELECT name FROM offers GROUP BY name ORDER BY MAX(fetched_at) DESC LIMIT ?", (limit,))
        return [r[0] for r in rows]

    def record_offers(self, offers: list[Offer]) -> None:
        self.db.executemany(
            "INSERT INTO offers VALUES (?,?,?,?,?,?,?)",
            [(o.platform, o.sku, o.name, o.price, o.regular_price, o.url, o.fetched_at.isoformat()) for o in offers],
        )
        self.db.commit()

    def price_history(self, platform: str, sku: str) -> list[tuple[str, float]]:
        rows = self.db.execute(
            "SELECT fetched_at, price FROM offers WHERE platform=? AND sku=? ORDER BY fetched_at", (platform, sku)
        )
        return list(rows)

    def usual_price(self, o: Offer, days: int = 90) -> tuple[float, float, int] | None:
        """(usual, lowest, days seen) for one listing: the median and the minimum of its daily lowest prices."""
        if not o.sku:
            return None
        since = (now_utc() - timedelta(days=days)).isoformat()
        prices = sorted(r[0] for r in self.db.execute(
            "SELECT MIN(price) FROM offers WHERE platform=? AND sku=? AND name=? AND fetched_at>=? GROUP BY substr(fetched_at, 1, 10)",
            (o.platform, o.sku, o.name, since)))
        n = len(prices)
        return ((prices[n // 2] + prices[(n - 1) // 2]) / 2, prices[0], n) if n else None

    # Orders you placed: what the plan said and what you really paid.
    def place_order(self, rid: str, shop: str, items: float, planned: float, of: int, alone: float | None) -> None:
        """``alone``: the whole basket at the cheapest single shop that had everything. Keeps a total typed before."""
        self.db.execute("INSERT INTO orders VALUES (?,?,?,?,?,NULL,?,?) ON CONFLICT(rid, shop) DO UPDATE SET "
                        "items=excluded.items, planned=excluded.planned, of=excluded.of, alone=excluded.alone",
                        (rid, shop, now_utc().isoformat(), items, planned, of, alone))
        self.db.commit()

    def drop_order(self, rid: str, shop: str) -> None:
        self.db.execute("DELETE FROM orders WHERE rid=? AND shop=?", (rid, shop))
        self.db.commit()

    def set_paid(self, rid: str, shop: str, paid: float | None) -> bool:
        cur = self.db.execute("UPDATE orders SET paid=? WHERE rid=? AND shop=?", (paid, rid, shop))
        self.db.commit()
        return cur.rowcount > 0

    def orders(self, rid: str | None = None) -> list[dict]:
        cur = self.db.execute("SELECT rid, shop, at, items, planned, paid, of, alone FROM orders "
                              + ("WHERE rid=? " if rid else "") + "ORDER BY at", (rid,) if rid else ())
        return [dict(zip(("rid", "shop", "at", "items", "planned", "paid", "of", "alone"), row)) for row in cur]

    # Notices: what shopper told you (price drops, a shop that stopped working), newest first.
    def add_notice(self, title: str, body: str, url: str) -> None:
        self.db.execute("INSERT INTO notices (at, title, body, url, seen) VALUES (?,?,?,?,0)",
                        (now_utc().isoformat(), title, body, url))
        self.db.execute("DELETE FROM notices WHERE id <= (SELECT MAX(id) FROM notices) - 50")
        self.db.commit()

    def notices(self, limit: int = 8) -> list[tuple[str, str, str, str, int]]:
        return list(self.db.execute("SELECT at, title, body, url, seen FROM notices ORDER BY id DESC LIMIT ?", (limit,)))

    def unseen(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM notices WHERE seen=0").fetchone()[0]

    def see_notices(self) -> None:
        self.db.execute("UPDATE notices SET seen=1")
        self.db.commit()

    # Phones and laptops that turned notifications on.
    def add_device(self, endpoint: str, p256dh: str, auth: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO devices VALUES (?,?,?,?)", (endpoint, p256dh, auth, now_utc().isoformat()))
        self.db.commit()

    def devices(self) -> list[dict]:
        return [dict(zip(("endpoint", "p256dh", "auth"), r)) for r in self.db.execute("SELECT endpoint, p256dh, auth FROM devices")]

    def delete_device(self, endpoint: str) -> None:
        self.db.execute("DELETE FROM devices WHERE endpoint=?", (endpoint,))
        self.db.commit()

    def common_lines(self, limit: int = 12, comparisons: int = 80) -> list[tuple[str, int]]:
        """(line, times) you compare most, from the latest comparisons."""
        from collections import Counter

        rows = self.db.execute("SELECT lines FROM results WHERE lines IS NOT NULL ORDER BY created_at DESC LIMIT ?", (comparisons,))
        seen: Counter = Counter()
        spelled: dict[str, str] = {}
        for (text,) in rows:
            for q in {q.strip() for q, _ in json.loads(text)}:
                spelled.setdefault(q.lower(), q)  # the newest spelling
                seen[q.lower()] += 1
        return [(spelled[k], n) for k, n in seen.most_common(limit)]

    def save_result(self, html: str) -> str:
        rid = secrets.token_urlsafe(6)
        self.db.execute("INSERT INTO results (id, created_at, html) VALUES (?,?,?)", (rid, now_utc().isoformat(), html))
        self.db.commit()
        return rid

    def update_result(self, rid: str, html: str, summary: str | None = None,
                      lines: list[ItemRequest] | None = None) -> None:
        """``lines``: the shopping lines, kept as long as the page so "Buy again" always works."""
        kept = json.dumps([[r.query, r.qty] for r in lines], ensure_ascii=False) if lines is not None else None
        self.db.execute("UPDATE results SET html=?, summary=COALESCE(?, summary), lines=COALESCE(?, lines) WHERE id=?",
                        (html, summary, kept, rid))
        self.db.commit()

    def result_lines(self, rid: str) -> list[ItemRequest]:
        row = self.db.execute("SELECT lines FROM results WHERE id=?", (rid,)).fetchone()
        return [ItemRequest(q, n) for q, n in json.loads(row[0])] if row and row[0] else []

    # Open comparisons, kept for some days so a restart does not close them (see saved.py).
    def save_snapshot(self, rid: str, data: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO snapshots VALUES (?,?,?)", (rid, now_utc().isoformat(), data))
        self.db.commit()

    def has_snapshot(self, rid: str) -> bool:
        return self.db.execute("SELECT 1 FROM snapshots WHERE id=?", (rid,)).fetchone() is not None

    def get_snapshot(self, rid: str) -> str | None:
        row = self.db.execute("SELECT data FROM snapshots WHERE id=?", (rid,)).fetchone()
        return row[0] if row else None

    def prune_snapshots(self, days: int) -> None:
        self.db.execute("DELETE FROM snapshots WHERE at < ?", ((now_utc() - timedelta(days=days)).isoformat(),))
        self.db.commit()

    # Backups
    def backup(self, folder: Path, keep: int = 14) -> Path:
        """A complete copy of the database, one per day; the newest ``keep`` stay. Safe while shopper runs."""
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / f"shopper-{datetime.now():%Y-%m-%d}.sqlite3"
        part = out.with_suffix(".part")  # a crash during the copy must not leave a broken backup under a good name
        part.unlink(missing_ok=True)
        copy_database(self.db, part)
        part.replace(out)
        for old in backups(folder)[keep:]:
            old.unlink()
        return out

    def copy_now(self, folder: Path, name: str, keep: int = 5) -> Path:
        """A copy beside the daily ones, made before something is cleared: "before-clear-20261223-181500.sqlite3"."""
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / f"{name}-{datetime.now():%Y%m%d-%H%M%S}.sqlite3"
        part = out.with_suffix(".part")
        part.unlink(missing_ok=True)
        copy_database(self.db, part)
        part.replace(out)
        for old in sorted(folder.glob(f"{name}-????????-??????.sqlite3"), reverse=True)[keep:]:
            old.unlink()
        return out

    def intact(self) -> bool:
        return self.db.execute("PRAGMA quick_check").fetchone()[0] == "ok"

    def recent_results(self, limit: int = 5) -> list[tuple[str, str, str]]:
        """(id, created_at, summary) of the latest comparisons, newest first."""
        rows = self.db.execute("SELECT id, created_at, COALESCE(summary, '') FROM results WHERE html != '' "
                               "ORDER BY created_at DESC LIMIT ?", (limit,))
        return list(rows)

    def merge_lists_into(self, owner: int) -> None:
        """One household list: older per-chat lists move to ``owner``, in order, after its own."""
        rows = self.db.execute("SELECT query, qty FROM lists ORDER BY chat_id != ?, chat_id, pos", (owner,)).fetchall()
        if not self.db.execute("SELECT 1 FROM lists WHERE chat_id != ? LIMIT 1", (owner,)).fetchone():
            return
        self.db.execute("DELETE FROM lists")
        seen, keep = set(), []
        for q, n in rows:  # the same line from two chats once
            if q.lower() not in seen:
                seen.add(q.lower())
                keep.append((q, n))
        self.db.executemany("INSERT INTO lists VALUES (?,?,?,?)", [(owner, i, q, n) for i, (q, n) in enumerate(keep)])
        self.db.commit()

    def get_result(self, rid: str) -> str | None:
        row = self.db.execute("SELECT html FROM results WHERE id=?", (rid,)).fetchone()
        return row[0] if row else None

    def get_list(self, chat_id: int) -> list[ItemRequest]:
        rows = self.db.execute("SELECT query, qty FROM lists WHERE chat_id=? ORDER BY pos", (chat_id,))
        return [ItemRequest(q, n) for q, n in rows]

    def add_to_list(self, chat_id: int, items: list[ItemRequest]) -> None:
        start = len(self.get_list(chat_id))
        self.db.executemany(
            "INSERT INTO lists VALUES (?,?,?,?)",
            [(chat_id, start + i, it.query, it.qty) for i, it in enumerate(items)],
        )
        self.db.commit()

    def remove_from_list(self, chat_id: int, index: int) -> bool:
        items = self.get_list(chat_id)
        if not 0 <= index < len(items):
            return False
        del items[index]
        self.replace_list(chat_id, items)
        return True

    def replace_list(self, chat_id: int, items: list[ItemRequest]) -> None:
        """Swap the whole list in one transaction: after a crash you have the old list or the new one."""
        with self.db:
            self.db.execute("DELETE FROM lists WHERE chat_id=?", (chat_id,))
            self.db.executemany("INSERT INTO lists VALUES (?,?,?,?)",
                                [(chat_id, i, it.query, it.qty) for i, it in enumerate(items)])

    def clear_list(self, chat_id: int) -> None:
        self.db.execute("DELETE FROM lists WHERE chat_id=?", (chat_id,))
        self.db.commit()

    # Named lists ("Weekly", "Monthly"): kept beside the household list.
    def named_lists(self) -> list[tuple[str, int]]:
        """(name, lines), by name."""
        return list(self.db.execute("SELECT name, COUNT(*) FROM named_lists GROUP BY name ORDER BY name COLLATE NOCASE"))

    def get_named(self, name: str) -> list[ItemRequest]:
        rows = self.db.execute("SELECT query, qty FROM named_lists WHERE name=? ORDER BY pos", (name,))
        return [ItemRequest(q, n) for q, n in rows]

    def save_named(self, name: str, items: list[ItemRequest]) -> None:
        self.db.execute("DELETE FROM named_lists WHERE name=?", (name,))
        self.db.executemany("INSERT INTO named_lists VALUES (?,?,?,?)",
                            [(name, i, it.query, it.qty) for i, it in enumerate(items)])
        self.db.commit()

    def delete_named(self, name: str) -> None:
        self.db.execute("DELETE FROM named_lists WHERE name=?", (name,))
        self.db.commit()

    # A small log for the spec's measures: time to enter a list, quantity changes, orders placed.
    def log(self, kind: str, rid: str = "", detail: str = "") -> None:
        self.db.execute("INSERT INTO events VALUES (?,?,?,?)", (now_utc().isoformat(), kind, rid, detail))
        self.db.commit()

    def events(self, since: str = "") -> list[tuple[str, str, str, str]]:
        return list(self.db.execute("SELECT at, kind, rid, detail FROM events WHERE at >= ? ORDER BY at", (since,)))

    def add_watch(self, chat_id: int, query: str, target: float | None) -> int:
        cur = self.db.execute("INSERT INTO watches (chat_id, query, target) VALUES (?,?,?)", (chat_id, query, target))
        self.db.commit()
        return cur.lastrowid

    def list_watches(self, chat_id: int | None = None) -> list[Watch]:
        sql = "SELECT id, chat_id, query, target, last_price, last_platform, last_url, checked_at FROM watches"
        rows = self.db.execute(sql + (" WHERE chat_id=? ORDER BY id" if chat_id is not None else " ORDER BY id"),
                               (chat_id,) if chat_id is not None else ())
        return [Watch(*r) for r in rows]

    def update_watch(self, watch_id: int, price: float, platform: str, url: str) -> None:
        self.db.execute("UPDATE watches SET last_price=?, last_platform=?, last_url=?, checked_at=? WHERE id=?",
                        (price, platform, url, now_utc().isoformat(), watch_id))
        self.db.commit()

    def delete_watch(self, chat_id: int, watch_id: int) -> bool:
        cur = self.db.execute("DELETE FROM watches WHERE chat_id=? AND id=?", (chat_id, watch_id))
        self.db.commit()
        return cur.rowcount > 0
