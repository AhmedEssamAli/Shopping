"""What shopper learns from your choices, kept in the local SQLite file.

- Picks: for a list line, the product you chose. On a platform where you picked it, that
  exact listing wins outright. Other platforms are matched against the line plus the pack
  and variant words of your choice ("Nescafe classic 200g" + "pouch"), and searched with it.
- Rejects: a listing you mark "not this" never comes back for that line.
- Word feedback: a pack or variant word you turn down twice and never pick (say "sachet")
  blocks exact matches on every line that does not ask for it.

Why memory, not a trained ranking model: retailers train rankers on millions of clicks.
One household makes a few dozen choices a month, too few to train on, but every one of
them is a direct answer, so storing it is exact from the first pick.
"""
from __future__ import annotations

import re
import sqlite3
import zlib
from dataclasses import dataclass, field

from .matching import ACCEPT_SCORE, VARIANT_WORDS, _fold, score, tokens
from .models import ItemRequest, Offer, now_utc
from .units import parse_size

# Words that name a pack type. Two offers that differ only here are different products to
# you (a jar is not a pouch), so they become separate cards, but neither word blocks a match.
FORM_WORDS = {
    "jar", "pouch", "sachet", "sachets", "stick", "sticks", "refill", "tin", "can", "cans",
    "bottle", "bottles", "box", "bag", "carton", "tube", "cup", "cups", "glass", "spray",
}
# Words that name a different kind of the same thing ("basmati" vs "egyptian" rice). They
# split cards, so a short line like "rice 5kg" asks which one, but never block a match.
KIND_WORDS = {
    "basmati", "jasmine", "egyptian", "brown", "parboiled", "sella", "wholegrain", "wholemeal", "multigrain", "decaf",
    "chunks", "shredded", "flakes", "slices", "sliced", "minced", "ground", "whole", "fillet", "fillets",
}
AVOID_AFTER = 2  # rejections of a word, with no pick, before it blocks exact matches

SCHEMA = """
CREATE TABLE IF NOT EXISTS picks (key TEXT, platform TEXT, offer_id TEXT, name TEXT, canonical TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS rejects (key TEXT, platform TEXT, offer_id TEXT, name TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS rules (key TEXT PRIMARY KEY, rule TEXT);
CREATE TABLE IF NOT EXISTS word_feedback (word TEXT PRIMARY KEY, picked INTEGER DEFAULT 0, rejected INTEGER DEFAULT 0);
"""


def request_key(request: ItemRequest) -> str:
    """Same line, same key: "2 Nescafé Classic 200 gm" and "nescafe classic 200g" agree."""
    size = request.size
    return " ".join(sorted(set(tokens(request.query)))) + (f"|{size.label()}" if size else "")


def offer_id(o: Offer) -> str:
    return o.sku or o.name  # Instashop popup items carry no id


def _short_hash(text: str) -> str:
    return f"{zlib.crc32(text.encode()) & 0xFFFFFFFF:08x}"


def offer_key(o: Offer) -> str:
    """Short stable id for one listing, for buttons and forms (Telegram allows 64 bytes)."""
    return _short_hash(f"{o.platform}|{offer_id(o)}")


def attributes(request: ItemRequest, o: Offer) -> tuple[str, frozenset[str], frozenset[str]]:
    """(size, pack words, variant and kind words the line did not ask for): what tells products apart."""
    words = set(tokens(o.name))
    asked = set(tokens(request.query))
    size = o.size.label() if o.size else ""
    return size, frozenset(words & FORM_WORDS), frozenset((words & (VARIANT_WORDS | KIND_WORDS)) - asked)


def known_brand(name: str) -> str:
    """A brand shopper knows in this listing name, or ""."""
    from .entry import BRANDS
    low = _fold(name)
    hit = next((b for b in sorted(BRANDS, key=len, reverse=True) if re.search(rf"(?<!\w){re.escape(_fold(b))}(?!\w)", low)), "")
    return _fold(hit) if hit else ""


def brand_of(name: str) -> str:
    """The brand in a listing name: a known brand, else its first word ("Sunshine Diet Tuna ...")."""
    from .entry import BRANDS
    low = _fold(name)
    known = next((b for b in sorted(BRANDS, key=len, reverse=True) if re.search(rf"(?<!\w){re.escape(_fold(b))}(?!\w)", low)), "")
    if known:
        return _fold(known)
    first = tokens(name)
    return first[0] if first else ""


