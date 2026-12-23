"""The item tree: what an item is, and which brands, types, sizes and packs really exist for it.

  aisle > kind of item > brand > type > size, pack

The trunk (aisles and kinds, English and Arabic names) is written by hand in ``data/kinds.txt``. The branches come from
real listings of Egyptian grocery shops: ``data/catalog.json`` ships with shopper (built by ``scripts/build_catalog.py``;
it holds counts, no product names and no prices), and ``Catalog.learn`` adds what this PC has seen since.

Two jobs:
  ``split``     reads a line: the kind first, then the brand and type that fit that kind. "Crystal" is a brand beside
                oil and a plain word beside glasses.
  ``branches``  the choices that still exist after what is chosen: Juhayna milk offers Juhayna's types and sizes only.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from rapidfuzz import fuzz, process

from .matching import _fold

DATA = Path(__file__).with_name("data")
_WORD = re.compile(r"[a-z0-9]+|[؀-ۿ]+")
_AR = re.compile(r"[؀-ۿ]")
_TAIL = re.compile(r"\s(?:with|in|for|from|w/)\s", re.I)  # "tuna in oil", "shampoo for dry hair": the item comes first
FIRST = 10  # choices a page shows before "more"
TYPO = 84  # how close a misspelt word must be

# Type words in Arabic. The brands' Arabic names come with the catalogue, the kinds' with the trunk.
AR_TYPES = {
    "كامل الدسم": "full cream", "كاملة الدسم": "full cream", "خالي الدسم": "skimmed", "خالى الدسم": "skimmed", "منزوع الدسم": "skimmed",
    "نصف دسم": "half cream", "قليل الدسم": "low fat", "خالي اللاكتوز": "lactose free", "خالي من اللاكتوز": "lactose free",
    "بدون لاكتوز": "lactose free", "بدون سكر": "sugar free", "خالي من السكر": "sugar free", "خالي السكر": "sugar free", "دايت": "diet",
    "لايت": "light", "زيرو": "zero", "بسمتي": "basmati", "ياسمين": "jasmine", "مصري": "egyptian", "ابيض": "white", "بيضاء": "white",
    "بيضا": "white", "بني": "brown", "اسمر": "brown", "احمر": "red", "حمراء": "red", "اخضر": "green", "اسود": "black", "اصفر": "yellow",
    "طازج": "fresh", "طازه": "fresh", "مجمد": "frozen", "مجمده": "frozen", "بلدي": "baladi", "عضوي": "organic", "اورجانيك": "organic",
    "حار": "spicy", "سبايسي": "spicy", "حلو": "sweet", "مملح": "salted", "بدون ملح": "unsalted", "كلاسيك": "classic", "جولد": "gold",
    "غامق": "dark", "فاتح": "light", "محوج": "spiced", "ساده": "plain", "بكر ممتاز": "extra virgin", "طويل الاجل": "long life",
    "فراوله": "strawberry", "شوكولاته": "chocolate", "شوكولاتة": "chocolate", "فانيليا": "vanilla", "موز": "banana", "مانجو": "mango",
    "ليمون": "lemon", "برتقال": "orange", "تفاح": "apple", "كراميل": "caramel", "جبنه": "cheese", "طماطم": "tomato", "نعناع": "mint",
    "مفروم": "minced", "شرائح": "slices", "قطع": "chunks", "مبشور": "shredded", "سائل": "liquid", "بودره": "powder", "جل": "gel",
    "مقشر": "peeled", "اوتوماتيك": "automatic", "كبير": "large", "صغير": "small",
}


def brand_lines(text: str) -> list[tuple[str, list[str]]]:
    """data/brands.txt: name | other spellings and Arabic names."""
    rows = (line.partition("|") for line in text.splitlines() if line.strip() and not line.startswith("#"))
    return [(name.strip(), [x.strip() for x in more.split(",") if x.strip()]) for name, _, more in rows]


def norm(word: str) -> str:
    """One spelling per word: plural and singular agree, and so do the usual Arabic variants."""
    w = _fold(word)
    if _AR.match(w):
        w = w.replace("ة", "ه").replace("ى", "ي").replace("ـ", "")
        return w[2:] if w.startswith("ال") and len(w) > 5 else w
    if len(w) > 3 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith(("oes", "shes", "ches", "xes", "sses")):
        return w[:-2]
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


@lru_cache(maxsize=20000)
def words(text: str) -> tuple[str, ...]:
    return tuple(norm(w) for w in _WORD.findall(_fold(text).replace("'", "").replace("’", "")))


@dataclass
class Kind:
    name: str
    aisle: str
    weak: bool = False  # often only a flavour: any other kind in the line wins
    types: list[str] = field(default_factory=list)
    # (brand, types, size of one, pieces in pack) -> listings
    variants: Counter = field(default_factory=Counter)

    @property
    def listings(self) -> int:
        return sum(self.variants.values())

    def count(self, slot: int) -> Counter:
        c: Counter = Counter()
        for v, n in self.variants.items():
            for x in (v[1] if slot == 1 else (v[slot],)):
                if x:
                    c[x] += n
        return c


@dataclass
class Reading:
    kind: Kind | None = None
    item: str = ""  # the words that name the item, as typed; in English when typed in Arabic
    brand: str = ""
    type: str = ""
    changed: bool = False  # the words are not the typed ones: read from Arabic, or a misspelling put right


@dataclass(frozen=True)
class _Hit:
    start: int
    end: int
    value: object


def _find(index: dict, ws: tuple[str, ...], longest: int, free: list[bool]) -> list[_Hit]:
    """Every phrase of ``index`` in the words, without those inside a longer one."""
    hits = []
    for i in range(len(ws)):
        for j in range(min(len(ws), i + longest), i, -1):
            if all(free[i:j]) and ws[i:j] in index:
                hits.append(_Hit(i, j, index[ws[i:j]]))
                break
    return [h for h in hits if not any(o is not h and o.start <= h.start and h.end <= o.end and o.end - o.start > h.end - h.start
                                       for o in hits)]


class Catalog:
    def __init__(self, trunk: str, makers: str = "", data: dict | None = None):
        self.kinds: dict[str, Kind] = {}
        self._kind_of: dict[tuple, tuple[Kind, str]] = {}  # phrase -> (kind, the item in English)
        self.brands: dict[str, str] = {}  # folded name -> as written
        self._brand_of: dict[tuple, str] = {}
        self._plain: set[str] = set()  # words that also mean something else: a brand only where the kind has it
        self._type_of: dict[tuple, str] = {}
        self._read_trunk(trunk)
        for ar, en in AR_TYPES.items():
            self._type_of[words(ar)] = en
        for rare, usual in (data or {}).get("spelling", {}).items():
            self._type_of[words(rare)] = usual
        for name, others in brand_lines(makers):
            self.add_brand(name, *others)
        for name, *arabic in (data or {}).get("brands", []):
            self.add_brand(name, *arabic)
        for name, d in (data or {}).get("kinds", {}).items():
            k = self.kinds.get(name)
            if not k:
                continue
            k.types = d["types"]
            names = [b[0] for b in data["brands"]]
            for b, ts, size, pieces, n in d["variants"]:
                k.variants[(names[b] if b >= 0 else "", tuple(k.types[t] for t in ts), size, pieces)] += n
        for k in self.kinds.values():
            for t in k.types:
                self._type_of.setdefault(words(t), t)
        self._refresh()

    def _read_trunk(self, trunk: str) -> None:
        aisle = ""
        for line in trunk.splitlines():
            if line.startswith("## "):
                aisle = line[3:].strip()
            elif line.strip() and not line.startswith("#"):
                name, others, arabic = ([p.strip() for p in line.split("|")] + ["", ""])[:3]
                k = Kind(name.lstrip("~"), aisle, name.startswith("~"))
                self.kinds[k.name] = k
                for p in [k.name, *others.split(",")]:
                    if words(p):
                        self._kind_of.setdefault(words(p), (k, p.strip()))
                for p in arabic.split(","):
                    ar, _, en = p.partition("=")
                    if words(ar):
                        self._kind_of.setdefault(words(ar), (k, en.strip() or k.name))

    def add_brand(self, name: str, *arabic: str) -> None:
        self.brands.setdefault(_fold(name), name)
        for p in (name, *arabic):
            if words(p):
                self._brand_of.setdefault(words(p), self.brands[_fold(name)])

    def _refresh(self) -> None:
        """What depends on the counts: which brand belongs to which kinds."""
        self._long = {id(i): max(map(len, i), default=1) for i in (self._kind_of, self._brand_of, self._type_of)}
        self._plain = {w for p in self._kind_of if p not in self._brand_of for w in p} | {w for p in self._type_of for w in p}
        self._brand_kinds: dict[str, Counter] = {}
        for k in self.kinds.values():
            for b, n in k.count(0).items():
                self._brand_kinds.setdefault(b, Counter())[k.name] += n
        self._names: dict[str, list[tuple[str, ...]]] = {}
        for p, (k, _) in self._kind_of.items():
            if not _AR.match(p[0]):
                self._names.setdefault(k.name, []).append(p)
        self._spell = [w for p in self._kind_of for w in p if len(w) > 4 and not _AR.match(w)]

    def _hits(self, index: dict, ws, free) -> list[_Hit]:
        return _find(index, ws, self._long[id(index)], free)

    # ---- reading a line ---------------------------------------------------------------------------------------------
    def _kind_hit(self, ws: tuple[str, ...], head: int) -> _Hit | None:
        """The phrase that names the item: a real item before a flavour, the last one of several ("egg noodles"),
        unless the last one is a type of the first ("chips salt vinegar")."""
        hits = self._hits(self._kind_of, ws, [True] * len(ws))
        hits = [h for h in hits if h.end <= head] or hits
        for wanted in (lambda h: ws[h.start:h.end] not in self._brand_of, lambda h: not h.value[0].weak):
            hits = [h for h in hits if wanted(h)] or hits
        best = max(hits, key=lambda h: (h.end, h.end - h.start), default=None)
        for h in sorted(hits, key=lambda h: h.start):
            if h.start < best.start and (h.value[0] is best.value[0] or
                                         self._described(ws[best.start:best.end], h.value[0]) > self._described(ws[h.start:h.end], best.value[0])):
                return h
        return best

    def _described(self, ws: tuple[str, ...], kind: Kind) -> int:
        """Listings of the kind that these words describe: vinegar is a usual type of chips, chips a stray type of vinegar."""
        return sum(n for t, n in kind.count(1).items() if words(t) == ws)

    def _brand_hit(self, ws, free, kind: Kind | None) -> _Hit | None:
        here = kind.count(0) if kind else {}

        def fits(h: _Hit) -> bool:
            odd = all(w in self._plain or len(w) < 3 or w.isdigit() for w in ws[h.start:h.end])
            return h.value in here if odd and kind else not odd or h.end - h.start == len(ws)
        hits = [h for h in self._hits(self._brand_of, ws, free) if fits(h)]
        # "Nestle Nescafe": the maker and its brand; the one that sells little else tells more
        def focus(b: str) -> float:
            return here.get(b, 0) / max(sum(self._brand_kinds.get(b, {}).values()), 1)
        return max(hits, key=lambda h: (h.value in here, h.end - h.start, focus(h.value), -h.start), default=None)

    def phrases(self, kind: Kind) -> list[tuple[str, ...]]:
        """The kind's English names, as word tuples."""
        return self._names.get(kind.name, [])

    def brands_starting(self, text: str, limit: int = 8) -> list[str]:
        """Brands that begin like the text, the ones sold most here first."""
        low = _fold(text).strip()
        if len(low) < 2:
            return []
        hits = [b for b in self._brand_kinds if _fold(b).startswith(low)]
        return sorted(hits, key=lambda b: -sum(self._brand_kinds[b].values()))[:limit]

    def kinds_of_brand(self, brand: str, limit: int = 8) -> list[str]:
        """What this brand sells here, most listings first."""
        c = self._brand_kinds.get(brand, Counter())
        return [k for k, n in c.most_common(limit) if n >= 0.03 * sum(c.values())]

    def kind_of_brand(self, brand: str) -> Kind | None:
        """"Persil gel" names no item, but most of what Persil sells here is laundry detergent."""
        c = self._brand_kinds.get(brand)
        if not c:
            return None
        (name, n), total = c.most_common(1)[0], sum(c.values())
        return self.kinds[name] if n >= 0.6 * total else None

    def _english(self, ws: tuple[str, ...]) -> str:
        """An Arabic line in the words the shops use; words the tree does not know stay as typed."""
        ws = tuple({"مقاس": "size"}.get(w, w) for w in ws)
        out, i = [], 0
        while i < len(ws):
            for j in range(min(len(ws), i + 5), i, -1):
                part = ws[i:j]
                known = (self._kind_of[part][1] if part in self._kind_of else self._brand_of.get(part) or self._type_of.get(part))
                if known:
                    out.append(known)
                    i = j
                    break
            else:
                out.append(ws[i])
                i += 1
        return " ".join(out)

    def split(self, text: str) -> Reading:
        """A line without its sizes: the kind, the brand and the types it names, and the words left for the item."""
        changed = bool(_AR.search(text))
        if changed:
            text = self._english(words(text))
        raw = re.sub(r"[,;|]", " ", text).split()
        spans, ws = [], []  # spans: for each typed word, its place in ws
        for w in raw:
            got = words(w)
            spans.append((len(ws), len(ws) + len(got)))
            ws += got
        ws = tuple(ws)
        cut = _TAIL.search(text)
        hit = self._kind_hit(ws, len(words(text[:cut.start()])) if cut else len(ws))
        if hit is None:
            hit, fixed = self._misspelt(ws)
            for n, (i, j) in enumerate(spans):
                if hit and j == i + 1 and fixed[i] != ws[i]:
                    raw[n], changed = fixed[i], True
            ws = fixed
        kind = hit.value[0] if hit else None
        free = [not (hit and hit.start <= i < hit.end) for i in range(len(ws))]
        brand = self._brand_hit(ws, free, kind) or self._brand_hit(ws, [True] * len(ws), kind) or self._brand_typo(ws, free, kind)
        # "Nescafe 200g": the brand names the item, so it stays in the item too
        used = {i for i in range(brand.start, brand.end) if free[i]} if brand else set()
        open_ = [f and i not in used for i, f in enumerate(free)]
        if kind is None and brand:
            kind = self.kind_of_brand(brand.value)
        types = self._hits(self._type_of, ws, open_) if kind else []
        # "sunflower oil" is oil, type sunflower; "chocolate milk" stays whole, because plain milk is another kind
        if hit:
            for i in range(hit.start + 1, hit.end):
                rest = self._kind_of.get(ws[i:hit.end])
                if rest and rest[0] is kind and self._described(ws[hit.start:i], kind):
                    types.append(_Hit(hit.start, i, self._type_of[ws[hit.start:i]]))
                    break
        in_type = {i for h in types for i in range(h.start, h.end)}

        def typed(chosen: set[int]) -> list[str]:
            return [w for w, (a, b) in zip(raw, spans) if a < b and all(i in chosen for i in range(a, b))]
        kept = [w for w, (a, b) in zip(raw, spans) if any(i not in used and i not in in_type for i in range(a, b))]
        while len(kept) > 1 and kept[-1].lower() in ("in", "with", "for", "from", "of", "and"):
            kept.pop()
        item = " ".join(kept).strip(" -&") or (" ".join(typed(used)) if used else "") or " ".join(raw)
        return Reading(kind, item, brand.value if brand else "", " ".join(typed(in_type)).lower(), changed)

    def _misspelt(self, ws) -> tuple[_Hit | None, tuple[str, ...]]:
        """"yougurt", "shampo": a word close to a known one. A brand is not a misspelt item."""
        fixed = list(ws)
        for i, w in enumerate(ws):
            if len(w) > 4 and (w,) not in self._brand_of and (w,) not in self._type_of and not _AR.match(w):
                best = process.extractOne(w, self._spell, scorer=fuzz.ratio, score_cutoff=TYPO)
                if best:
                    fixed[i] = best[0]
        hit = self._kind_hit(tuple(fixed), len(fixed)) if tuple(fixed) != tuple(ws) else None
        return hit, tuple(fixed) if hit else ws

    def _brand_typo(self, ws, free, kind: Kind | None) -> _Hit | None:
        """"juhayana milk": close to a brand that sells this kind."""
        if kind is None:
            return None
        names = {words(b)[0]: b for b in kind.count(0) if len(words(b)) == 1 and len(words(b)[0]) > 4}
        for i, w in enumerate(ws):
            if free[i] and len(w) > 4 and w not in self._plain and (w,) not in self._type_of:
                best = process.extractOne(w, list(names), scorer=fuzz.ratio, score_cutoff=TYPO)
                if best:
                    return _Hit(i, i + 1, names[best[0]])
        return None

    @staticmethod
    def _fits(v: tuple, chosen: list, skip: int) -> bool:
        """``skip``: the field whose choices are being listed. Size and pack go together: they are one choice."""
        return ((skip == 0 or not chosen[0] or _fold(v[0]) == chosen[0]) and (skip == 1 or chosen[1] <= set(v[1]))
                and (skip in (2, 3) or not chosen[2] or v[2].lower() == chosen[2]) and (skip in (2, 3) or not chosen[3] or v[3] == chosen[3]))

    # ---- the branches -----------------------------------------------------------------------------------------------
    def branches(self, kind: Kind, brand: str = "", type_: str = "", size: str = "", pieces: int = 1,
                 limit: int = 12) -> dict[str, list[tuple]]:
        """The choices that exist for each open or chosen field, given the others: {"brand": [(name, listings)], ...}."""
        mine = set(words(type_))
        chosen = [_fold(brand) if brand in kind.count(0) else "", {t for t in kind.types if set(words(t)) <= mine}, size.lower(),
                  pieces if pieces > 1 else 0]
        for loosen in (3, 2, 1, 0):  # a combination no shop sells: widen it, the least telling field first
            if any(self._fits(v, chosen, -1) for v in kind.variants):
                break
            chosen[loosen] = set() if loosen == 1 else "" if loosen in (0, 2) else 0

        def fits(v, skip: int) -> bool:
            return self._fits(v, chosen, skip)
        out = {}
        for slot, name in enumerate(("brand", "type", "size", "pieces")):
            c: Counter = Counter()
            for v, n in kind.variants.items():
                if fits(v, slot):
                    for x in (v[1] if slot == 1 else (v[slot],)):
                        if x:
                            c[x] += n
            if slot == 1 and chosen[1]:  # a second type only where both exist on one product
                both = Counter()
                for v, n in kind.variants.items():
                    if fits(v, -1):
                        both.update({x: n for x in v[1]})
                c = Counter({x: n for x, n in c.items() if x in both or x in chosen[1]}) if len(both) > 1 else c
            top = c.most_common(limit)
            seen_twice = [x for x in top if x[1] > 1]
            top = seen_twice if len(seen_twice) > 4 else top  # one odd listing is no choice
            if slot > 1:  # sizes and packs: the usual ones first, each part from small to large
                order = (lambda x: _amount(x[0])) if slot == 2 else (lambda x: x[0])
                top = sorted(top[:FIRST], key=order) + sorted(top[FIRST:], key=order)
            out[name] = top
        return out

    def packs(self, kind: Kind) -> set[int]:
        """Pack counts this kind is sold in, when it is sold by the piece (eggs, diapers, tea bags)."""
        counted = Counter()
        for (_, _, size, pieces), n in kind.variants.items():
            if pieces > 1 and not size:
                counted[pieces] += n
        total = sum(counted.values())
        return set(counted) if total >= 0.4 * max(kind.listings, 1) else set()

    # ---- learning ---------------------------------------------------------------------------------------------------
    def variant(self, title: str) -> tuple[Kind, tuple] | None:
        """A listing name as (kind, (brand, types, size, pieces))."""
        from .entry import size_text
        from .units import parse_size, strip_sizes

        r = self.split(strip_sizes(title))
        if r.kind is None:
            return None
        found = parse_size(title)
        size, pieces = ("", 0) if not found else ("", int(found.amount)) if found.unit == "pcs" else (size_text(found), found.pack)
        mine = words(r.type)
        types = tuple(t for t in r.kind.types if _within(words(t), mine))
        return r.kind, (r.brand, types, size, pieces if pieces > 1 else 0)

    def learn(self, titles) -> int:
        """Add listing names this PC has seen. The new counts replace nothing; they add branches."""
        n = 0
        for t in titles:
            got = self.variant(t)
            if got and (got[1][0] or got[1][2] or got[1][3]):
                got[0].variants[got[1]] += 1
                n += 1
        self._refresh()
        return n


def _within(part: tuple, whole: tuple) -> bool:
    return any(whole[i:i + len(part)] == part for i in range(len(whole) - len(part) + 1))


def _amount(size: str) -> tuple:
    from .units import parse_size
    s = parse_size(size)
    return (s.unit, s.amount) if s else ("", 0)


def _load() -> Catalog:
    path = DATA / "catalog.json"
    return Catalog(*((DATA / f).read_text(encoding="utf-8") for f in ("kinds.txt", "brands.txt")),
                   json.loads(path.read_text(encoding="utf-8")) if path.exists() else None)


_live: list[Catalog] = []  # the tree in use: the shipped one, or the shipped one plus what this PC has seen


def tree() -> Catalog:
    if not _live:
        _live.append(_load())
    return _live[0]


def grow(titles) -> int:
    """Add listing names this PC has seen. Built aside and swapped in, so a page never reads a half-grown tree."""
    new = _load()
    n = new.learn(titles)
    _live[:] = [new]
    read.cache_clear()
    return n


@lru_cache(maxsize=8000)
def read(text: str) -> Reading:
    return tree().split(text)
