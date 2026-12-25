"""The item entry: what one line of your list means, field by field.

An item has six fields. Only the item is required.

  item     what it is                      milk, rice, eggs, instant coffee
  brand    the maker, if it matters        Juhayna, Al Doha, Nescafe
  type     variant, flavour or grade       skimmed, full cream, basmati, classic
  size     one piece                       1L, 200ml, 500g, 5kg
  pieces   pieces in one pack              6 (a 6-pack of 1L), 30 (a tray of eggs)
  qty      how many packs to buy           2

The fields are joined into the search phrase "Juhayna skimmed milk 6x1L", and read back
from any phrase, so a typed line, a pasted list, the item form and the Telegram steps all
mean the same thing. Which words are the brand and the type comes from the item tree
(catalog.py). What you leave out is open: no brand means any brand. What you give
is required: a brand, a type or a size you name must be on the product for an exact match.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .catalog import read, tree
from .models import ItemRequest
from .units import Size, _SINGLE, parse_size, strip_sizes

_COUNT_WORDS = {"pcs", "pc", "piece", "pieces", "قطعة", "قطع"}
_AR_HALF = (("نص كيلو", "500g"), ("نصف كيلو", "500g"), ("ربع كيلو", "250g"), ("نص لتر", "500ml"), ("نصف لتر", "500ml"))


@dataclass
class Entry:
    item: str
    brand: str = ""
    type: str = ""
    size: str = ""
    pieces: int = 1
    qty: int = 1

    def phrase(self) -> str:
        """The search phrase: brand, type, item, then pieces x size."""
        words = [self.brand] if self.brand and self.brand.lower() not in self.item.lower() else []
        if self.type and self.type.lower() not in self.item.lower():
            words.append(self.type)
        words.append(self.item)
        if self.pieces > 1:
            words.append(f"{self.pieces}x{self.size}" if self.size else f"{self.pieces} pcs")
        elif self.size:
            words.append(self.size)
        return " ".join(w for w in words if w)

    def request(self) -> ItemRequest:
        return ItemRequest(self.phrase(), max(self.qty, 1))

    def summary(self) -> str:
        """One line for chat: "brand Juhayna · type skimmed · size 1L · pack of 6"; open fields read "any"."""
        parts = [f"brand {self.brand or 'any'}", f"type {self.type or 'any'}", f"size {self.size or 'any'}"]
        if self.pieces > 1:
            parts.append(f"pack of {self.pieces}")
        return " · ".join(parts)

    def fields(self) -> list[tuple[str, str]]:
        """What shopper understood, for display: [("Brand", "Juhayna"), ...]."""
        out = [("Item", self.item)]
        out += [(k, v) for k, v in (("Brand", self.brand), ("Type", self.type), ("Size", self.size)) if v]
        if self.pieces > 1:
            out.append(("Pack", f"{self.pieces} pieces"))
        out.append(("Buy", f"{self.qty}"))
        return out


def _clean(s: str) -> str:
    return " ".join(str(s or "").split()).strip(" ,-")


def _find(words: list[str], text: str) -> tuple[str, str]:
    """The first listed word or phrase found in ``text`` as whole words; (found as listed, text without it)."""
    for w in sorted(words, key=len, reverse=True):
        m = re.search(rf"(?<![\w]){re.escape(w)}(?![\w])", text, re.I)
        if m:
            return w, _clean(text[:m.start()] + " " + text[m.end():])
    return "", text


def size_text(size: Size) -> str:
    """One piece, as written on shelves: 1L, 200ml, 5kg, 30 pcs."""
    one = Size(size.amount, size.unit)
    return f"{size.amount:g} pcs" if size.unit == "pcs" else one.label()


def western(text: str) -> str:
    """Arabic digits and spoken sizes in the form the readers know: "٢ كيلو", "نص كيلو", "لبن لتر"."""
    text = text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789."))
    for spoken, size in _AR_HALF:
        text = text.replace(spoken, size)
    return re.sub(r"(?<![\d.])(?<![\d.]\s)\b(لتر|كيلو)\b", r"1 \1", text)


def read_entry(text: str, qty: int = 1, brands: list[str] | None = None) -> Entry:
    """Split a phrase into fields. "Juhayna skimmed milk 6x1L" -> brand, type, item, size 1L, pieces 6."""
    rest = _clean(western(text))
    size, pieces = "", 1
    found = parse_size(rest)
    if found:
        size, pieces = size_text(found), (found.pack if found.unit != "pcs" else 1)
        if found.unit == "pcs":
            pieces, size = int(found.amount), ""
        word = (_SINGLE.search(rest.replace("-", " ")) or [None, None, ""])[2] if found.unit == "pcs" else ""
        rest = _clean(strip_sizes(rest))
        if word and word.lower() not in _COUNT_WORDS and word.lower() not in rest.lower() and not read(rest).kind:
            rest = _clean(f"{rest} {word}")  # "30 eggs": the eggs are the item, 30 is the pack
    own, left = _find(brands or [], rest)  # a brand you chose before
    r = read(left if own and left else rest or _clean(text))
    return Entry(r.item, own or r.brand, r.type, size, pieces, max(qty, 1))


def corrected(line: str) -> bool:
    """The shops would not know the words as typed: they are Arabic, or misspelt."""
    return read(_clean(strip_sizes(western(line)))).changed


def counted(n: int, line: str) -> Entry | None:
    """"30 red eggs", "60 pampers size 4": a number of pieces, not 30 packs. Only where the shops sell such a pack."""
    if n < 6 or parse_size(line):
        return None
    e = read_entry(line)
    kind = read(line).kind
    if kind is None or n not in tree().packs(kind):
        return None
    e.pieces = n
    return e


def entry_of(request: ItemRequest, brands: list[str] | None = None) -> Entry:
    return read_entry(request.query, request.qty, brands)


def compose(item: str, brand: str = "", kind: str = "", size: str = "", pieces: str | int = "",
            qty: str | int = "") -> Entry | None:
    """One row of the item form. Pieces alone mean a count ("eggs", pieces 30 -> "eggs 30 pcs")."""
    item, brand, kind, size = (_clean(x) for x in (item, brand, kind, size))
    if not item:
        return None
    if size and re.fullmatch(r"\d+(?:[.,]\d+)?", size):
        size = ""  # a bare number is not a size; the form's unit list sends "1" + "L" as "1L"
    p = str(pieces or "").strip()
    try:
        n = max(int(str(qty).strip().strip("()").lstrip("xX×*").strip() or 1), 1)  # "2", "x2", "(2)"
    except ValueError:
        n = 1
    return Entry(item, brand, kind.lower(), size.replace(" ", ""), int(p) if p.isdigit() and int(p) > 1 else 1, n)


def suggest(e: Entry, limit: int = 9) -> dict[str, list[str]]:
    """Brands, types and sizes that exist for this item, for the Telegram steps; each fits what is chosen so far."""
    kind = read(e.phrase()).kind or read(e.item).kind
    if kind is None:
        return {}
    b = tree().branches(kind, e.brand, f"{e.type} {e.item}", e.size, e.pieces, limit)
    mine = e.item.lower()
    return {"brand": [x for x, _ in b["brand"]], "type": [x for x, _ in b["type"] if x not in mine],
            "size": [f"{x} pcs" for x, _ in b["pieces"]] if tree().packs(kind) else [x for x, _ in b["size"]]}