@dataclass
class ProductCard:
    """One product for a line (one brand, one name, one size and pack), with its listings across shops."""
    size: str
    forms: frozenset[str]
    variants: frozenset[str]
    exact: bool
    offers: list[Offer] = field(default_factory=list)
    brand: str = ""
    brand_known: bool = False  # only a known brand is carried to other shops after a pick

    @property
    def name(self) -> str:
        """The product's name, as the cheapest shop writes it."""
        return self.cheapest().name

    @property
    def label(self) -> str:
        parts = [self.name]
        if self.size and self.size.lower() not in self.name.lower().replace(" ", ""):
            parts.append(self.size)
        return ", ".join(parts)

    @property
    def detail(self) -> str:
        parts = [self.size or "size not stated", " ".join(sorted(self.forms)) or "pack type not stated"]
        if self.variants:
            parts.append(" ".join(sorted(self.variants)))
        return ", ".join(parts)

    @property
    def group(self) -> tuple:
        """Size, pack and variant: what tells products apart beyond the brand."""
        return self.size, self.forms, self.variants

    @property
    def attr_words(self) -> frozenset[str]:
        return self.forms | self.variants

    @property
    def words(self) -> frozenset[str]:
        """Words that carry the choice to other shops: pack, variant and brand."""
        return self.attr_words | ({w for w in tokens(self.brand)} if self.brand and self.brand_known else set())

    @property
    def key(self) -> str:
        """Stable id: the same product gets the same key after cards are re-sorted or searched again."""
        return _short_hash(f"{self.size}|{' '.join(sorted(self.forms))}|{' '.join(sorted(self.variants))}|{self.brand}")

    def cheapest(self) -> Offer:
        return min(self.offers, key=lambda o: o.price)

    def per_platform(self) -> dict[str, Offer]:
        out: dict[str, Offer] = {}
        for o in sorted(self.offers, key=lambda o: o.price):
            out.setdefault(o.platform, o)
        return out


def product_cards(request: ItemRequest, offers: list[Offer], avoid: frozenset[str] = frozenset(),
                  rejected: set[tuple[str, str]] | frozenset = frozenset(), limit: int = 8) -> list[ProductCard]:
    """Group acceptable offers into distinct products, exact ones first, cheapest first.
    Words you avoid still show, as non-exact cards; listings you rejected do not show."""
    cards: dict[tuple, ProductCard] = {}
    for o in offers:
        if (o.platform, offer_id(o)) in rejected:
            continue
        m = score(request, o, avoid)
        if not o.in_stock or m.score < ACCEPT_SCORE:
            continue
        size, forms, variants = attributes(request, o)
        brand = brand_of(o.name)
        # One card per product: one brand, size, pack and variant. Shops word the same
        # product differently ("Instant Coffee", "Pure Soluble Coffee"); those stay one card.
        card = cards.setdefault((size, forms, variants, brand),
                                ProductCard(size, forms, variants, m.exact, brand=brand, brand_known=bool(known_brand(o.name))))
        card.exact = card.exact or m.exact
        card.offers.append(o)
    want = request.size
    def sensible(c: ProductCard) -> bool:  # an 18 g sachet is no answer to "200g"
        s = c.offers[0].size
        return c.exact or not (want and s and s.unit == want.unit and not 0.2 <= s.total / want.total <= 5)
    return sorted((c for c in cards.values() if sensible(c)), key=lambda c: (not c.exact, c.cheapest().price))[:limit]


@dataclass
class Recall:
    """Everything remembered for one line."""
    pins: dict[str, str]  # platform -> offer_id
    canonical: str | None  # the line plus the chosen pack/variant words
    rejected: set[tuple[str, str]]
    avoid: frozenset[str]
    rule: str = "ask"  # what may replace this product (see rules.py)
    own_rule: bool = False  # the rule was set for this item, not for every item
    brand: str = ""  # of the product you chose


