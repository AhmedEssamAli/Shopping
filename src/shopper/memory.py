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

- Group answers: "any Juhayna full cream 1L". No listing is fixed; the cheapest one that fits wins.
- Second choice: used at a shop only where your own product is missing.
- An answer also counts for a line that says the same thing in other words ("30 eggs", "eggs 30 pcs").
- Everything can be forgotten, one item or all of it, and brought back (``forget_all``, ``undo``).
"""
from __future__ import annotations

import json
import sqlite3
import zlib
from dataclasses import dataclass, field
from datetime import datetime
from functools import lru_cache

from .catalog import read, tree, words
from .entry import entry_of
from .matching import ACCEPT_SCORE, VARIANT_WORDS, _fold, _same_size, score, one_grade, tokens
from .models import ItemRequest, Offer, now_utc
from .units import parse_size, strip_sizes

# Words that name a pack type. Two offers that differ only here are different products to
# you (a jar is not a pouch), so they become separate cards, but neither word blocks a match.
FORM_WORDS = {
    "jar", "pouch", "sachet", "sachets", "stick", "sticks", "refill", "tin", "can", "cans",
    "bottle", "bottles", "box", "bag", "carton", "tube", "cup", "cups", "glass", "spray",
}
# Words that name a different kind of the same thing ("basmati" vs "egyptian" rice). They
# split cards, so a short line like "rice 5kg" asks which one, but never block a match.
KIND_WORDS = {
    "basmati", "jasmine", "egyptian", "brown", "parboiled", "sella", "wholegrain", "wholemeal", "multigrain",
    "chunks", "shredded", "flakes", "slices", "sliced", "minced", "ground", "whole", "fillet", "fillets",
}
# One spelling per word: "fillets" and "fillet" are no reason to ask.
SPELLINGS = {"sachets": "sachet", "sticks": "stick", "cans": "can", "bottles": "bottle", "cups": "cup", "fillets": "fillet",
             "sliced": "slices"}
SHOWN = 8  # the cards that decide whether to ask, and the ones Telegram lists
CARDS = 24  # the cards on the page, where buttons narrow them
OLD_DAYS = 180  # after this, shopper checks that a choice is still right
PRICE_JUMP = 1.25  # the same when your product costs this much more than when you chose it
AVOID_AFTER = 2  # rejections of a word, with no pick, before it blocks exact matches

SCHEMA = """
CREATE TABLE IF NOT EXISTS picks (key TEXT, platform TEXT, offer_id TEXT, name TEXT, canonical TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS seconds (key TEXT, platform TEXT, offer_id TEXT, name TEXT, canonical TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS rejects (key TEXT, platform TEXT, offer_id TEXT, name TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS rules (key TEXT PRIMARY KEY, rule TEXT);
CREATE TABLE IF NOT EXISTS word_feedback (word TEXT PRIMARY KEY, picked INTEGER DEFAULT 0, rejected INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS forgotten (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, what TEXT, data TEXT);
"""
ADDED = {"picks": ("query TEXT", "image TEXT", "url TEXT", "price REAL"),  # columns added after the first release
         "seconds": ("query TEXT", "image TEXT", "url TEXT", "price REAL"), "rejects": ("query TEXT",), "rules": ("query TEXT",)}
UNDO_KEPT = 20


def request_key(request: ItemRequest) -> str:
    """Same line, same key: "2 Nescafé Classic 200 gm" and "nescafe classic 200g" agree."""
    size = request.size
    return " ".join(sorted(set(tokens(request.query)))) + (f"|{size.label()}" if size else "")


@lru_cache(maxsize=4000)
def meaning(query: str) -> tuple | None:
    """What a line asks for, in any wording: "30 eggs" and "eggs 30 pcs" agree. None when the item is not in the tree."""
    e = entry_of(ItemRequest(query))
    kind = read(e.phrase()).kind
    return (kind.name, words(e.item), e.brand.lower(), tuple(sorted(words(e.type))), e.size.lower(), e.pieces) if kind else None


def offer_id(o: Offer) -> str:
    return o.sku or o.name  # Instashop popup items carry no id


def _short_hash(text: str) -> str:
    return f"{zlib.crc32(text.encode()) & 0xFFFFFFFF:08x}"


def offer_key(o: Offer) -> str:
    """Short stable id for one listing, for buttons and forms (Telegram allows 64 bytes)."""
    return _short_hash(f"{o.platform}|{offer_id(o)}")


def attributes(request: ItemRequest, o: Offer) -> tuple[str, frozenset[str], frozenset[str]]:
    """(size, pack words, variant and kind words the line did not ask for): what tells products apart."""
    base = lambda text: {SPELLINGS.get(w, w) for w in one_grade(tokens(text))}  # noqa: E731
    has, asked = base(o.name), base(request.query)
    if "rice" not in has:
        has.discard("egyptian")  # a kind of rice; on sugar or salt it only names the country
    size = o.size.label() if o.size else ""
    return size, frozenset(has & FORM_WORDS), frozenset((has & (VARIANT_WORDS | KIND_WORDS)) - asked)


def known_brand(name: str) -> str:
    """A brand of the item tree in this listing name, or ""."""
    return _fold(read(strip_sizes(name)).brand)


def brand_of(name: str) -> str:
    """The brand in a listing name: a known brand, else its first word ("Sunshine Diet Tuna ...")."""
    first = tokens(name)
    return known_brand(name) or (first[0] if first else "")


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
    def facets(self) -> dict[str, frozenset[str]]:
        """What the narrowing buttons can ask for: brand, type, pack type and size, named as in the item tree."""
        found = tree().variant(self.name)
        kinds = set(found[1][1]) if found else set()
        if "fullcream" in one_grade(tokens(self.name)):
            kinds.add("full cream")
        told = {w for t in kinds for w in words(t)}
        return {"brand": frozenset({read(strip_sizes(self.name)).brand} - {""}) if self.brand_known else frozenset(),
                "type": frozenset(kinds | {w for w in self.variants if not set(words(w)) <= told}),
                "pack": self.forms, "size": frozenset({self.size} - {""})}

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
                  rejected: set[tuple[str, str]] | frozenset = frozenset(), limit: int = CARDS) -> list[ProductCard]:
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


def differences(cards: list[ProductCard]) -> dict[str, list[str]]:
    """What really tells these products apart, by field. Something one shop leaves out ("jar" or nothing said) is not a
    difference, and neither are 105 g and 106 g."""
    out: dict[str, list[str]] = {}
    sizes: list[Offer] = []
    for c in cards:
        o = c.offers[0]
        if o.size and not any(_same_size(o.size, x.size) for x in sizes):
            sizes.append(o)
    if len(sizes) > 1:
        out["size"] = [o.size.label() for o in sorted(sizes, key=lambda o: (o.size.unit, o.size.total))]
    packs = {c.forms for c in cards if c.forms}
    if any(not a & b for a in packs for b in packs):
        out["pack"] = sorted({" ".join(sorted(p)) for p in packs})
    kinds = {c.variants for c in cards}
    if len(kinds) > 1:
        out["type"] = sorted({" ".join(sorted(k)) for k in kinds if k}) + (["plain"] if frozenset() in kinds else [])
    return out


def fits(card: ProductCard, wanted: dict[str, str]) -> bool:
    """The card has every value you narrowed to."""
    has = card.facets
    return all(v in has[k] for k, v in wanted.items())


def second_cards(request: ItemRequest, recall: Recall, offers: list[Offer]) -> list[ProductCard]:
    """Products that can stand in for yours: the same item in any brand, without the one you chose."""
    e = entry_of(request)
    if e.brand and e.brand.lower() not in e.item.lower():
        e.brand = ""
    mine = set(recall.pins.items())
    cards = product_cards(e.request(), offers, recall.avoid, recall.rejected)
    return [c for c in cards if not any((o.platform, offer_id(o)) in mine for o in c.offers)]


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
    at: str = ""  # when you chose it
    prices: dict[str, float] = field(default_factory=dict)  # platform -> what it cost then
    second: dict[str, str] = field(default_factory=dict)  # your second choice: platform -> offer_id
    second_line: str = ""  # the line that finds it at other shops
    second_name: str = ""

    @property
    def group(self) -> bool:
        """You answered "any of these": a description, not one listing."""
        return "" in self.pins

    def doubt(self, offer: Offer | None, now: datetime | None = None) -> str:
        """Why a choice may no longer be right: it is old, or it costs much more than when you made it."""
        if not self.at:
            return ""
        months = ((now or now_utc()) - datetime.fromisoformat(self.at)).days // 30
        if months * 30 >= OLD_DAYS:
            return f"You chose this {months} months ago."
        then = self.prices.get(offer.platform) if offer and self.pins.get(offer.platform) == offer_id(offer) else None
        if then and offer.price >= PRICE_JUMP * then:
            return f"It cost {then:,.2f} when you chose it. Now it is {offer.price:,.2f}, {100 * (offer.price / then - 1):.0f}% more."
        return ""


def _line(request: ItemRequest, more: list[str], size: str) -> str:
    """The line plus what you chose, as the text other shops are matched against."""
    want, text = request.size, request.query
    if size and want and parse_size(size) and not _same_size(parse_size(size), want):
        text, want = strip_sizes(text), None  # you chose another size than the line says
    have = set(tokens(text))
    return " ".join([text, *[w for w in dict.fromkeys(more) if w.lower() not in have], *([size] if size and not want else [])])


class Memory:
    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.db.executescript(SCHEMA)
        for table, columns in ADDED.items():
            for column in columns:
                try:
                    self.db.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
                except sqlite3.OperationalError:
                    pass

    # ---- reading ----
    def _keys(self, request: ItemRequest) -> list[str]:
        """The line's own key, then the keys of remembered lines that say the same thing in other words."""
        own, same = request_key(request), meaning(request.query)
        if same is None:
            return [own]
        known = self.db.execute("SELECT key, query FROM picks UNION SELECT key, query FROM seconds UNION SELECT key, query FROM rejects "
                                "UNION SELECT key, query FROM rules").fetchall()
        return list(dict.fromkeys([own] + [k for k, q in known if q and k != own and meaning(q) == same]))

    def _latest(self, table: str, keys: list[str]) -> list[tuple]:
        """The newest choice under any of these keys: (platform, offer_id, canonical, name, at, price) per shop."""
        rows = [self.db.execute(f"SELECT platform, offer_id, canonical, name, at, price FROM {table} WHERE key=?", (k,)).fetchall() for k in keys]
        return max((r for r in rows if r), key=lambda r: max(x[4] or "" for x in r), default=[])

    def recall(self, request: ItemRequest) -> Recall:
        keys = self._keys(request)
        rows, second = self._latest("picks", keys), self._latest("seconds", keys)
        marks = ",".join("?" * len(keys))
        rejected = {(p, i) for p, i in self.db.execute(f"SELECT platform, offer_id FROM rejects WHERE key IN ({marks})", keys)}
        canonical, name = rows[-1][2:4] if rows else (None, "")
        group = any(not r[0] for r in rows)
        size = parse_size(name) if canonical and not group and not parse_size(canonical) else None
        if size:  # a line without a size, chosen before the size was kept: your 1L must not become 200 ml elsewhere
            canonical += f" {size.label()}"
        own = self.rule_of(request)
        return Recall({r[0]: r[1] for r in rows}, canonical, rejected, self.avoid_words(),
                      own or self.default_rule(), bool(own), known_brand(canonical) if group else brand_of(name) if name else "",
                      rows[0][4] or "" if rows else "", {r[0]: r[5] for r in rows if r[5]},
                      {r[0]: r[1] for r in second}, second[0][2] if second else "", second[0][3] if second else "")

    # Replacement rules: one per item, and one for every item without its own (key "").
    def rule_of(self, request: ItemRequest) -> str:
        for key in self._keys(request):
            row = self.db.execute("SELECT rule FROM rules WHERE key=?", (key,)).fetchone()
            if row:
                return row[0]
        return ""

    def default_rule(self) -> str:
        row = self.db.execute("SELECT rule FROM rules WHERE key=''").fetchone()
        return row[0] if row else "ask"

    def set_rule(self, request: ItemRequest | None, rule: str) -> bool:
        """``request`` None: the rule for every item. ``rule`` "": this item follows that rule again."""
        from .rules import RULES
        if rule not in RULES and not (rule == "" and request):
            return False
        with self.db:
            for key in self._keys(request) if request else [""]:
                self.db.execute("DELETE FROM rules WHERE key=?", (key,))
            if rule:
                self.db.execute("INSERT INTO rules (key, rule, query) VALUES (?,?,?)",
                                (request_key(request) if request else "", rule, request.query if request else None))
        return True

    def avoid_words(self) -> frozenset[str]:
        rows = {w for (w,) in self.db.execute("SELECT word FROM word_feedback WHERE picked=0 AND rejected>=?", (AVOID_AFTER,))}
        return frozenset(rows | {w for w, base in SPELLINGS.items() if base in rows})

    # ---- your answers ----
    def _remember(self, table: str, request: ItemRequest, canonical: str, rows: list[tuple[str, str, str, str, str, float | None]]) -> None:
        """Replaces the choice of this line. ``rows``: platform, offer_id, name, image, url, price."""
        at = now_utc().isoformat()
        for key in self._keys(request):
            self.db.execute(f"DELETE FROM {table} WHERE key=?", (key,))
        self.db.executemany(f"INSERT INTO {table} (key, platform, offer_id, name, image, url, price, canonical, at, query) "
                            "VALUES (?,?,?,?,?,?,?,?,?,?)", [(request_key(request), *r, canonical, at, request.query) for r in rows])

    def pick(self, request: ItemRequest, chosen: ProductCard, shown: list[ProductCard]) -> None:
        """Remember the chosen card; the exact cards you passed over teach which words you avoid."""
        canonical = " ".join([request.query, *sorted(chosen.words)] + ([chosen.size] if chosen.size and not request.size else []))
        with self.db:
            self._remember("picks", request, canonical, _rows(chosen))
            for p, o in chosen.per_platform().items():  # the same product cannot be both
                self.db.execute("DELETE FROM seconds WHERE key=? AND platform=? AND offer_id=?", (request_key(request), p, offer_id(o)))
            self._teach([chosen], shown)

    def pick_group(self, request: ItemRequest, wanted: dict[str, str], cards: list[ProductCard], shown: list[ProductCard]) -> bool:
        """Remember "any of these": ``cards`` are the products left after narrowing to ``wanted``. False when no listing
        would count as that description."""
        shared = frozenset.intersection(*(c.attr_words for c in cards))
        more = [w for k in ("brand", "type", "pack") for w in wanted.get(k, "").split()] + sorted(shared)
        line = ItemRequest(_line(request, more, wanted.get("size", "")))
        if not any(score(line, o).exact for c in cards for o in c.offers):
            return False
        name = " ".join(wanted[k] for k in ("brand", "type", "pack", "size") if wanted.get(k))
        best = min(cards, key=lambda c: c.cheapest().price).cheapest()
        with self.db:
            self._remember("picks", request, line.query, [("", "", name, best.image, "", None)])
            self._teach(cards, shown)
        return True

    def pick_second(self, request: ItemRequest, chosen: ProductCard) -> None:
        """Used where your own product is missing. It says nothing about words you avoid."""
        e = entry_of(request)
        if e.brand and chosen.brand and known_brand(e.brand) != chosen.brand and e.brand.lower() not in e.item.lower():
            e.brand = ""  # another brand than the line's
        with self.db:
            self._remember("seconds", request, _line(e.request(), sorted(chosen.words), chosen.size), _rows(chosen))

    def drop_second(self, request: ItemRequest) -> None:
        self._delete("seconds", request)

    def keep(self, request: ItemRequest, offers: list[Offer]) -> None:
        """"Still right": the choice counts from today, at today's prices."""
        with self.db:
            for key in self._keys(request):
                self.db.execute("UPDATE picks SET at=? WHERE key=?", (now_utc().isoformat(), key))
                for o in offers:
                    self.db.execute("UPDATE picks SET price=? WHERE key=? AND platform=? AND offer_id=?", (o.price, key, o.platform, offer_id(o)))

    def reject(self, request: ItemRequest, o: Offer) -> None:
        with self.db:
            self.db.execute("INSERT INTO rejects (key, platform, offer_id, name, at, query) VALUES (?,?,?,?,?,?)",
                            (request_key(request), o.platform, offer_id(o), o.name, now_utc().isoformat(), request.query))
            for key in self._keys(request):
                for table in ("picks", "seconds"):
                    self.db.execute(f"DELETE FROM {table} WHERE key=? AND platform=? AND offer_id=?", (key, o.platform, offer_id(o)))

    def forget(self, request: ItemRequest) -> None:
        """Undo the pick for a line (rejects stay), so the cards show again."""
        self._delete("picks", request)

    def _delete(self, table: str, request: ItemRequest) -> None:
        with self.db:
            for key in self._keys(request):
                self.db.execute(f"DELETE FROM {table} WHERE key=?", (key,))

    def chosen_lines(self, limit: int = 12) -> list[tuple[str, str]]:
        """(line as typed, chosen product words) for lines you chose a product for, newest first."""
        rows = self.db.execute("SELECT query, canonical, MAX(at) AS last FROM picks WHERE query IS NOT NULL "
                               "GROUP BY key ORDER BY last DESC LIMIT ?", (limit,))
        return [(q, " ".join(w for w in c.split() if w not in q.split())) for q, c, _ in rows]

    def learned(self) -> dict[str, int]:
        """Counts for the page footer: what shopper knows so far."""
        n = lambda sql: self.db.execute(sql).fetchone()[0]  # noqa: E731
        return {"lines": n("SELECT COUNT(DISTINCT key) FROM picks"), "rejects": n("SELECT COUNT(*) FROM rejects"),
                "avoid": len(self.avoided())}

    def _teach(self, chosen: list[ProductCard], shown: list[ProductCard]) -> None:
        """Only pack and variant words teach "avoid": passing over a brand once is no reason to block it."""
        kept = frozenset().union(*(c.attr_words for c in chosen))
        passed = {w for c in shown if c not in chosen and c.exact for w in c.attr_words} - kept
        for some, column in ((kept, "picked"), (passed, "rejected")):
            for w in some:
                self.db.execute(f"INSERT INTO word_feedback (word, {column}) VALUES (?, 1) "
                                f"ON CONFLICT(word) DO UPDATE SET {column} = {column} + 1", (w,))

    # ---- what shopper remembers, and forgetting it ----
    def avoided(self) -> list[str]:
        """The words themselves, once each, for the page."""
        return sorted(w for (w,) in self.db.execute("SELECT word FROM word_feedback WHERE picked=0 AND rejected>=?", (AVOID_AFTER,)))

    def everything(self) -> list[dict]:
        """One entry per line with an answer, newest first."""
        out: dict[str, dict] = {}

        def entry(key: str, query: str | None, at: str | None) -> dict:
            e = out.setdefault(key, {"key": key, "line": "", "at": "", "picks": [], "seconds": [], "rejects": [], "any": False})
            e["line"] = e["line"] or query or key.partition("|")[0]
            e["at"] = max(e["at"], at or "")
            return e
        for table in ("picks", "seconds"):
            for key, query, at, *rest in self.db.execute(f"SELECT key, query, at, platform, offer_id, name, image, url, price FROM {table} ORDER BY price"):
                entry(key, query, at)[table].append(dict(zip(("shop", "id", "name", "image", "url", "price"), rest)))
        for key, query, at, shop, oid, name in self.db.execute("SELECT key, query, at, platform, offer_id, name FROM rejects ORDER BY at"):
            entry(key, query, at)["rejects"].append({"shop": shop, "id": oid, "name": name})
        for key, query in self.db.execute("SELECT key, query FROM rules WHERE rule='any' AND key != ''"):
            entry(key, query, "")["any"] = True
        return sorted(out.values(), key=lambda e: e["at"], reverse=True)

    def _drop(self, what: str, parts: list[tuple[str, str, tuple]]) -> int:
        """Delete rows, but keep a copy for ``undo``. ``parts``: table, condition, values. One transaction."""
        kept: dict[str, dict] = {}
        with self.db:
            for table, where, values in parts:
                cur = self.db.execute(f"SELECT * FROM {table} WHERE {where}", values)
                rows = [list(r) for r in cur]
                if rows:
                    kept[table] = {"columns": [c[0] for c in cur.description], "rows": rows}
                    self.db.execute(f"DELETE FROM {table} WHERE {where}", values)
            if kept:
                self.db.execute("INSERT INTO forgotten (at, what, data) VALUES (?,?,?)",
                                (now_utc().isoformat(), what, json.dumps(kept, ensure_ascii=False)))
                self.db.execute("DELETE FROM forgotten WHERE id <= (SELECT MAX(id) FROM forgotten) - ?", (UNDO_KEPT,))
        return sum(len(k["rows"]) for k in kept.values())

    def forget_item(self, key: str) -> bool:
        """The product, the second choice, "not this" and "any of these is fine" of one line."""
        line = next((e["line"] for e in self.everything() if e["key"] == key), key)
        return self._drop(line, [(t, "key=?", (key,)) for t in ("picks", "seconds", "rejects")]
                          + [("rules", "key=? AND key != '' AND rule='any'", (key,))]) > 0

    def allow(self, key: str, shop: str, oid: str) -> bool:
        """Take back one "not this"."""
        return self._drop("one rejected product", [("rejects", "key=? AND platform=? AND offer_id=?", (key, shop, oid))]) > 0

    def allow_word(self, word: str) -> bool:
        return self._drop(f"the avoided word {word}", [("word_feedback", "word=?", (word,))]) > 0

    def forget_all(self, learner=None) -> int:
        """Every answer; with ``learner`` also the avoided words and the trained model. The other replacement rules are
        settings, so they stay."""
        parts = [(t, "1", ()) for t in ("picks", "seconds", "rejects")] + [("rules", "key != '' AND rule='any'", ())]
        if learner:
            parts += [("word_feedback", "1", ()), ("examples", "1", ()), ("model", "1", ())]
        n = self._drop("all choices and everything learned" if learner else "all choices", parts)
        if learner:
            learner.reload()
        return n

    def last_forgotten(self) -> tuple[int, str, str] | None:
        """(id, when, what) of the last thing forgotten, for the Undo button."""
        return self.db.execute("SELECT id, at, what FROM forgotten ORDER BY id DESC LIMIT 1").fetchone()

    def undo(self, number: int, learner=None) -> bool:
        """Bring back what was forgotten last. An answer you gave since then wins over the old one. ``number``: from
        ``last_forgotten``, so a double tap brings back one thing only."""
        row = self.db.execute("SELECT id, data FROM forgotten ORDER BY id DESC LIMIT 1").fetchone()
        if not row or row[0] != number:
            return False
        parts, newer = json.loads(row[1]), []
        with self.db:
            for table, kept in parts.items():
                rows = [dict(zip(kept["columns"], r)) for r in kept["rows"]]
                if table in ("picks", "seconds", "rules"):
                    now = {k for (k,) in self.db.execute(f"SELECT key FROM {table}")}
                    rows = [r for r in rows if r["key"] not in now]
                elif table == "rejects":
                    now = set(self.db.execute("SELECT key, platform, offer_id FROM rejects"))
                    rows = [r for r in rows if (r["key"], r["platform"], r["offer_id"]) not in now]
                elif table == "word_feedback":
                    for r in rows:
                        self.db.execute("INSERT INTO word_feedback (word, picked, rejected) VALUES (:word, :picked, :rejected) ON CONFLICT(word) "
                                        "DO UPDATE SET picked=picked+excluded.picked, rejected=rejected+excluded.rejected", r)
                    continue
                elif table == "model":
                    newer = self.db.execute("SELECT features, label FROM examples ORDER BY rowid").fetchall()
                    self.db.execute("DELETE FROM model")
                for r in rows:
                    self.db.execute(f"INSERT INTO {table} ({', '.join(r)}) VALUES ({', '.join('?' * len(r))})", tuple(r.values()))
            self.db.execute("DELETE FROM forgotten WHERE id=?", (number,))
        if learner and "model" in parts:
            learner.reload(newer if "examples" not in parts else newer[:len(newer) - len(parts["examples"]["rows"])])
        return True


def _rows(card: ProductCard) -> list[tuple]:
    return [(p, offer_id(o), o.name, o.image, o.url, o.price) for p, o in card.per_platform().items()]
