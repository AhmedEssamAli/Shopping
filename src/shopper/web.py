"""Local web page: paste a list, get the comparison table. Bind to 127.0.0.1 and reach it
from your phone over Tailscale; links carry WEB_TOKEN so only you can open them."""
from __future__ import annotations

import json
import logging
import re
import secrets
from datetime import datetime
from html import escape
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, Response

import asyncio

from . import panel, pwa
from .app import App
from .models import ItemRequest, now_utc
from .entry import compose, entry_of, read_entry
from .saved import SNAPSHOT_DAYS
from .icons import icon, item_icon_name, item_mark
from .report import ROW_LISTS, fields_html, item_row, page, rule_html, rules_for, stepper, steps_html
from .rules import RULES
from .theme import CSS


def _local(iso: str) -> str:
    """Saved UTC time as the PC's local time, like "20 Oct, 03:03"."""
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%d %b, %H:%M")
    except ValueError:
        return ""


def _split(summary: str) -> tuple[str, str, str]:
    """"4 items: milk, rice… — EGP 428.46" as ("4 items, ", "milk, rice…", "EGP 428.46")."""
    m = re.fullmatch(r"(\d+ items?): (.*) — (.*)", summary or "")
    return (f"{m[1]}, ", m[2], m[3]) if m else ("", summary or "Comparison", "")


log = logging.getLogger(__name__)
FAST_S = 0.8  # a search that ends within this time needs no progress page
ERRORS = {409: "Not now", 404: "Page not found", 410: "This comparison is closed", 400: "Something is missing", 500: "Something went wrong"}


# The item rows: "Searches for" preview, − / + quantity, add and remove rows, chips into the paste box.
FORM_SCRIPT = ("<script>const prev=r=>{const v=n=>(r.querySelector(`[name=${n}]`).value||'').trim();"
               "const item=v('item'),low=item.toLowerCase(),size=v('amount')&&v('unit')?v('amount')+v('unit'):'',"
               "n=parseInt(v('pieces'))||1,qty=parseInt(v('qty'))||1;"
               "const w=[v('brand')&&!low.includes(v('brand').toLowerCase())?v('brand'):'',"
               "v('kind')&&!low.includes(v('kind').toLowerCase())?v('kind'):'',item,n>1?(size?n+'x'+size:n+' pcs'):size];"
               "const p=r.querySelector('.preview');p.textContent='';if(item){p.append('Searches for: ');"
               "const b=document.createElement('b');b.textContent=qty+' × '+w.filter(Boolean).join(' ');p.append(b)}};"
               "const rows=document.getElementById('rows'),count=()=>{const c=document.getElementById('count');"
               "if(c)c.textContent=[...rows.querySelectorAll('[name=item]')].filter(i=>i.value.trim()).length};"
               "rows.querySelectorAll('.itemrow').forEach(prev);"
               "rows.addEventListener('input',e=>{const r=e.target.closest('.itemrow');if(r){prev(r);count()}});"
               "rows.addEventListener('change',e=>{const r=e.target.closest('.itemrow');if(r)prev(r)});"
               "rows.addEventListener('click',e=>{const d=e.target.closest('.droprow');if(d){const r=d.closest('.itemrow');"
               "if(rows.querySelectorAll('.itemrow').length>1)r.remove();else r.querySelectorAll('input,select').forEach(i=>i.value='');"
               "count();return}const b=e.target.closest('.inc,.dec');if(!b)return;"
               "const i=b.parentElement.querySelector('input'),n=(parseInt(i.value)||1)+(b.classList.contains('inc')?1:-1);"
               "i.value=Math.max(1,n);prev(b.closest('.itemrow'))});"
               "document.getElementById('addrow').addEventListener('click',()=>{const r=rows.querySelector('.itemrow')"
               ".cloneNode(true);r.querySelectorAll('input,select').forEach(i=>i.value='');r.querySelector('.preview').textContent='';"
               "rows.append(r);r.querySelector('input').focus()});"
               "document.querySelectorAll('.chip').forEach(b=>b.addEventListener('click',()=>{"
               "const N=['item','brand','kind','amount','unit','pieces'],v=JSON.parse(b.dataset.row),g=(r,n)=>r.querySelector(`[name=${n}]`),"
               "all=()=>[...rows.querySelectorAll('.itemrow')],y=scrollY;let r=all().find(r=>N.every((n,i)=>g(r,n).value===v[i]));"
               "if(r)g(r,'qty').value=(parseInt(g(r,'qty').value)||1)+1;else{r=all().find(r=>!g(r,'item').value.trim());"
               "if(!r){document.getElementById('addrow').click();r=all().pop();document.activeElement.blur()}"
               "N.forEach((n,i)=>g(r,n).value=v[i]);g(r,'qty').value=1}"
               "scrollTo(0,y);prev(r);count();b.classList.add('on');r.dispatchEvent(new Event('input',{bubbles:true}))}))</script>")

# The app's tabs are sections of one page, so switching needs no request. An address like #fees opens its tab.
TAB_FIRST = ("<script>const TABS={go:'',list:'lists',lists:'lists',orders:'orders',recent:'orders',watches:'prices',notices:'prices',"
             "fees:'settings',rules:'settings',area:'settings',prices:'settings',app:'settings',pc:'settings',shops:'settings'},"
             "openTab=()=>{const h=location.hash.slice(1),k=h.split('-')[0];"
             "document.documentElement.dataset.tab=(k==='go'?h.slice(3):TABS[k])||'shop'};openTab()</script>")