class Memory:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.db.executescript(SCHEMA)
        try:  # added after the first release: the line as you typed it
            self.db.execute("ALTER TABLE picks ADD COLUMN query TEXT")
        except sqlite3.OperationalError:
            pass

    def recall(self, request: ItemRequest) -> Recall:
        key = request_key(request)
        rows = self.db.execute("SELECT platform, offer_id, canonical, name FROM picks WHERE key=? ORDER BY at", (key,)).fetchall()
        rejected = {(p, i) for p, i in self.db.execute("SELECT platform, offer_id FROM rejects WHERE key=?", (key,))}
        canonical, name = rows[-1][2:] if rows else (None, "")
        size = parse_size(name) if canonical and not parse_size(canonical) else None
        if size:  # a line without a size, chosen before the size was kept: your 1L must not become 200 ml elsewhere
            canonical += f" {size.label()}"
        own = self.rule_of(request)
        return Recall({p: i for p, i, _, _ in rows}, canonical, rejected, self.avoid_words(),
                      own or self.default_rule(), bool(own), brand_of(name) if name else "")

    # Replacement rules: one per item, and one for every item without its own (key "").
    def rule_of(self, request: ItemRequest) -> str:
        row = self.db.execute("SELECT rule FROM rules WHERE key=?", (request_key(request),)).fetchone()
        return row[0] if row else ""

    def default_rule(self) -> str:
        row = self.db.execute("SELECT rule FROM rules WHERE key=''").fetchone()
        return row[0] if row else "ask"

    def set_rule(self, request: ItemRequest | None, rule: str) -> bool:
        """``request`` None: the rule for every item. ``rule`` "": this item follows that rule again."""
        from .rules import RULES
        key = request_key(request) if request else ""
        if rule not in RULES and not (rule == "" and request):
            return False
        if rule:
            self.db.execute("INSERT OR REPLACE INTO rules VALUES (?,?)", (key, rule))
        else:
            self.db.execute("DELETE FROM rules WHERE key=?", (key,))
        self.db.commit()
        return True

    def avoid_words(self) -> frozenset[str]:
        rows = self.db.execute("SELECT word FROM word_feedback WHERE picked=0 AND rejected>=?", (AVOID_AFTER,))
        return frozenset(w for (w,) in rows)

    def pick(self, request: ItemRequest, chosen: ProductCard, shown: list[ProductCard]) -> None:
        """Remember the chosen card; the exact cards you passed over teach which words you avoid."""
        key, at = request_key(request), now_utc().isoformat()
        canonical = " ".join([request.query, *sorted(chosen.words)] + ([chosen.size] if chosen.size and not request.size else []))
        self.db.execute("DELETE FROM picks WHERE key=?", (key,))
        self.db.executemany("INSERT INTO picks (key, platform, offer_id, name, canonical, at, query) VALUES (?,?,?,?,?,?,?)",
                            [(key, p, offer_id(o), o.name, canonical, at, request.query)
                             for p, o in chosen.per_platform().items()])
        # Only pack and variant words teach "avoid": passing over a brand once is no reason to block it.
        passed = {w for c in shown if c is not chosen and c.exact for w in c.attr_words} - chosen.attr_words
        self._words(chosen.attr_words, "picked")
        self._words(passed, "rejected")
        self.db.commit()

    def reject(self, request: ItemRequest, o: Offer) -> None:
        key = request_key(request)
        self.db.execute("INSERT INTO rejects VALUES (?,?,?,?,?)", (key, o.platform, offer_id(o), o.name, now_utc().isoformat()))
        self.db.execute("DELETE FROM picks WHERE key=? AND platform=? AND offer_id=?", (key, o.platform, offer_id(o)))
        self.db.commit()

    def forget(self, request: ItemRequest) -> None:
        """Undo the pick for a line (rejects stay), so the cards show again."""
        self.db.execute("DELETE FROM picks WHERE key=?", (request_key(request),))
        self.db.commit()

    def chosen_lines(self, limit: int = 12) -> list[tuple[str, str]]:
        """(line as typed, chosen product words) for lines you chose a product for, newest first."""
        rows = self.db.execute("SELECT query, canonical, MAX(at) AS last FROM picks WHERE query IS NOT NULL "
                               "GROUP BY key ORDER BY last DESC LIMIT ?", (limit,))
        return [(q, c[len(q):].strip()) for q, c, _ in rows]

    def learned(self) -> dict[str, int]:
        """Counts for the page footer: what shopper knows so far."""
        n = lambda sql: self.db.execute(sql).fetchone()[0]
        return {"lines": n("SELECT COUNT(DISTINCT key) FROM picks"), "rejects": n("SELECT COUNT(*) FROM rejects"),
                "avoid": len(self.avoid_words())}

    def _words(self, words: set[str] | frozenset[str], column: str) -> None:
        for w in words:
            self.db.execute(f"INSERT INTO word_feedback (word, {column}) VALUES (?, 1) "
                            f"ON CONFLICT(word) DO UPDATE SET {column} = {column} + 1", (w,))
