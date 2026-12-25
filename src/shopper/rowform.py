"""The item rows: how you enter an item, on the home page, the review step and a result line's "Adjust search".

Two ways, one switch (pref ``entry``), one tree (catalog.py):
  line    one box. You type "2 Juhayna skimmed milk 1L"; shopper shows how it reads it and offers the choices that exist.
  boxes   six boxes. The choices under a box come from the tree and narrow with what is filled in.

Both keep the same six fields in the row, so everything after the form sees no difference. In the one-line way the fields
are hidden and filled by ``/tree``; if that answer has not arrived, the typed line itself is sent and read on the server.
"""
from __future__ import annotations

import json
import re
from html import escape

from .catalog import read, tree, words
from .entry import Entry, compose, entry_of, read_entry
from .icons import icon

WAYS = {"line": "One line", "boxes": "Separate boxes"}
UNITS = ("", "L", "ml", "kg", "g")
_SIZE = re.compile(r"^(\d+(?:[.,]\d+)?)\s*(ml|l|kg|g)$", re.I)
SHOWN = 40  # choices sent per field; the page shows the first ten that fit what you typed


def size_parts(size: str) -> tuple[str, str]:
    """"1.5L" as ("1.5", "L")."""
    m = _SIZE.match(size or "")
    return (m[1], "L" if m[2].lower() == "l" else m[2].lower()) if m else ("", "")


def item_row(e: Entry | None = None, typed: bool = True) -> str:
    """One row, empty or filled from an Entry. ``typed``: with the one-line box (not on a result page)."""
    v = lambda x: f" value='{escape(str(x))}'" if x else ""  # noqa: E731
    amount, unit = size_parts(e.size) if e else ("", "")
    units = "".join(f"<option{' selected' if u == unit else ''}>{u}</option>" for u in UNITS)
    pieces = e.pieces if e and e.pieces > 1 else ""
    line = (f"<label class=f-line><span class=sr>Item</span><input name=typed placeholder='30 eggs' autocomplete=off autocapitalize=off "
            f"enterkeyhint=next{v(e and e.phrase())}></label>") if typed else ""
    return (f"<div class=itemrow>{line}"
            f"<label class='f f-item'><span>Item <b>*</b></span><input name=item list=past placeholder='milk' autocomplete=off{v(e and e.item)}></label>"
            f"<label class=f>Brand<input name=brand placeholder='any brand' autocomplete=off{v(e and e.brand)}></label>"
            f"<label class=f>Type<input name=kind placeholder='any type' autocomplete=off{v(e and e.type)}></label>"
            f"<label class='f f-size'>Size of one<span class=sizebox><input name=amount inputmode=decimal placeholder='any' autocomplete=off{v(amount)}>"
            f"<select name=unit aria-label=Unit>{units}</select></span></label>"
            f"<label class=f>Pieces in pack<input name=pieces inputmode=numeric placeholder='any' autocomplete=off{v(pieces)}></label>"
            "<label class=f-qty><span>How many</span><span class=stepper><button type=button class=dec aria-label='One less'>−</button>"
            f"<input name=qty inputmode=numeric placeholder='1' aria-label='How many'{v(e and e.qty)}>"
            "<button type=button class=inc aria-label='One more'>+</button></span></label>"
            "<p class=preview></p><div class=opts hidden></div>"
            f"<button type=button class='link droprow' aria-label='Remove this item' title='Remove this item'>{icon('trash-2')}</button></div>")


def rows_html(entries: list[Entry | None], way: str) -> str:
    """The switch between the two ways, and the rows."""
    way = way if way in WAYS else "line"
    switch = "".join(f"<button type=button data-way={k} aria-pressed={'true' if k == way else 'false'}>{name}</button>" for k, name in WAYS.items())
    return (f"<div class=way role=group aria-label='How you enter an item'>{switch}</div>"
            "<p class='hint for-line'>Type it the way you say it: <code>30 eggs</code>, <code>2 Juhayna skimmed milk 1L</code>, <code>بيض</code>. "
            "Tap a choice to narrow it, or leave it open.</p>"
            "<p class='hint for-boxes'>Only the item is required. A field you fill must match. An empty field is open.</p>"
            f"<div id=rows>{''.join(item_row(e) for e in entries)}</div>")


def row_values(line: str) -> str:
    """A typed line as the row's fields: item, brand, type, amount, unit, pieces."""
    e = read_entry(line)
    return json.dumps([e.item, e.brand, e.type, *size_parts(e.size), str(e.pieces) if e.pieces > 1 else ""], ensure_ascii=False)