TAB_SCRIPT = ("<script>(()=>{const show=()=>{openTab();const n=document.documentElement.dataset.tab;"
              "document.querySelectorAll('.tabs a').forEach(a=>{a.dataset.go===n?a.setAttribute('aria-current','page'):a.removeAttribute('aria-current')});"
              "const h=location.hash.slice(1),e=h&&!h.startsWith('go-')&&document.getElementById(h);"
              "if(e){const d=e.closest('details');if(d)d.open=true;e.scrollIntoView()}else scrollTo(0,0);"
              "const b=document.querySelector('.tabs .badge');if(n==='prices'&&b){b.remove();fetch('/notices/seen__Q__',{method:'POST'})}};"
              "addEventListener('hashchange',show);if(location.hash)show();else openTab()})()</script>")


def row_values(line: str) -> str:
    """A typed line as the item form's fields: item, brand, type, amount, unit, pieces."""
    e = read_entry(line)
    m = re.fullmatch(r"([\d.]+)\s*([a-zA-Z]+)", e.size or "")
    amount, unit = (m.group(1), "L" if m.group(2).lower() == "l" else m.group(2).lower()) if m else ("", "")
    return json.dumps([e.item, e.brand, e.type, amount, unit, str(e.pieces) if e.pieces > 1 else ""], ensure_ascii=False)

# Keeps the list you are typing on this phone or PC (localStorage) until it is compared or saved, so a
# locked phone, a refresh or a failed search does not lose it. "kept" shows when lines came back.
DRAFT = "shopper-draft"
DRAFT_SCRIPT = ("<script>(()=>{const K='" + DRAFT + "',N=['item','brand','kind','amount','unit','pieces','qty'],"
                "box=document.getElementById('items'),home=!!box,rowsOf=()=>[...rows.querySelectorAll('.itemrow')];let touched=false;"
                "const get=()=>{try{return JSON.parse(localStorage.getItem(K))}catch(e){return null}},"
                "put=d=>{try{d?localStorage.setItem(K,JSON.stringify(d)):localStorage.removeItem(K)}catch(e){}};"
                "const save=()=>{touched=true;const r=rowsOf().map(x=>N.map(n=>x.querySelector(`[name=${n}]`).value)).filter(x=>x[0].trim());"
                "const items=box?box.value:'';put(r.length||items.trim()?{rows:r,items}:null)};"
                "const p=new URLSearchParams(location.search);if(p.has('added')){put(null);p.delete('added');"
                "history.replaceState(null,'',location.pathname+(p.size?'?'+p:'')+location.hash)}"
                "const d=home&&get();if(d){if(d.sent){delete d.sent;put(d)}"
                "while(rowsOf().length<d.rows.length)document.getElementById('addrow').click();"
                "d.rows.forEach((v,i)=>{const x=rowsOf()[i];N.forEach((n,k)=>{x.querySelector(`[name=${n}]`).value=v[k]||''});prev(x)});"
                "if(d.items){box.value=d.items;box.closest('details').open=true}"
                "document.getElementById('kept').hidden=false;if(document.activeElement)document.activeElement.blur()}"
                "const fresh=document.getElementById('fresh');if(fresh)fresh.addEventListener('click',()=>{put(null);location.reload()});"
                "const form=rows.closest('form');form.addEventListener('input',save);"
                "form.addEventListener('click',e=>{if(e.target.closest('.inc,.dec,.droprow,.chip'))save()});"
                "form.addEventListener('submit',()=>{const x=get();if(x&&(home||touched||x.sent))put({...x,sent:1})})})()</script>")
# On a result page: the list that was sent has arrived, so its draft goes.
DRAFT_DONE = ("<script>try{if((JSON.parse(localStorage.getItem('" + DRAFT + "'))||{}).sent)localStorage.removeItem('"
              + DRAFT + "')}catch(e){}</script>")


# How a typed line is split into the six fields. Shown on the home page and the review step.
READING_RULES = (
    "<details class=choose><summary>How shopper reads a typed line</summary><div class=rules>"
    "<p><b>Exact way:</b> separate the fields with <code>|</code> in this order: "
    "<code>item | brand | type | size | pieces | how many</code>. Nothing is guessed; leave a field empty to keep it open. "
    "<code>milk | Juhayna | skimmed | 1L | 6 | 2</code> is 2 six-packs of 1 L Juhayna skimmed milk.</p>"
    "<p><b>Free way:</b> type the line as you would say it. shopper reads it in this order:</p><ol>"
    "<li><b>How many</b>: a number at the start or the end that is not a size: <code>2 milk</code>, <code>2x milk</code>, "
    "<code>milk x2</code>, <code>milk (2)</code>. Otherwise 1.</li>"
    "<li><b>Size</b>: a number with a unit: <code>1L</code>, <code>1.5 litre</code>, <code>200 ml</code>, <code>500g</code>, "
    "<code>5 kg</code>. This is the size of one piece.</li>"
    "<li><b>Pieces in pack</b>: <code>6x1L</code>, <code>6 x 1L</code>, <code>1L pack of 6</code>, <code>30 pcs</code>, "
    "<code>30 eggs</code>, <code>6 rolls</code>.</li>"
    "<li><b>Brand</b>: a brand shopper knows (Juhayna, Almarai, Al Doha, Nescafe and about 100 more). An unknown brand "
    "stays part of the item; type it in the Brand field or use the exact way.</li>"
    "<li><b>Type</b>: a known type word: skimmed, full cream, low fat, lactose free, basmati, classic, decaf, light, "
    "a flavour.</li>"
    "<li><b>Item</b>: every word that is left.</li></ol>"
    "<p><code>2 Juhayna skimmed milk 6x1L</code> → how many 2, brand Juhayna, type skimmed, item milk, size 1L, pieces 6.</p>"
    "<p>Arabic and free text: with ANTHROPIC_API_KEY set, Claude fills the same six fields. Either way, "
    "<b>Check your list</b> shows every field before any search, and every result line can be adjusted and searched again.</p>"
    "<p><b>Matching:</b> every field you fill must be on the product. An empty field is open: no brand means any brand, "
    "cheapest wins; no size means you choose from the sizes found.</p></div></details>")


