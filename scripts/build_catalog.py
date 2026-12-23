"""Rebuild the item tree (src/shopper/data/catalog.json) from the public catalogues of four shops.

    python scripts/build_catalog.py fetch <folder>    # about 15 minutes; asks the same public service shopper searches
    python scripts/build_catalog.py build <folder>    # seconds; writes catalog.json and prints what it holds

Run it every few months, or after you change data/kinds.txt. Only counts per brand, type, size and pack are kept: no
product names, no prices. Keep <folder> out of the repo.
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))
from rapidfuzz import fuzz  # noqa: E402
from shopper.catalog import _TAIL, AR_TYPES, DATA, Catalog, brand_lines, words  # noqa: E402
from shopper.entry import size_text  # noqa: E402
from shopper.matching import _fold  # noqa: E402
from shopper.units import parse_size, strip_sizes  # noqa: E402

SHOPS = {"spinneys": "https://mcprod.spinneys-egypt.com/graphql", "hyperone": "https://mcprod.hyperone.com.eg/graphql",
         "seoudi": "https://mcprod.seoudisupermarket.com/graphql", "gourmet": "https://gourmetegypt.com/graphql"}
WITH_BRANDS = {"spinneys", "hyperone"}  # these two name the brand of each product, in English and Arabic
SKIP = re.compile(r"christmas|deal|discount|vip|electronic|save more|offer|promo|campaign|toys|cloth|home ?ware|furniture|"
                  r"garden|mobile|star products|ramadan", re.I)
PRODUCE = re.compile(r"fruit|vegetable|frozen|fresh", re.I)
# A shelf of the other half of the shop: "argan oil" is no cooking oil.
FOOD = re.compile(r"food|grocer|dairy|cheese|egg|sweets|snack|beverage|coffee|drink|bakery|bread|biscuit|herbs|meat|deli|cold cuts|"
                  r"pickles|poultry|chocolate|dessert|diets", re.I)
OTHER = re.compile(r"beauty|household|cleaning|laundry|kitchen|textile|icon|baby|pet|back to school|disposable|heater|summer", re.I)
SNACKS = re.compile(r"snack|sweets|chocolate|biscuit|chips", re.I)  # "cheese" crisps, "milk" wafers
NOT_FOOD = {"Cleaning and laundry", "Paper and kitchen", "Personal care", "Pets"}
# Labels in the brand field that are not brands, and a word that says nothing about a product.
NOT_BRANDS = {"omelette", "organic", "healthy", "touch", "pure", "bio", "zero", "natural", "green's", "eggs", "original", "generic", "value", "fresh", "dairy", "energy", "general", "beauty", "extra", "herbal", "mini", "oriental", "fork",
              "duck", "brisket", "halla", "lychee", "rose", "other", "others", "no brand", "local", "imported", "hyperone fresh food",
              "feta", "dijon", "bonbons", "magic", "splash", "n/a", "none", "test", "egypt"}
NOISE = set("""and or of the a an with without in on for from by to no not new offer save le egp pack packs pc pcs piece pieces box can
bag bottle jar sachet sachets pouch tin cup tub carton tray packet bar roll per weight by assorted assortment style product products egypt
egyptian? made extra? plus off gift set buy get x g gm gr ml l kg kgs cm m mm oz inch large? size sizes count each approx about value family
economy special limited edition promo bundle flavor flavored flavour flavoured flavors taste scent scented perfume quality best original? made
natural? preservative preservatives artificial color colors colour up all day use uses high our your one two three net drained imported local
pure real super delicious tasty good more less than full? rich ultra? type taste s packed total pet blend sheet squeeze easy open pack t n w o e d c b k i 1 2 3 4 5 6 7 8 9 10 12 24""".split())
NOISE = {w.rstrip("?") for w in NOISE if not w.endswith("?")}
# Words that mean something only beside another one: "lactose free", "low fat", "3 ply".
HALF = {"free", "fat", "lactose", "gluten", "ply", "al", "el", "low", "half", "dry", "long", "easy", "open", "added", "size", "old", "sugar", "fall", "anti",
        "herb", "1", "2", "3", "4", "5"}


async def fetch(folder: Path) -> None:
    import httpx

    folder.mkdir(parents=True, exist_ok=True)
    head = {"Content-Type": "application/json", "User-Agent": "Mozilla/5.0"}
    async with httpx.AsyncClient(timeout=60, headers=head) as http:
        async def shop(name: str, url: str) -> None:
            async def ask(query: str, **header) -> dict:
                for _ in range(3):
                    r = await http.post(url, json={"query": query}, headers=header)
                    if r.status_code in (401, 403):  # the shop says no: stop, do not work around it
                        raise RuntimeError(f"{name} refused ({r.status_code})")
                    try:
                        data = r.json().get("data") or {}
                        await asyncio.sleep(0.4)
                        return data
                    except ValueError:
                        await asyncio.sleep(3)
                return {}
            cats = (await ask("{categoryList{children{id name product_count}}}"))["categoryList"][0]["children"]
            extra, got = " product_brand_id" if name in WITH_BRANDS else "", {}
            for c in cats:
                if not c["product_count"] or SKIP.search(c["name"]):
                    continue
                page = pages = 1
                while page <= pages:
                    d = (await ask('{products(filter:{category_id:{eq:"%s"}},pageSize:200,currentPage:%d){page_info{total_pages} '
                                   'items{name sku%s categories{name level}}}}' % (c["id"], page, extra))).get("products") or {}
                    pages = min((d.get("page_info") or {}).get("total_pages") or 1, 40)
                    for i in filter(None, d.get("items") or []):
                        tree = sorted(i["categories"] or [], key=lambda x: x["level"])
                        got[i["sku"]] = {"n": " ".join(i["name"].split()), "b": i.get("product_brand_id"),
                                         "c": [x["name"].strip() for x in tree if x["level"] > 1 and not SKIP.search(x["name"])]}
                    page += 1
            labels: dict[str, dict] = {}
            for store in ("default", "ar_EG") if extra else ():
                d = await ask('{customAttributeMetadata(attributes:[{attribute_code:"product_brand_id",entity_type:'
                              '"catalog_product"}]){items{attribute_options{value label}}}}', Store=store)
                for o in d["customAttributeMetadata"]["items"][0]["attribute_options"]:
                    labels.setdefault(str(o["value"]), {})[store] = o["label"].strip()
            (folder / f"{name}.json").write_text(json.dumps({"items": list(got.values()), "brands": labels}, ensure_ascii=False),
                                                 encoding="utf-8")
            print(name, len(got), "products", len(labels), "brands", flush=True)
        for r in await asyncio.gather(*(shop(n, u) for n, u in SHOPS.items()), return_exceptions=True):
            if r:
                print("failed:", r)


def same_name(brand: str) -> str:
    """Shops spell one brand in several ways: "Al Doha", "El Doha", "ElDoha"; "Abo Elseed", "Abu El Seed"."""
    w = re.sub(r"[^a-z0-9؀-ۿ ]", " ", _fold(brand).replace("'", "")).split()
    w = [{"abou": "abu", "abo": "abu"}.get(x, x) for x in w if x not in ("al", "el", "the", "co", "company")] or w
    return re.sub(r"^(al|el)(?=[a-z]{4})", "", "".join(w)).replace("elseed", "seed")


def brand_names(shops: dict) -> tuple[dict[str, str], dict[str, set], dict[str, dict]]:
    """(spelling key -> best spelling, best spelling -> other spellings and Arabic names, shop -> brand id -> best spelling)."""
    count, spell, arabic = Counter(), defaultdict(Counter), defaultdict(set)
    ids: dict[str, dict] = {}
    for shop, d in shops.items():
        used = Counter(str(i["b"]) for i in d["items"])
        for key, label in d["brands"].items():
            en = label.get("default", "").strip()
            if not used[key] or not words(en) or _fold(en) in NOT_BRANDS or len(en) < 2 or en.isdigit():
                continue
            k = same_name(en)
            count[k] += used[key]
            spell[k][en] += used[key]
            ids.setdefault(shop, {})[key] = k
            ar = label.get("ar_EG", "")
            if re.search(r"[؀-ۿ]", ar) and len(ar) > 2:
                arabic[k].add(ar)
    join: dict[str, str] = {}
    for name, more in brand_lines((DATA / "brands.txt").read_text(encoding="utf-8")):  # the hand-written list wins the spelling
        k = same_name(name)
        spell[k][name] += 10_000
        for m in more:
            if re.search(r"[؀-ۿ]", m):
                arabic[k].add(m)
            else:
                spell[k][m] += 0
                if same_name(m) != k:
                    join[same_name(m)] = k
    for old, new in join.items():
        spell[new].update(spell.pop(old, {}))
        arabic[new] |= arabic.pop(old, set())
    ids = {shop: {i: join.get(k, k) for i, k in m.items()} for shop, m in ids.items()}
    best = {k: max(c, key=c.get) for k, c in spell.items()}
    return best, {best[k]: {*c, *arabic[k]} - {best[k]} for k, c in spell.items()}, \
        {shop: {i: best[k] for i, k in m.items()} for shop, m in ids.items()}


def build(folder: Path) -> dict:
    shops = {n: json.loads((folder / f"{n}.json").read_text(encoding="utf-8")) for n in SHOPS if (folder / f"{n}.json").exists()}
    best, others, ids = brand_names(shops)
    cat = Catalog((DATA / "kinds.txt").read_text(encoding="utf-8"))
    for name, more in others.items():
        cat.add_brand(name, *more)
    cat._refresh()

    # 1. The kind of every product, by its name. A shelf that rarely holds a kind is a misreading: drop it there.
    placed, shelf, at_home = [], defaultdict(Counter), set()
    for shop, d in shops.items():
        for i in d["items"]:
            title = re.sub(r"^[-\s]+", "", i["n"])
            title = re.sub(r"\bdisc(ount)?\b.*$|\d+\s*%\s*(off|discount)", "", title, flags=re.I)
            ws = words(strip_sizes(title))
            cut = _TAIL.search(title)
            hit = cat._kind_hit(ws, len(words(strip_sizes(title[:cut.start()]))) if cut else len(ws))
            if not hit:
                continue
            k, top = hit.value[0], i["c"][0] if i["c"] else ""
            if (k.aisle.startswith("Fruit") and not PRODUCE.search(top)) or (k.aisle.startswith("Dairy") and SNACKS.search(top)) or \
                    (k.aisle != "Baby" and (FOOD if k.aisle in NOT_FOOD else OTHER).search(top)):
                continue
            brand = ids.get(shop, {}).get(str(i["b"]), "")
            if brand:
                at_home.add((k.name, brand))
            placed.append((title, brand, k, hit, ws, f"{shop}/{top}", measure(title)))
            shelf[k.name][f"{shop}/{top}"] += 1
    placed = [p for p in placed if shelf[p[2].name][p[5]] >= 0.03 * sum(shelf[p[2].name].values())]

    # 2. The quantity system of the kind: millilitres, grams or pieces. A rare one is a misreading ("cola" sweets, 80 g).
    system = defaultdict(Counter)
    for *_, k, _, _, _, (size, pieces) in placed:
        system[k.name][unit_of(size, pieces)] += 1
    placed = [p for p in placed if (u := unit_of(*p[6])) == "" or system[p[2].name][u] >= 0.08 * max(
        n for x, n in system[p[2].name].items() if x or len(system[p[2].name]) == 1)]

    # 3. Type words: words of the names, beyond brand and kind, that several brands use for this kind.
    rows, seen = defaultdict(list), {}
    plain = cat._plain | set(words(" ".join(AR_TYPES.values()))) | {"white", "fresh", "star", "crystal", "royal", "gold", "clear", "fine", "best"}
    for title, brand, k, hit, ws, _, measured in placed:
        used = [False] * len(ws)
        found = [h for h in cat._hits(cat._brand_of, ws, [not hit.start <= n < hit.end for n in range(len(ws))])
                 if (k.name, h.value) in at_home or not all(w in plain for w in ws[h.start:h.end])]
        if not brand and found:
            first = min(found, key=lambda h: (h.start, -h.end))
            brand = first.value if first.start <= 1 else ""
        if not brand and hit.value[1].lower() in OWN_NAMES:  # "Pepsi", "Nescafe": the item is the brand
            brand = cat._brand_of.get(words(hit.value[1]), "")
        for h in found:
            used[h.start:h.end] = [True] * (h.end - h.start)
        base = set(words(k.name)) | {w for w in GROUND.get(k.name, "").split()}
        used = [u or w in base or w in {"drink", "product"} for u, w in zip(used, ws)]
        if k.name == "diapers":  # "S4", "size 4", "maxi 4": one spelling; the kilos are the baby's
            m = re.search(r"\b(?:size|s|sk|no)\s*\.?\s*([1-8])\b", title, re.I)
            left = [w if not u and w not in NOISE and not any(c.isdigit() for c in w) else "" for u, w in zip(used, ws)]
            left += ["", "size", m[1]] if m else []
        else:
            left = [w if not u and w not in NOISE and len(w) > 1 and not any(c.isdigit() for c in w) else "" for u, w in zip(used, ws)]
            ply = re.search(r"\b([1-5])[\s-]*ply\b", title, re.I)
            left = [w for w in left if w != "ply"] + (["", ply[1], "ply"] if ply else [])
        raw = re.findall(r"[a-z0-9]+|[؀-ۿ]+", _fold(strip_sizes(title)).replace("'", "").replace("’", ""))
        for w, r in zip(ws, raw):
            seen.setdefault(w, Counter())[r] += 1
        rows[k.name].append([brand, left, measured])
    say = {w: c.most_common(1)[0][0] for w, c in seen.items()}
    kinds, spelling = {}, {}
    names = sorted({b for r in rows.values() for b, _, _ in r if b})
    number = {b: n for n, b in enumerate(names)}
    for name, listings in rows.items():
        merge = spellings(Counter(w for _, left, _ in listings for w in left if w))
        spelling.update({say.get(a, a): say.get(b, b) for a, b in merge.items()})
        for r in listings:
            r[1] = [merge.get(w, w) for w in r[1]]
        one, two, who = Counter(), Counter(), defaultdict(set)
        for brand, left, _ in listings:
            pairs = {(a, b) for a, b in zip(left, left[1:]) if a and b and a != b}
            for g in {(w,) for w in left if w} | pairs:
                (two if len(g) == 2 else one)[g] += 1
                who[g].add(brand or "?")
        least = max(3, 0.006 * len(listings))
        pair = {g for g, n in two.items() if n >= least and len(who[g]) > 1 and (n >= 0.4 * min(one[(g[0],)], one[(g[1],)])
                                                                                  or g[1] in HALF or g[0] in HALF)
                and not cat._brand_of.get(g)}
        inside = Counter()
        for g in pair:
            for w in g:
                inside[w] += two[g]
        single = {g for g, n in one.items() if n - inside[g[0]] >= least and len(who[g]) > 1 and g[0] not in HALF and not g[0].isdigit()}
        single = {g for g in single if g not in cat._brand_of or g[0] in plain}
        types = [g for g, _ in (Counter({g: two[g] for g in pair}) + Counter({g: one[g] for g in single})).most_common(50)]
        tally = Counter()
        for brand, left, (size, pieces) in listings:
            mine, line = [], list(left)
            for n, g in sorted(enumerate(types), key=lambda x: -len(x[1])):
                for p in range(len(line) - len(g) + 1):
                    if tuple(line[p:p + len(g)]) == g:
                        mine.append(n)
                        line[p:p + len(g)] = [""] * len(g)
            tally[(number.get(brand, -1), tuple(sorted(set(mine))), "" if name == "diapers" else size, pieces)] += 1
        kinds[name] = {"types": [" ".join(say.get(w, w) for w in g) for g in types],
                       "variants": [[b, list(t), s, p, n] for (b, t, s, p), n in sorted(tally.items(), key=str) if b >= 0 or t or s or p]}
    said = {w for k in kinds.values() for t in k["types"] for w in t.split()}
    spelling = {a: b for a, b in spelling.items() if b in said and a not in said}
    return {"brands": [[b, *sorted(others.get(b, ()))] for b in names], "spelling": dict(sorted(spelling.items())),
            "kinds": dict(sorted(kinds.items()))}


# Kinds whose own name is a brand, and words that say no more than the kind does.
OWN_NAMES = {"pepsi", "coca cola", "7up", "sprite", "fanta", "mirinda", "nescafe", "nutella", "indomie", "chipsy", "doritos", "red bull",
             "birell", "fayrouz", "molto", "tang", "vimto", "pampers", "molfix", "always", "cerelac", "oreo", "gillette", "vaseline", "vanish",
             "lays"}
GROUND = {"yogurt": "yoghurt yogurt", "facial tissues": "tissue", "toilet paper": "tissue roll", "kitchen towel": "tissue roll towel",
          "diapers": "diaper baby", "shampoo": "hair care", "conditioner": "hair care", "cheese": "cheese", "feta cheese": "cheese",
          "cream cheese": "cheese", "cooking oil": "oil", "soft drink": "soda soft", "baby wipes": "wipe", "greek yogurt": "yoghurt yogurt",
          "tea": "tea bag", "green tea": "tea bag", "herbal tea": "tea bag", "honey": "bee"}


def measure(title: str) -> tuple[str, int]:
    s = parse_size(title)
    size, pieces = ("", 0) if not s else ("", int(s.amount)) if s.unit == "pcs" else (size_text(s), s.pack)
    return size, pieces if 1 < pieces < 1000 else 0


def unit_of(size: str, pieces: int) -> str:
    s = parse_size(size) if size else None
    return s.unit if s else "pcs" if pieces else ""


def spellings(count: Counter) -> dict[str, str]:
    """"istanbuli" and "istanbolly" are one word: the rarer spelling joins the common one."""
    out: dict[str, str] = {}
    long = [w for w, _ in count.most_common() if len(w) > 6 and w.isalpha()]
    for n, w in enumerate(long):
        for v in long[n + 1:]:
            if v not in out and w not in out and v[0] == w[0] and fuzz.ratio(v, w) >= (84 if len(w) > 8 else 87) and count[v] < count[w]:
                out[v] = w
    return out


if __name__ == "__main__":
    what, where = (sys.argv + ["", ""])[1:3]
    if what == "fetch" and where:
        asyncio.run(fetch(Path(where)))
    elif what == "build" and where:
        data = build(Path(where))
        out = DATA / "catalog.json"
        out.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        print(f"{len(data['kinds'])} kinds, {len(data['brands'])} brands, "
              f"{sum(len(k['variants']) for k in data['kinds'].values())} variants, {out.stat().st_size // 1024} KB")
    else:
        print(__doc__)