# ---- what /tree answers --------------------------------------------------------------------------------------------
def _related(kind, item: str) -> list[str]:
    """Other kinds that share the item's word: "cheese" is also feta, cheddar, roumy."""
    last = words(kind.name)[-1:]
    if len(words(item)) > 1 or not last:
        return []
    near = [k for k in tree().kinds.values() if k is not kind and k.aisle == kind.aisle and k.listings
            and any(w[-1:] == last and len(w) > 1 for w in tree().phrases(k))]
    return [k.name for k in sorted(near, key=lambda k: -k.listings)][:9]


def _starting(text: str) -> list[str]:
    """Items and brands that begin like the word you are typing: "yog" gives yogurt."""
    part = words(text)[-1:]
    if not part or len(part[0]) < 2:
        return []
    def begins(names) -> list[str]:
        fit = [k for k in tree().kinds.values() if k.listings and any(x.startswith(part[0]) for w in names(k) for x in w)]
        return [k.name for k in sorted(fit, key=lambda k: (not words(k.name)[0].startswith(part[0]), -k.listings))[:8]]
    return begins(lambda k: [words(k.name)]) or begins(tree().phrases)


def understand(line: str = "", fields: dict[str, str] | None = None) -> dict:
    """How shopper reads a line, or the six boxes, and the choices that exist beside it."""
    from .parsing import parse_local

    if fields and fields.get("item", "").strip():
        f = {k: str(x or "").strip() for k, x in fields.items()}
        got = parse_local(f["item"])
        r = entry_of(got[0]) if got else Entry(f["item"])  # "30 eggs" typed in the Item box fills the other boxes too
        size = f.get("amount", "") + f.get("unit", "") if f.get("amount") and f.get("unit") else ""
        e = compose(r.item, f.get("brand") or r.brand, f.get("kind") or r.type, size or r.size,
                    f.get("pieces") or (r.pieces if r.pieces > 1 else ""), r.qty) or r
    else:
        got = parse_local(line)
        if not got:
            return {"item": "", "groups": []}
        e = entry_of(got[0])
    kind = read(" ".join(x for x in (e.brand, e.item) if x)).kind or read(f"{e.type} {e.item}").kind
    groups: list[dict] = []

    def group(field: str, label: str, options: list) -> None:
        if options:
            groups.append({"field": field, "label": label, "options": [str(o) for o in options]})
    if kind is None:
        group("item", "Item", tree().kinds_of_brand(e.brand) if e.brand else _starting(e.item))
        if not e.brand:
            group("start", "Brand", tree().brands_starting(e.item))
    else:
        b = tree().branches(kind, e.brand, f"{e.type} {e.item}", e.size, e.pieces, SHOWN)
        group("item", "Kind", _related(kind, e.item) if not e.type else [])  # a type settles which milk it is
        group("brand", "Brand", [x for x, _ in b["brand"]])
        mine = set(words(e.item))
        group("kind", "Type", [x for x, _ in b["type"] if not set(words(x)) <= mine])
        group("size", "Size", [x for x, _ in b["size"]] if not tree().packs(kind) else [])
        group("pieces", "Pack of", [x for x, _ in b["pieces"]])
    amount, unit = size_parts(e.size)
    return {"item": e.item, "brand": e.brand, "kind": e.type, "amount": amount, "unit": unit, "size": e.size,
            "pieces": str(e.pieces) if e.pieces > 1 else "", "qty": e.qty, "line": e.phrase(), "known": kind is not None or bool(e.brand),
            "units": sorted({size_parts(x)[1] for x, _ in tree().branches(kind)["size"]} - {""}) if kind else [], "groups": groups}