def _rows(*cols: list[str]) -> list[list[str]]:
    """Form columns padded to the item column's length, so a missing field reads as empty."""
    n = len(cols[0])
    return [list(c) + [""] * (n - len(c)) for c in cols]


def create_app(core: App) -> FastAPI:
    api = FastAPI(title="shopper", docs_url=None, redoc_url=None)
    token = core.settings.web_token

    @api.exception_handler(RequestValidationError)
    async def missing_field(request, exc):
        return await friendly(request, HTTPException(status_code=400, detail="Part of the form was missing. "
                                                     "Go back and try again."))

    @api.exception_handler(StarletteHTTPException)
    async def friendly(request, exc):
        title = ERRORS.get(exc.status_code, "Something went wrong")
        detail = exc.detail if exc.status_code != 404 and isinstance(exc.detail, str) else (
            "Check the link. Links from the bot and the app carry your access key.")
        body = f"<div class='panel plan'><p>{escape(detail)}</p></div>"
        return HTMLResponse(page(title, body, f"<h1>{escape(title)}</h1>"), status_code=exc.status_code)

    async def begin(requests, t: str | None, then=None, **kw) -> RedirectResponse:
        """Start the search in the background. A fast one opens its result at once; the rest show their progress."""
        job = core.start(requests, then=then, **kw)
        await asyncio.wait({job.task}, timeout=FAST_S)
        if job.error:
            raise HTTPException(status_code=500, detail=job.error)
        return RedirectResponse(f"/r/{job.rid}{q(t)}" if job.rid else f"/wait/{job.id}{q(t)}", status_code=303)

    def check(t: str | None) -> None:
        if token and not (t and secrets.compare_digest(t, token)):
            raise HTTPException(status_code=404)

    def q(t: str | None) -> str:
        return f"?t={quote(t)}" if t else ""

    STATUS = {"live": "Live", "browser": "Through Shopping Chrome", "app": "From the app: screenshots or typed prices",
              "pending": "Not added yet"}

    def app_prices_html(t: str | None) -> str:
        shops = {n: p.label for n, p in core.settings.platforms.items() if p.status == "app" and p.enabled}
        if not shops:
            return ""
        options = "".join(f"<option value='{escape(n)}'>{escape(lbl)}</option>" for n, lbl in shops.items())
        rows = "".join(
            f"<li><span><b>{escape(shops.get(p, p))}</b> {escape(name)}</span><span><span class=num>{price:,.2f}</span> "
            f"<span class='muted small'>{_local(at.isoformat())}</span> "
            f"<form method=post action='/prices/delete{q(t)}' class=inline><input type=hidden name=entry value={i}>"
            f"<button class=link>Delete</button></form></span></li>"
            for i, p, name, price, at in core.prices.latest()[:12])
        return (f"<h2 id=prices>{icon('smartphone')}Prices from the apps</h2><form method=post action='/prices/add{q(t)}' class=panel>"
                f"<p class='muted small' style='margin:0 0 8px'>Breadfast and Rabbit have no website catalogue. Type what "
                f"the app shows, one per line, like <code>Juhayna skimmed milk 1L = 54.95</code>. Comparisons use these "
                f"prices for 30 days.</p><p><label>Shop <select name=shop>{options}</select></label></p>"
                f"<textarea name=lines style='min-height:110px' required></textarea>"
                f"<div class=actions><button>{icon('check')}Save prices</button></div></form>"
                f"<form method=post action='/prices/screenshot{q(t)}' enctype=multipart/form-data class=panel>"
                f"<p class='muted small' style='margin:0 0 8px'><b>Faster:</b> take a screenshot of the app's search "
                f"results and upload it. shopper reads each product and price (Claude, needs ANTHROPIC_API_KEY). "
                f"In Telegram, just send the screenshot with the caption <code>breadfast</code> or <code>rabbit</code>.</p>"
                f"<p><label>Shop <select name=shop>{options}</select></label></p>"
                f"<p><input type=file name=image accept='image/*' required></p>"
                f"<div class=actions><button>{icon('camera')}Read the screenshot</button></div></form>"
                + (f"<div class=panel><ul class=list>{rows}</ul></div>" if rows else ""))

    async def areas_html(t: str | None) -> str:
        """Choose the district for shops that price by branch (Seoudi), from the shop's own area list."""
        parts = []
        for name, a in core.adapters.items():
            if not hasattr(a, "areas") or not getattr(a, "area_cities", ()):
                continue
            try:
                areas = await a.areas()
            except Exception as e:  # noqa: BLE001 - the page still works without the picker
                log.warning("%s areas: %s", a.label, e)
                continue
            groups: dict[str, list[str]] = {}
            for x in areas:
                where = f" — {x['store']} branch" if x["store"] else " — no branch"
                sel = " selected" if a.area == x["district"] else ""
                groups.setdefault(x["city"], []).append(
                    f"<option value='{escape(x['id'])}'{sel}>{escape(x['district'] + where)}</option>")
            opts = "".join(f"<optgroup label='{escape(c)}'>{''.join(v)}</optgroup>" for c, v in groups.items())
            now = (f"Now: <b>{escape(a.area)}</b>, {escape(a.branch + ' branch') if a.branch else 'no branch (default store)'}."
                   if a.area else f"Now: found from your map point{', ' + escape(a.branch) + ' branch' if a.branch else ''}. "
                   f"Choose your area to be sure.")
            parts.append(f"<form method=post action='/area/{escape(name)}{q(t)}' class=panel>"
                         f"<p class=small style='margin:0 0 8px'><b>{escape(a.label)}</b> prices and stock depend on the branch "
                         f"that serves your area. {now}</p><p><select name=district aria-label='{escape(a.label)} area' required>"
                         f"<option value=''>Choose your area</option>{opts}</select></p>"
                         f"<div class=actions><button>{icon('check')}Use this area</button></div></form>")
        return (f"<h2 id=area>{icon('map-pin')}Your delivery area</h2>" + "".join(parts)) if parts else ""

    def shops_html() -> str:
        groups: dict[str, list[str]] = {}
        for p in core.settings.platforms.values():
            if p.enabled or p.status == "pending":  # the page shows what is on and what is missing
                groups.setdefault(p.status, []).append(p.label)
        rows = "".join(f"<p class=small><b>{escape(STATUS.get(k, k))}</b><br>{escape(', '.join(sorted(v)))}</p>"
                       for k, v in sorted(groups.items(), key=lambda kv: list(STATUS).index(kv[0]) if kv[0] in STATUS else 9))
        return f"<h2 id=shops>{icon('store')}How each shop is read</h2><div class=panel>{rows}</div>"

    def rules_panel(t: str | None) -> str:
        """The rule for every item that has none of its own."""
        now = core.memory.default_rule()
        choices = "".join(f"<button name=rule value='{k}' aria-pressed={'true' if k == now else 'false'}><span>{name}<small>{what}</small></span></button>"
                          for k, (name, what) in RULES.items())
        return (f"<h2 id=rules>{icon('arrow-right-left')}When your product is missing</h2><div class=panel><p class=hint>The rule for every item "
                f"without its own. A replacement is used only where no better match is found, and the plan always marks it.</p>"
                f"<form method=post action='/rule{q(t)}' class=rulebook>{choices}</form></div>")

    @api.post("/rule")
    async def default_rule(rule: str = Form(""), t: str | None = Query(None)):
        check(t)
        if not core.memory.set_rule(None, rule):
            raise HTTPException(status_code=400, detail="Choose one of the rules.")
        return RedirectResponse(f"/{q(t)}#rules", status_code=303)

    @api.get("/", response_class=HTMLResponse)
    async def home(t: str | None = Query(None)):
        check(t)
        header = (f"<p class=where>{icon('map-pin')}{escape(core.settings.area_name)}</p>"
                  f"<h1>What do you need?</h1><p>shopper checks every shop that delivers to you and finds the cheapest way "
                  f"to buy it all, after fees.</p>{steps_html(1)}")
        # What you buy most, then products you chose: one tap fills a row, a second tap makes it two.
        usual = {line.lower(): (line, f"compared {n} times" if n > 1 else "compared once") for line, n in core.store.common_lines()}
        for line, words in core.memory.chosen_lines():
            usual[line.lower()] = (line, words or "chosen before")
        chips = ("<p class=hint>What you usually buy. Tap to add, tap again for one more.</p>"
                 "<div class='chips usual'>" + "".join(
                     f"<button type=button class=chip data-line='{escape(line)}' data-row='{escape(row_values(line))}' "
                     f"title='{escape(words)}'>{icon(item_icon_name(line))}{escape(line)}</button>" for line, words in list(usual.values())[:16])
                 + "</div>") if usual else ""
        busy = "".join(f"<p class='notice small'><b>Searching now:</b> {job.answered} of {len(job.shops)} shops finished. "
                       f"<a href='/wait/{job.id}{q(t)}'>Show the progress</a></p>" for job in core.jobs.values() if job.running)
        guide = READING_RULES
        form = (f"<form method=post action='/compare{q(t)}' class='panel plan'>"
                f"{busy}{chips}<p class=hint>Only the item is required. A field you fill must match. An empty field is open.</p>"
                f"<p class='notice small' id=kept hidden><b>Your unfinished list is back.</b> "
                f"<button type=button class=link id=fresh>Start a new one</button></p>"
                f"<div id=rows>{item_row() * 2}</div>{ROW_LISTS}{past_list()}<button type=button class='quiet small' id=addrow>{icon('plus')}Add another item</button>{guide}"
                f"<details class=choose><summary>Or paste a list</summary>"
                f"<p class='muted small' style='margin:8px 0'>One item per line: <code>2 Juhayna full cream milk 1L</code>, or "
                f"exactly by field: <code>milk | Juhayna | full cream | 1L | | 2</code>. Arabic works too. "
                f"You check every line before the search.</p>"
                f"<textarea id=items name=items></textarea></details>"
                f"<details class=choose><summary>Options</summary>"
                f"<p class=small><label><input type=checkbox name=exact value=1> Exact matches only</label></p>"
                f"<p class=small><label>Most orders to split into <input name=max_orders type=number min=1 max=4 "
                f"value={core.settings.max_orders}></label></p></details>"
                f"<div class=actions><button>{icon('search')}Compare prices</button>"
                f"<button class=quiet formaction='/list/add{q(t)}'>{icon('list-checks')}Add to the list</button></div></form>")
        items = core.list_items()
        if items:
            default, rows = core.memory.default_rule(), ""
            for i, it in enumerate(items):
                recall = core.memory.recall(it)
                rows += (f"<li id=list-{i}>{item_mark(it.query)}<div class=what><b>{escape(it.query)}</b>{fields_html(it.query)}</div>"
                         f"{stepper('/list/qty', q(t), it.qty, {'index': i, 'line': it.query}, it.query)}"
                         f"<form method=post action='/list/remove{q(t)}' class='inline drop'><input type=hidden name=index value={i}>"
                         f"<input type=hidden name=line value='{escape(it.query)}'>"
                         f"<button class=link aria-label='Remove {escape(it.query)}'>{icon('trash-2')}Remove</button></form><div class=below>"
                         f"{rule_html('/list/rule', q(t), recall.rule, recall.own_rule, default, {'index': i, 'line': it.query}, rules_for(it, recall))}"
                         f"</div></li>")
            saved = (f"<h2>{icon('list-checks')}The household list</h2><div class=panel><ul class='list basket'>{rows}</ul><div class=actions>"
                     f"<form method=post action='/list/compare{q(t)}' class=inline><button>{icon('search')}Compare the list</button></form>"
                     f"<form method=post action='/list/clear{q(t)}' class=inline><button class=quiet>Clear the list</button></form>"
                     f"</div><form method=post action='/lists/save{q(t)}' class=savelist><label>Keep a copy as"
                     f"<input name=name list=listnames placeholder='Weekly' required maxlength=40></label>"
                     f"<button class=quiet>{icon('bookmark')}Save list</button></form></div>")
        else:
            saved = (f"<h2>{icon('list-checks')}The household list</h2><div class='panel empty'><span class=tile>{icon('shopping-basket')}</span>"
                     f"<p>Nothing here yet. Type items in <a href='#go-shop'>Shop</a> and press Add to the list.</p></div>")
        before = core.previous_list()
        if before:
            saved += (f"<form method=post action='/list/undo{q(t)}' class=inline><button class=link>{icon('undo-2')}Bring back the previous "
                      f"list ({len(before)} line{'s' if len(before) != 1 else ''})</button></form>")
        named = core.named_lists()
        names = "<datalist id=listnames>" + "".join(f"<option value='{escape(nm)}'>" for nm, _ in named) + "</datalist>"
        saved += names + ((f"<h2 id=lists>{icon('bookmark')}Saved lists</h2><div class=panel><ul class=list>" + "".join(
            f"<li><span><b>{escape(nm)}</b> <span class='muted small'>{k} line{'s' if k != 1 else ''}</span></span>"
            f"<span class=rowactions>"
            + "".join(f"<form method=post action='/lists/{act}{q(t)}' class=inline><input type=hidden name=name value='{escape(nm)}'>"
                      f"<button class='{cls}'>{txt}</button></form>"
                      for act, txt, cls in (("review", "Review and compare", "small"), ("use", "Make it my list", "quiet small"),
                                            ("delete", "Delete", "link")))
            + "</span></li>" for nm, k in named) + "</ul></div>") if named else "")
        recent = core.store.recent_results(12)
        past = (f"<h2 id=recent>{icon('history')}Recent comparisons</h2><div class=panel><ul class='list past'>" + "".join(
            f"<li><span class=what><a href='/r/{escape(rid)}{q(t)}'>{escape(_split(summary)[1])}</a>"
            f"<span class='muted small'>{escape(_split(summary)[0])}{_local(when)}</span></span><span class=num>{escape(_split(summary)[2])}</span><span class=do>"
            + (f"<form method=post action='/r/{escape(rid)}/reorder{q(t)}' class=inline><button class='quiet small'>{icon('repeat-2')}Buy again</button></form>"
               if core.store.result_lines(rid) or rid in core.results else "") + "</span></li>" for rid, when, summary in recent)
                + "</ul></div>") if recent else ""
        tab = lambda name, body: f"<section class=tab id=tab-{name}>{body}</section>"  # noqa: E731
        body = (TAB_FIRST + tab("shop", form) + tab("lists", saved) + tab("orders", panel.savings_html(core) + past)
                + tab("prices", panel.watches_html(core, q(t)))
                + tab("settings", panel.app_html(core, q(t)) + rules_panel(t) + panel.shops_html(core, q(t)) + await areas_html(t)
                      + app_prices_html(t) + shops_html())
                + FORM_SCRIPT + DRAFT_SCRIPT + TAB_SCRIPT.replace("__Q__", q(t)))
        return pwa.add_head(page("shopper", body, header), t, unseen=core.store.unseen())

    @api.post("/prices/screenshot")
    async def app_screenshot(shop: str = Form(""), image: UploadFile = File(...), t: str | None = Query(None)):
        check(t)
        from .adapters.appshop import read_screenshot

        plat = core.settings.platforms.get(shop)
        if not plat or plat.status != "app":
            raise HTTPException(status_code=400, detail="Choose Breadfast or Rabbit.")
        data = await image.read()
        if not data or len(data) > 10_000_000 or not (image.content_type or "").startswith("image/"):
            raise HTTPException(status_code=400, detail="Upload a screenshot (an image under 10 MB).")
        try:
            entries = await asyncio.to_thread(read_screenshot, data, image.content_type, plat.label,
                                              core.settings.anthropic_key)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Could not read the screenshot: {e}") from e
        if not entries:
            raise HTTPException(status_code=400, detail="No products with prices on that screenshot. "
                                "Upload the search results screen.")
        core.prices.add(shop, entries)
        return RedirectResponse(f"/{q(t)}#prices", status_code=303)

    @api.post("/prices/{action}")
    async def app_prices(action: str, shop: str = Form(""), lines: str = Form(""), entry: int = Form(-1),
                         t: str | None = Query(None)):
        check(t)
        from .adapters.appshop import parse_prices

        if action == "add" and shop in core.settings.platforms and core.settings.platforms[shop].status == "app":
            core.prices.add(shop, parse_prices(lines))
        elif action == "delete":
            core.prices.delete(entry)
        else:
            raise HTTPException(status_code=404)
        return RedirectResponse(f"/{q(t)}#prices", status_code=303)

    @api.post("/area/{shop}")
    async def area(shop: str, district: str = Form(""), t: str | None = Query(None)):
        check(t)
        if not await core.set_area(shop, district):
            raise HTTPException(status_code=400, detail="Choose an area from the list.")
        return RedirectResponse(f"/{q(t)}#area", status_code=303)

    def past_list() -> str:
        """Lines you chose a product for, and list lines, as suggestions for the item field."""
        seen = dict.fromkeys([line for line, _ in core.memory.chosen_lines(30)] + [i.query for i in core.list_items()]
                             + [n.query for name, _ in core.named_lists() for n in core.named(name)])
        return "<datalist id=past>" + "".join(f"<option value='{escape(x)}'>" for x in list(seen)[:60]) + "</datalist>"

    def review_page(requests, t: str | None, max_orders: int, exact: bool) -> HTMLResponse:
        """Step 2: every line as editable fields, before any shop is searched."""
        n = len(requests)
        core.store.log("review", "", str(n))
        header = (f"<h1>Check your list</h1>"
                  f"<p>Nothing searched yet. shopper read {n} line{'s' if n != 1 else ''} like this. Fix anything that is wrong, "
                  f"change quantities, or remove lines. Then compare.</p>{steps_html(2)}")
        form = (f"<form method=post action='/compare{q(t)}' class='panel plan'>"
                f"{READING_RULES}<div id=rows>{''.join(item_row(entry_of(r)) for r in requests)}</div>{ROW_LISTS}{past_list()}"
                f"<button type=button class='quiet small' id=addrow>{icon('plus')}Add another item</button>"
                f"<input type=hidden name=max_orders value={int(max_orders)}>"
                + ("<input type=hidden name=exact value=1>" if exact else "")
                + f"<div class=actions><button>{icon('search')}<span>Compare <span id=count>{n}</span> items</span></button>"
                f"<button class=quiet formaction='/list/save{q(t)}'>{icon('list-checks')}Save as my list</button>"
                f"<a class=back href='/{q(t)}'>Back</a></div></form>")
        return HTMLResponse(pwa.add_head(page("Check your list", form + FORM_SCRIPT + DRAFT_SCRIPT, header), t))

    async def requests_from(items: str, rows: list[list[str]]) -> list:
        """Rows of the item form first, then any pasted lines. Rows: item, brand, type, amount, unit, pieces, qty."""
        out = []
        for item, brand, kind, amount, unit, pieces, qty in zip(*rows) if rows and rows[0] else ():
            e = compose(item, brand, kind, f"{amount.strip()}{unit}" if amount.strip() and unit else "", pieces, qty)
            if e:
                out.append(e.request())
        return out + (await core.parse_async(items) if items.strip() else [])

    @api.post("/compare")
    async def run(items: str = Form(""), exact: str | None = Form(None), max_orders: int = Form(2),
                  item: list[str] = Form([]), brand: list[str] = Form([]), kind: list[str] = Form([]),
                  amount: list[str] = Form([]), unit: list[str] = Form([]), pieces: list[str] = Form([]),
                  qty: list[str] = Form([]), t: str | None = Query(None)):
        check(t)
        requests = await requests_from(items, _rows(item, brand, kind, amount, unit, pieces, qty))
        if not requests:
            raise HTTPException(status_code=400, detail="The list is empty. Fill in at least one item.")
        if items.strip():  # a pasted list is checked line by line before any search
            return review_page(requests, t, max_orders, bool(exact))
        return await begin(requests, t, max_orders=max_orders, exact_only=bool(exact))

    @api.post("/share", response_class=HTMLResponse)
    async def share(title: str = Form(""), text: str = Form(""), url: str = Form(""), t: str | None = Query(None)):
        """Android's share menu: a list from WhatsApp or notes opens in the review step."""
        check(t)
        requests = await core.parse_async(text or title) if (text or title).strip() else []
        return review_page(requests, t, core.settings.max_orders, False) if requests else RedirectResponse(f"/{q(t)}", status_code=303)

    @api.post("/list/{action}")
    async def household_list(action: str, items: str = Form(""), index: int = Form(-1), line: str | None = Form(None),
                             item: list[str] = Form([]), brand: list[str] = Form([]), kind: list[str] = Form([]),
                             amount: list[str] = Form([]), unit: list[str] = Form([]), pieces: list[str] = Form([]),
                             qty: list[str] = Form([]), delta: str = Form("0"), rule: str = Form(""),
                             t: str | None = Query(None)):
        check(t)
        if action == "add":
            core.add_to_list(await requests_from(items, _rows(item, brand, kind, amount, unit, pieces, qty)))
        elif action == "remove":
            core.remove_from_list(index, line)  # with the line text, a stale tab cannot remove another line
        elif action == "rule":  # kept with the item's text, so a moved line still gets the right rule
            if not line or not core.memory.set_rule(ItemRequest(line), rule):
                raise HTTPException(status_code=400, detail="Choose one of the rules.")
        elif action == "clear":
            core.clear_list()
        elif action == "undo":
            core.undo_list()
        elif action == "qty":
            try:
                n = int(qty[0] if qty else "0") + int(delta or 0)
            except ValueError:
                raise HTTPException(status_code=400, detail="The quantity must be a whole number.") from None
            core.set_list_qty(index, n, line)
        elif action == "compare":
            requests = core.list_items()
            if requests:
                return review_page(requests, t, core.settings.max_orders, False)
        elif action == "save":  # from the review step: the checked rows become the household list
            requests = await requests_from("", _rows(item, brand, kind, amount, unit, pieces, qty))
            if requests:
                core.save_list(requests)
        else:
            raise HTTPException(status_code=404)
        if action in ("add", "save"):  # tells the page that the typed lines are safe in the list now
            return RedirectResponse(f"/{q(t)}{'&' if t else '?'}added=1#go-lists", status_code=303)
        return RedirectResponse(f"/{q(t)}#{f'list-{index}' if action in ('qty', 'rule') else 'go-lists'}", status_code=303)

    @api.get("/r/{rid}", response_class=HTMLResponse)
    async def result(rid: str, t: str | None = Query(None)):
        check(t)
        result = core.results.get(rid)  # first: opening it after a restart can draw the page again
        html = core.store.get_result(rid)
        if html is None:
            raise HTTPException(status_code=404)
        if result is None:  # from history: its buttons would act on a comparison that is gone
            html = re.sub(r"<style>.*?</style>", lambda _: f"<style>{CSS}</style>", html, count=1, flags=re.S)  # saved with an older look
            html = re.sub(r"<form method=post action='/r/[^']*'.*?</form>", "", html, flags=re.S)
            html = html.replace("<div class=notice></div>", "")  # the Undo notice lived inside its form
            html = re.sub(r"<details class='panel filters'.*?</details>", "", html, flags=re.S)
            html = html.replace("<span class=edit>Adjust search</span>", "")
            note = (f"<p class=notice><b>From history.</b> Prices are from then, and choices need a fresh comparison. "
                    f"<a href='/{q(t)}'>Compare again</a></p>")
            html = html.replace("<main>", "<main>" + note, 1)
        elif (now_utc() - result.created_at).total_seconds() > 30 * 60:
            html = html.replace("<!--refresh-->", f"<div class=notice><form method=post action='/r/{escape(rid)}/refresh{q(t)}' "
                                f"class=inline><b>Prices are over 30 minutes old.</b> <button class=link>Refresh prices</button>"
                                f"</form></div>", 1)
        if result is not None and rid in core.push_log:
            html = html.replace("<!--cart-push-->", "<p class='muted small'>Added to your carts already: "
                                + escape("; ".join(core.push_log[rid])) + "</p>", 1)
        html = html.replace("<!--fees-->", panel.ask_fees_html(core, rid, q(t)) if result is not None else "", 1)
        return pwa.add_head(html.replace("</body>", DRAFT_DONE + "</body>", 1), t)

    @api.post("/r/{rid}/push")
    async def push(rid: str, t: str | None = Query(None)):
        check(t)
        result = core.results.get(rid)
        if result is None:
            raise HTTPException(status_code=410, detail="This comparison is no longer open. Compare the list again.")
        await core.push_once(rid)
        return RedirectResponse(f"/r/{rid}/pushed{q(t)}", status_code=303)

    @api.get("/r/{rid}/pushed", response_class=HTMLResponse)
    async def pushed(rid: str, t: str | None = Query(None)):
        check(t)
        lines = core.push_log.get(rid) or core.push_said.get(rid)
        if lines is None:
            raise HTTPException(status_code=404)
        body = (f"<div class='panel plan'><ul>{''.join(f'<li>{escape(x)}</li>' for x in lines)}</ul>"
                f"<p><a href='/r/{escape(rid)}{q(t)}'>Back to the comparison</a></p><p><a href='/{q(t)}'>Compare a new list</a></p></div>")
        return pwa.add_head(page("Cart push", body, "<h1>Cart push</h1><p>What went into your carts. Check each cart before you pay.</p>"), t)

    def gone(status: str) -> None:
        if status == "gone":
            raise HTTPException(status_code=410, detail=f"This comparison is closed: shopper keeps one open for "
                                f"{SNAPSHOT_DAYS} days. Press Buy again on the home page to compare it with new prices.")

    def new_qty(qty: str, delta: str) -> int | None:
        if not qty.strip():
            return None  # an emptied box changes nothing; "Remove line" removes
        try:
            return int(qty.strip()) + int(delta or 0)
        except ValueError:
            raise HTTPException(status_code=400, detail="The quantity must be a whole number.") from None

    @api.post("/lists/{action}")
    async def named_lists(action: str, name: str = Form(""), t: str | None = Query(None)):
        check(t)
        if action == "save":
            if not core.save_named(name):
                raise HTTPException(status_code=400, detail="Give the list a name, and add lines to the household list first.")
        elif action == "review":
            items = core.named(name)
            if not items:
                raise HTTPException(status_code=404)
            return review_page(items, t, core.settings.max_orders, False)
        elif action == "use":
            core.use_named(name)
        elif action == "delete":
            core.delete_named(name)
        else:
            raise HTTPException(status_code=404)
        return RedirectResponse(f"/{q(t)}#lists", status_code=303)

    @api.post("/r/{rid}/reorder")
    async def reorder(rid: str, t: str | None = Query(None)):
        """Buy again: that comparison's lines, with their quantities, in the review step."""
        check(t)
        result = core.results.get(rid)
        if result is None:  # older than SNAPSHOT_DAYS: its lines are still kept
            lines = core.store.result_lines(rid)
            if not lines:
                gone("gone")
            return review_page(lines, t, core.settings.max_orders, False)
        return review_page([r.request for r in result.items], t, result.max_orders or core.settings.max_orders,
                           result.exact_only)

    @api.post("/r/{rid}/filter")
    async def filters(rid: str, shop: list[str] = Form([]), brand: list[str] = Form([]), exact: str = Form(""),
                      only: str = Form(""), reset: str = Form(""), t: str | None = Query(None)):
        check(t)
        if reset:
            ok = core.set_filter(rid, set(), set(), False)
        elif only:
            r = core.results.get(rid)
            ok = core.set_filter(rid, {only}) if r and only in r.platforms else bool(r)
        else:
            ok = core.set_filter(rid, set(shop), set(brand), bool(exact))
        if not ok:
            gone("gone")
        return RedirectResponse(f"/r/{rid}{q(t)}#plan", status_code=303)

    @api.post("/r/{rid}/research")
    async def research(rid: str, index: int = Form(...), line: str = Form(""), item: str = Form(""), brand: str = Form(""),
                       kind: str = Form(""), amount: str = Form(""), unit: str = Form(""), pieces: str = Form(""),
                       qty: str = Form(""), t: str | None = Query(None)):
        """A line's "Search again": its adjusted fields, searched in every shop of this comparison."""
        check(t)
        e = compose(item, brand, kind, f"{amount.strip()}{unit}" if amount.strip() and unit else "", pieces, qty)
        if e is None:
            raise HTTPException(status_code=400, detail="The item field is empty. Go back and fill it in.")
        gone(await core.research_line(rid, index, line or None, e.request()))
        return RedirectResponse(f"/r/{rid}{q(t)}#line-{index}", status_code=303)

    @api.post("/r/{rid}/push-shop")
    async def push_shop(rid: str, shop: str = Form(...), t: str | None = Query(None)):
        check(t)
        if rid not in core.results:
            gone("gone")
        await core.push_shop(rid, shop)
        return RedirectResponse(f"/r/{rid}{q(t)}#plan", status_code=303)

    @api.post("/r/{rid}/done")
    async def order_done(rid: str, shop: str = Form(...), done: int = Form(1), t: str | None = Query(None)):
        check(t)
        if not core.mark_done(rid, shop, bool(done)):
            gone("gone")
        return RedirectResponse(f"/r/{rid}{q(t)}#plan", status_code=303)

    @api.post("/r/{rid}/qty")
    async def line_qty(rid: str, item: int = Form(...), line: str = Form(""), qty: str = Form("1"), delta: str = Form("0"),
                       t: str | None = Query(None)):
        check(t)
        status = core.edit_line(rid, item, line or None, qty=new_qty(qty, delta))
        gone(status)
        return RedirectResponse(f"/r/{rid}{q(t)}#line-{item}", status_code=303)

    @api.post("/r/{rid}/rule")
    async def line_rule(rid: str, item: int = Form(...), line: str = Form(""), rule: str = Form(""), t: str | None = Query(None)):
        """What may replace this item; the plan changes at once, without a search."""
        check(t)
        gone(core.set_rule(rid, item, line, rule))
        return RedirectResponse(f"/r/{rid}{q(t)}#line-{item}", status_code=303)

    @api.post("/r/{rid}/remove")
    async def line_remove(rid: str, item: int = Form(...), line: str = Form(""), t: str | None = Query(None)):
        check(t)
        gone(core.edit_line(rid, item, line or None, remove=True))
        return RedirectResponse(f"/r/{rid}{q(t)}", status_code=303)

    @api.post("/r/{rid}/undo")
    async def line_undo(rid: str, t: str | None = Query(None)):
        check(t)
        core.undo_remove(rid)
        return RedirectResponse(f"/r/{rid}{q(t)}", status_code=303)

    @api.post("/r/{rid}/orders")
    async def orders_limit(rid: str, limit: int = Form(...), t: str | None = Query(None)):
        check(t)
        if rid not in core.results:
            gone("gone")
        core.set_orders(rid, limit)
        return RedirectResponse(f"/r/{rid}{q(t)}#plan", status_code=303)

    @api.post("/r/{rid}/refresh")
    async def refresh(rid: str, t: str | None = Query(None)):
        check(t)
        result = core.results.get(rid)
        if result is None:
            gone("gone")
        def same_filters(new: str) -> None:
            if result.excluded or result.brands:
                core.set_filter(new, set(result.shops), set(result.brands))
        return await begin([r.request for r in result.items], t, then=same_filters, max_orders=result.max_orders,
                           exact_only=result.exact_only)

    panel.register(api, core, check, q)

    @api.post("/r/{rid}/{action}")
    async def feedback(rid: str, action: str, item: int = Form(...), card: str | None = Form(None),
                       platform: str | None = Form(None), offer: str | None = Form(None), line: str | None = Form(None),
                       t: str | None = Query(None)):
        check(t)
        if action not in ("pick", "reject", "forget", "confirm", "deny"):
            raise HTTPException(status_code=404)
        if core.feedback(rid, action, item, card, platform, offer, line) == "gone":
            gone("gone")
        return RedirectResponse(f"/r/{rid}{q(t)}", status_code=303)

    @api.get("/manifest.webmanifest")
    async def manifest(t: str | None = Query(None)):
        check(t)  # the manifest carries the token in start_url
        return Response(pwa.manifest(t), media_type="application/manifest+json")

    @api.get("/sw.js")
    async def service_worker():
        return Response(pwa.SERVICE_WORKER, media_type="text/javascript", headers={"Cache-Control": "no-cache"})

    @api.get("/offline", response_class=HTMLResponse)
    async def offline():
        return page("shopper is offline", pwa.OFFLINE_BODY, "<h1>shopper is offline</h1>")

    @api.get("/icon-{size}.png")
    async def app_icon(size: int):
        if size not in (192, 512):
            raise HTTPException(status_code=404)
        return Response(pwa.icon_png(size), media_type="image/png", headers={"Cache-Control": "max-age=604800"})

    return api
