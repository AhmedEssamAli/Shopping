"""Turn a typed shopping list into ItemRequests.

With ANTHROPIC_API_KEY set, Claude normalises free text, Arabic and Franco-Arabic into
English search phrases ("2 لبن جهينة كامل الدسم لتر" -> 2 x "Juhayna full cream milk 1L").
Without it, a local parser splits lines and reads quantities, and puts Arabic lines into English with the item tree.
"""
from __future__ import annotations

import logging
import re

from pydantic import BaseModel, Field

from .entry import compose, corrected, counted, read_entry, western
from .models import ItemRequest
from .units import _COUNT, _SINGLE

log = logging.getLogger(__name__)
MODEL = "claude-opus-5-5"

# Commas split lines, except a comma between digits ("milk 1,5L").
_SPLIT = re.compile(r"[\n;،]+|(?<!\d),|,(?!\d)")
# The quantity must stand apart ("2 milk", "2x milk"), so "7up 1L" stays one product.
_LEAD_QTY = re.compile(r"^\s*(\d{1,3})(?:\s*[x×*]\s*|\s+)(\D.*)$", re.I)
_TRAIL_QTY = re.compile(r"^(.+?)\s*(?:[x×*]\s*(\d{1,3})|\((\d{1,3})\))\s*$", re.I)


def parse_fields(line: str) -> ItemRequest | None:
    """A line written by field, with "|": item | brand | type | size | pieces | how many.
    Read by position only; empty fields stay open. "milk | Juhayna | skimmed | 1L | 6 | 2"."""
    cols = [c.strip() for c in line.split("|")] + [""] * 6
    e = compose(*cols[:6])
    return e.request() if e else None


def parse_local(text: str) -> list[ItemRequest]:
    items = []
    # A line written by field ("|") stays whole; other lines also split at commas and semicolons.
    raws = [part for row in text.splitlines() for part in ([row] if "|" in row else _SPLIT.split(row))]
    for raw in raws:
        line = raw.strip(" -•\t")
        if not line:
            continue
        if "|" in line:  # written by field: nothing is guessed
            r = parse_fields(line)
            if r:
                items.append(r)
            continue
        qty, line = 1, western(line)
        m = _LEAD_QTY.match(line)
        # "5kg rice" is a size, not a quantity
        c = _COUNT.match(line)  # "100 tea bags" is one box; "2 tissues" is two packs
        if m and not _SINGLE.match(line) and not (c and int(c[1]) >= 10):
            qty, line = int(m.group(1)), m.group(2).strip()
            pack = counted(qty, line)  # "30 red eggs" is one pack of 30
            if pack:
                items.append(pack.request())
                continue
        else:
            t = _TRAIL_QTY.match(line)
            if t:
                line, qty = t.group(1).strip(), int(t.group(2) or t.group(3))
        items.append(read_entry(line, qty).request() if corrected(line) else ItemRequest(line, max(qty, 1)))
    return items


class _Item(BaseModel):
    item: str = Field(description="What the product is, in English, without brand, type or size: 'milk', 'rice', 'instant coffee'")
    brand: str = Field("", description="Brand if the user gave one, usual English spelling: 'Juhayna'. Empty if none")
    type: str = Field("", description="Variant, flavour or grade if given: 'skimmed', 'full cream', 'basmati'. Empty if none")
    size: str = Field("", description="Size of ONE piece if given, like '1L', '200ml', '500g', '5kg'. Empty if none")
    pieces: int = Field(1, ge=1, description="Pieces in one pack: 6 for a 6-pack, 30 for a tray of 30 eggs, else 1")
    qty: int = Field(1, ge=1, description="How many packs to buy")


class _List(BaseModel):
    items: list[_Item]


_SYSTEM = (
    "You convert a household shopping list for Cairo, Egypt into search phrases for Egyptian online stores "
    "(Amazon.eg, noon, talabat, Gourmet, Seoudi, Spinneys). The list may be English, Arabic or Franco-Arabic. "
    "Split each item into fields: item (what it is), brand, type (variant, flavour or grade), size of one piece, "
    "pieces in one pack, and how many packs to buy. Leave a field empty when the user did not give it; never "
    "invent a brand, type or size. Transliterate Egyptian brand names to their usual English spelling "
    "(جهينة -> Juhayna, المراعي -> Almarai). A size such as 5kg or 1 litre is the size, not the quantity. "
    "A 6-pack of 1 L milk is size '1L', pieces 6; a tray of 30 eggs is pieces 30 with no size."
)


def parse_with_claude(text: str, api_key: str) -> list[ItemRequest]:
    import anthropic

    client = anthropic.Anthropic(api_key=api_key)
    resp = client.beta.messages.parse(
        model=MODEL,
        max_tokens=4000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # a declined request is retried on a fallback model in the same call
        output_config={"effort": "low"},
        system=_SYSTEM,
        messages=[{"role": "user", "content": text}],
        output_format=_List,
    )
    if resp.stop_reason == "refusal" or resp.parsed_output is None:
        raise RuntimeError(f"Claude did not return a list (stop_reason={resp.stop_reason})")
    return [e.request() for e in (compose(i.item, i.brand, i.type, i.size, i.pieces, i.qty)
                                   for i in resp.parsed_output.items) if e]


def parse_list(text: str, api_key: str = "") -> list[ItemRequest]:
    if "|" in text:  # lines written by field are read exactly; the others go to Claude as usual
        rows = text.splitlines()
        free = "\n".join(r for r in rows if "|" not in r)
        parsed_free = iter(parse_list(free, api_key)) if free.strip() else iter(())
        out: list[ItemRequest] = []
        for r in rows:
            if "|" in r:
                out += parse_local(r)
        return out + list(parsed_free)
    if api_key:
        try:
            return parse_with_claude(text, api_key)
        except Exception as e:  # network, auth, refusal: the local parser still works
            log.warning("Claude parsing failed, using local parser: %s", e)
    return parse_local(text)