# ---- the page's side -----------------------------------------------------------------------------------------------
# prev(row): the reading in words. ask(row): what /tree says. put(row, answer): fields, choices and reading together.
ROW_SCRIPT = "<script>" + r"""
const T=new URLSearchParams(location.search).get('t'),F=['item','brand','kind','amount','unit','pieces'],SHOW=10;
const g=(r,n)=>r.querySelector(`[name=${n}]`),val=(r,n)=>((g(r,n)||{}).value||'').trim(),lineWay=r=>!!r.closest('[data-way=line]');
const el=(t,p,x)=>{const e=Object.assign(document.createElement(t),p||{});if(x!==undefined)e.textContent=x;return e};
const sizeOf=r=>val(r,'amount')&&val(r,'unit')?val(r,'amount')+val(r,'unit'):'';
const phrase=r=>{const i=val(r,'item'),low=i.toLowerCase(),s=sizeOf(r),n=parseInt(val(r,'pieces'))||1,has=x=>x&&!low.includes(x.toLowerCase())?x:'';
  return [has(val(r,'brand')),has(val(r,'kind')),i,n>1?(s?n+'x'+s:n+' pcs'):s].filter(Boolean).join(' ')};
const prev=r=>{const p=r.querySelector('.preview'),i=val(r,'item'),q=parseInt(val(r,'qty'))||1;if(!p)return;p.textContent='';if(!i)return;
  if(!lineWay(r)){p.append('Searches for: ',el('b',{},q+' × '+phrase(r)));return}
  const n=parseInt(val(r,'pieces'))||1,low=i.toLowerCase(),b=val(r,'brand'),k=val(r,'kind'),
    more=[b&&!low.includes(b.toLowerCase())?b:'',k,sizeOf(r),n>1?'pack of '+n:'',b?'':'any brand'].filter(Boolean);
  p.append(q>1?q+' × ':'',el('b',{},i),r._d&&!r._d.known?'. Not in the item tree: searched as typed.':(more.length?', '+more.join(', '):''))};
const count=()=>{const c=document.getElementById('count');if(c)c.textContent=[...document.querySelectorAll('#rows .itemrow')]
  .filter(r=>val(r,'item')||(lineWay(r)&&val(r,'typed'))).length};
const BOX={item:'item',brand:'brand',kind:'kind',amount:'size',unit:'size',pieces:'pieces'};
const now=(r,f)=>f==='size'?sizeOf(r):f==='start'?'':val(r,f);
const opts=r=>{const box=r.querySelector('.opts'),d=r._d,at=document.activeElement,hold=r.contains(at)&&at.dataset.f?[at.dataset.f,at.textContent]:0;
  if(!box)return;box.textContent='';
  const only=lineWay(r)?'':BOX[r._at]||'-';
  for(const G of (d&&r.classList.contains('on')?d.groups:[])){
    if(only&&G.field!==only&&!(only==='item'&&G.field==='start'))continue;
    const cur=now(r,G.field),low=cur.toLowerCase(),known=G.options.some(o=>o.toLowerCase()===low);
    let list=G.options;if(only&&cur&&!known&&G.field!=='item')list=list.filter(o=>o.toLowerCase().includes(low));
    const all=r._all===G.field,cut=all?list:list.slice(0,SHOW);
    if(cur&&G.field!=='item'&&!only&&!cut.some(o=>o.toLowerCase()===low))cut.unshift(cur);
    if(!cut.length)continue;
    const line=el('div',{className:'optline',role:'group'});line.setAttribute('aria-label',G.label);line.append(el('span',{},G.label));
    const chips=el('div',{});for(const o of cut){const b=el('button',{type:'button',className:'opt'},o);b.dataset.f=G.field;
      b.setAttribute('aria-pressed',G.field!=='start'&&o.toLowerCase()===low);chips.append(b)}
    if(list.length>cut.length){const b=el('button',{type:'button',className:'opt more'},list.length-cut.length+' more');b.dataset.all=G.field;chips.append(b)}
    line.append(chips);box.append(line)}
  box.hidden=!box.children.length;
  if(hold){const b=[...box.querySelectorAll('.opt')].find(b=>b.dataset.f===hold[0]&&b.textContent===hold[1])||box.querySelector('.opt');
    if(b)b.focus({preventScroll:true})}};
const told=r=>r.dispatchEvent(new Event('input',{bubbles:true}));
const put=(r,d,how)=>{r._d=d;if(how!=='look'){F.forEach(n=>g(r,n).value=d[n]||'');if(d.qty>1)g(r,'qty').value=d.qty;
  r._q=how==='typed'&&d.qty>1;if(how==='write'&&g(r,'typed'))g(r,'typed').value=d.line||''}
  prev(r);opts(r);count();if(how!=='look')told(r)};
const ask=(r,how,wait)=>{clearTimeout(r._w);const n=r._n=(r._n||0)+1;r._busy=1;r._w=setTimeout(async()=>{
  const p=new URLSearchParams(T?{t:T}:{});if(how==='typed')p.set('line',val(r,'typed'));else F.forEach(f=>p.set(f,val(r,f)));
  if(!(how==='typed'?val(r,'typed'):val(r,'item'))){r._d=null;r._busy=0;prev(r);opts(r);count();return}
  try{const a=await fetch('/tree?'+p);if(a.ok&&n===r._n)put(r,await a.json(),how)}catch(e){}if(n===r._n)r._busy=0},wait||0)};
const blank=r=>{r.querySelectorAll('input,select').forEach(i=>i.value='');r._d=null;r._n=(r._n||0)+1;clearTimeout(r._w);r._q=false;
  r.querySelector('.preview').textContent='';const o=r.querySelector('.opts');o.textContent='';o.hidden=true};
document.querySelectorAll('.itemrow').forEach(prev);
document.addEventListener('focusin',e=>{const r=e.target.closest&&e.target.closest('.itemrow');if(!r||!e.target.name||e.target.name==='qty')return;
  document.querySelectorAll('.itemrow.on').forEach(x=>{if(x!==r){x.classList.remove('on');opts(x)}});
  r._at=e.target.name;r._all='';r.classList.add('on');if(r._d)opts(r);else if(!r._busy)ask(r,lineWay(r)&&!val(r,'item')?'typed':'look')});
document.addEventListener('input',e=>{const r=e.target.closest('.itemrow'),n=e.target.name;if(!r||!n)return;
  if(n==='typed'){F.forEach(f=>g(r,f).value='');if(r._q){g(r,'qty').value='';r._q=false}r._all='';ask(r,'typed',160);count();return}
  if(n==='amount'){const m=e.target.value.match(/^\s*([\d.,]+)\s*(ml|l|kg|g)\s*$/i);if(m){e.target.value=m[1];g(r,'unit').value=m[2].toLowerCase()==='l'?'L':m[2].toLowerCase()}}
  prev(r);count();if(n!=='qty')ask(r,'look',160)});
document.addEventListener('change',e=>{const r=e.target.closest('.itemrow'),n=e.target.name;if(!r||!n||lineWay(r))return;
  if(n==='amount'&&val(r,'amount')&&!val(r,'unit')&&r._d&&r._d.units.length){const big=parseFloat(val(r,'amount').replace(',','.'))>=20,u=r._d.units;
    g(r,'unit').value=(big?['ml','g']:['L','kg']).find(x=>u.includes(x))||(big?(u.includes('L')?'ml':'g'):(u.includes('ml')?'L':'kg'))}
  prev(r);if(n==='item')ask(r,'boxes')});
document.addEventListener('click',e=>{const r=e.target.closest('.itemrow');if(!r)return;
  const s=e.target.closest('.inc,.dec');if(s){const i=g(r,'qty');i.value=Math.max(1,(parseInt(i.value)||1)+(s.classList.contains('inc')?1:-1));
    if(r._q&&r._d){g(r,'typed').value=r._d.line;r._q=false}prev(r);told(r);return}
  const o=e.target.closest('.opt');if(!o)return;
  if(o.dataset.all){r._all=o.dataset.all;opts(r);return}
  const f=o.dataset.f,on=o.getAttribute('aria-pressed')==='true',x=on?'':o.textContent;
  if(f==='item'){if(on)return;g(r,'item').value=x;g(r,'kind').value=''}else if(f==='start'){g(r,'item').value=x;g(r,'brand').value=x}
  else if(f==='size'){const m=x.match(/^([\d.]+)(.*)$/);g(r,'amount').value=m?m[1]:'';g(r,'unit').value=m?m[2]:''}else g(r,f).value=x;
  if(f==='brand'&&on&&val(r,'item').toLowerCase()===o.textContent.toLowerCase())g(r,'brand').value='';
  r._all='';prev(r);ask(r,'write')});
""" + "</script>"

# The form's own part: add and remove rows, the switch, several items in one line, the "usually buy" chips.
FORM_SCRIPT = "<script>" + r"""
const rows=document.getElementById('rows'),plan=rows.parentElement,all=()=>[...rows.querySelectorAll('.itemrow')],main=r=>g(r,lineWay(r)?'typed':'item');
const wayOf=()=>plan.dataset.way,free=r=>!val(r,'item')&&!val(r,'typed');
const setWay=w=>{plan.dataset.way=w;plan.querySelectorAll('.way button').forEach(b=>b.setAttribute('aria-pressed',b.dataset.way===w));
  all().forEach(r=>{const t=g(r,'typed');t.disabled=w!=='line';if(w==='line'&&val(r,'item'))t.value=phrase(r);r.classList.remove('on');opts(r);prev(r)})};
setWay(wayOf());
plan.querySelector('.way').addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;setWay(b.dataset.way);
  fetch('/entry/'+b.dataset.way+(T?'?t='+encodeURIComponent(T):''),{method:'POST'}).catch(()=>{})});
const addRow=focus=>{const r=all()[0].cloneNode(true);r.classList.remove('on');blank(r);rows.append(r);if(focus)main(r).focus();return r};
document.getElementById('addrow').addEventListener('click',()=>addRow(true));
rows.addEventListener('click',e=>{const d=e.target.closest('.droprow');if(!d)return;const r=d.closest('.itemrow');
  if(all().length>1)r.remove();else blank(r);count();told(rows)});
const several=(r,text)=>{const L=text.split(/[\n;،]+|(?<!\d),|,(?!\d)/).map(x=>x.trim()).filter(Boolean);if(L.length<2||text.includes('|')&&!text.includes('\n'))return false;
  L.forEach((x,k)=>{const y=k?all().find(free)||addRow():r;g(y,'typed').value=x;F.forEach(f=>g(y,f).value='');ask(y,'typed')});return true};
rows.addEventListener('paste',e=>{const x=(e.clipboardData||{getData:()=>''}).getData('text');
  if(e.target.name==='typed'&&x.trim().includes('\n')&&several(e.target.closest('.itemrow'),x))e.preventDefault()});
rows.addEventListener('change',e=>{if(e.target.name==='typed')several(e.target.closest('.itemrow'),e.target.value)});
rows.addEventListener('keydown',e=>{if(e.key!=='Enter'||e.target.name!=='typed'||e.isComposing)return;e.preventDefault();const r=e.target.closest('.itemrow');
  if(!val(r,'typed'))return;several(r,e.target.value);main(all().find(free)||addRow()).focus()});
document.querySelectorAll('.chip').forEach(b=>b.addEventListener('click',()=>{const v=JSON.parse(b.dataset.row),y=scrollY;
  let r=all().find(r=>F.every((n,i)=>g(r,n).value===v[i]));
  if(r)g(r,'qty').value=(parseInt(g(r,'qty').value)||1)+1;else{r=all().find(free)||addRow();F.forEach((n,i)=>g(r,n).value=v[i]);g(r,'qty').value=1;
    g(r,'typed').value=phrase(r);r._d=null}
  scrollTo(0,y);prev(r);count();b.classList.add('on');told(r)}));
""" + "</script>"

# Keeps the list you are typing on this phone or PC (localStorage) until it is compared or saved, so a
# locked phone, a refresh or a failed search does not lose it. "kept" shows when lines came back.
DRAFT = "shopper-draft"
DRAFT_SCRIPT = ("<script>(()=>{const K='" + DRAFT + "',N=[...F,'qty','typed'],box=document.getElementById('items'),home=!!box;" + r"""let touched=false;
const get=()=>{try{return JSON.parse(localStorage.getItem(K))}catch(e){return null}},
  put=d=>{try{d?localStorage.setItem(K,JSON.stringify(d)):localStorage.removeItem(K)}catch(e){}};
const save=()=>{touched=true;const r=all().filter(x=>!free(x)).map(x=>N.map(n=>g(x,n).value));const items=box?box.value:'';put(r.length||items.trim()?{rows:r,items}:null)};
const p=new URLSearchParams(location.search);if(p.has('added')){put(null);p.delete('added');
  history.replaceState(null,'',location.pathname+(p.size?'?'+p:'')+location.hash)}
const d=home&&get();if(d){if(d.sent){delete d.sent;put(d)}
  while(all().length<d.rows.length)addRow();
  d.rows.forEach((v,i)=>{const x=all()[i];N.forEach((n,k)=>g(x,n).value=v[k]||'');
    if(!val(x,'typed'))g(x,'typed').value=phrase(x);if(!val(x,'item'))ask(x,'typed');prev(x)});
  if(d.items){box.value=d.items;box.closest('details').open=true}
  document.getElementById('kept').hidden=false}
const fresh=document.getElementById('fresh');if(fresh)fresh.addEventListener('click',()=>{put(null);location.reload()});
const form=rows.closest('form');form.addEventListener('input',save);
form.addEventListener('submit',()=>{const x=get();if(x&&(home||touched||x.sent))put({...x,sent:1})})})()</script>""")
# On a result page: the list that was sent has arrived, so its draft goes.
DRAFT_DONE = ("<script>try{if((JSON.parse(localStorage.getItem('" + DRAFT + "'))||{}).sent)localStorage.removeItem('"
              + DRAFT + "')}catch(e){}</script>")
