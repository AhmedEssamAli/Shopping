"""The page "What shopper remembers": every answer to "Which one do you mean?", with Forget for one of them, Forget for all
of them, and Undo. Reached from Settings and from the question itself."""
from __future__ import annotations

import sqlite3
from datetime import timedelta
from html import escape
from urllib.parse import quote

from fastapi import FastAPI, Form, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse

from . import pwa
from .app import App
from .icons import icon, item_icon_name
from .memory import OLD_DAYS
from .models import now_utc
from .panel import when
from .report import label, page
from .stats import questions

PAGE = 60  # lines drawn at once; the filter finds the rest


def _n(k: int, what: str) -> str:
    return f"{k} {what}{'' if k == 1 else 's'}"


def _form(action: str, q: str, text: str, fields: dict[str, str], cls: str = "link", sign: str = "", name: str = "") -> str:
    hidden = "".join(f"<input type=hidden name={k} value='{escape(str(v))}'>" for k, v in fields.items())
    aria = f" aria-label='{escape(name)}'" if name else ""
    return f"<form method=post action='/memory/{action}{q}' class=inline>{hidden}<button class='{cls}'{aria}>{icon(sign) if sign else ''}{escape(text)}</button></form>"


def undo_html(core: App, q: str) -> str:
    last = core.memory.last_forgotten()
    if not last:
        return ""
    return (f"<div class='notice undo' role=status>{icon('undo-2')}<span><b>Forgotten: {escape(last[2])}</b> ({when(last[1])}). "
            f"{_form('undo', q, 'Bring it back', {'number': last[0]})}</span></div>")


def summary_row(core: App, q: str) -> str:
    """The line in Settings."""
    k = core.memory.learned()
    n = len(core.memory.everything())
    said = (f"{_n(n, 'item')} with an answer from you, {_n(k['rejects'], 'rejected product')}, {_n(k['avoid'], 'avoided word')}. "
            "Forget one, or start again." if n or k["avoid"] else "Nothing yet. It fills when you answer \"Which one do you mean?\".")
    return (f"<h2 id=memory>{icon('badge-check')}What shopper remembers</h2><div class=panel><ul class=rows><li><span class=tile>{icon('history')}</span>"
            f"<div><b>Your product choices</b><p>{said}</p></div><div class=do><a class='btn' href='/memory{q}'>Open and clear</a></div></li></ul></div>")


def _row(core: App, e: dict, q: str, old: str) -> str:
    picks, line = e["picks"], escape(e["line"])
    group = next((p for p in picks if not p["shop"]), None)
    pic = next((p["image"] for p in picks if p["image"]), "")
    photo = (f"<img class=thumb src='{escape(pic)}' alt='' loading=lazy decoding=async referrerpolicy=no-referrer onerror='this.remove()'>" if pic else
             f"<div class='thumb nophoto'>{icon(item_icon_name(e['line']))}</div>")
    names = [escape(label(core.settings, p["shop"])) for p in picks if p["shop"]]
    shops = ", ".join(names[:3]) + (f" and {_n(len(names) - 3, 'more shop')}" if len(names) > 3 else "")
    parts = []
    if group:
        parts.append(f"<p><b>Any {escape(group['name'])}</b>, the cheapest</p>")
    elif picks:
        first = picks[0]
        name = f"<a href='{escape(first['url'])}' target=_blank rel=noopener>{escape(first['name'])}</a>" if first["url"] else escape(first["name"])
        cost = f". Lowest price then: EGP {first['price']:,.2f}" if first["price"] else ""
        parts.append(f"<p><b>{name}</b></p><p class='muted small'>Known at {shops}{cost}</p>")
    if e["any"]:
        parts.append("<p><b>Any product that fits</b>, the cheapest</p>")
    if e["seconds"]:
        parts.append(f"<p class=small>{icon('arrow-right-left')} If it is missing: {escape(e['seconds'][0]['name'])}</p>")
    if e["rejects"]:
        rows = "".join(f"<li><span>{escape(r['name'])} <span class='muted small'>{escape(label(core.settings, r['shop']))}</span></span>"
                       + _form("allow", q, "Allow again", {"key": e["key"], "shop": r["shop"], "id": r["id"]}, name=f"Allow {r['name']} again") + "</li>"
                       for r in e["rejects"])
        parts.append(f"<details class=choose><summary>{_n(len(e['rejects']), 'product')} you turned down</summary><ul class=list>{rows}</ul></details>")
    stale = " <span class='flag close'>old, check it</span>" if e["at"] and e["at"] < old and (picks or e["any"]) else ""
    date = f"<span class='muted small'>{when(e['at'])}</span>" if e["at"] else ""
    return (f"<li data-text='{escape((e['line'] + ' ' + ' '.join(p['name'] for p in picks)).lower())}'>{photo}<div class=what><h3>{line}</h3>{''.join(parts)}"
            f"<p>{date}{stale}</p></div><div class=do>{_form('forget', q, 'Forget', {'key': e['key']}, 'quiet small', 'trash-2', 'Forget ' + e['line'])}</div></li>")


FILTER = """<script>(()=>{const f=document.getElementById('find'),L=[...document.querySelectorAll('.remembered>li')],m=document.getElementById('restof');
const show=()=>{const w=f.value.toLowerCase().trim();let n=0;L.forEach((x,i)=>{const on=w?x.dataset.text.includes(w):i<__N__;x.hidden=!on;n+=on});
m.textContent=w?(n?'':'Nothing remembered with that name.'):L.length>__N__?'The newest __N__ are shown. Type a name to find another one.':''};
f.addEventListener('input',show);show()})()</script>""".replace("__N__", str(PAGE))


def register(api: FastAPI, core: App, check, q) -> None:
    def back(t: str | None, said: str = "") -> RedirectResponse:
        return RedirectResponse(f"/memory{q(t)}" + (f"{'&' if q(t) else '?'}said={quote(said)}" if said else ""), status_code=303)

    @api.get("/memory", response_class=HTMLResponse)
    async def memory(said: str = Query(""), t: str | None = Query(None)):
        check(t)
        all_, qs = core.memory.everything(), q(t)
        words, learned = core.memory.avoided(), core.memory.learned()
        old = (now_utc() - timedelta(days=OLD_DAYS)).isoformat()
        note = {"stale": "Nothing changed: that was already done.", "backup": "Nothing was cleared, because the safety copy could not be saved. "
                "Check that the backup folder exists and that the disk has space."}.get(said, "")
        body = (f"<p class=notice role=alert>{icon('circle-alert')}<span>{note}</span></p>" if note else "") + undo_html(core, qs)
        find = (f"<label class=find>Find an item<input id=find type=search autocomplete=off placeholder='milk'></label>" if len(all_) > 8 else "<input id=find hidden>")
        rows = "".join(_row(core, e, qs, old) for e in all_)
        body += (f"<h2>{icon('badge-check')}Your answers</h2><div class=panel>" + (f"{find}<ul class=remembered>{rows}</ul><p class='muted small' id=restof></p>{FILTER}" if all_ else
                 "<p class=muted>Nothing yet. When several products fit a line, shopper asks \"Which one do you mean?\". Your answers appear here.</p>") + "</div>")
        if words:
            chips = "".join(_form("word", qs, w, {"word": w}, "chip", "x", f"Stop avoiding {w}") for w in words)
            body += (f"<h2>{icon('ban')}Words you avoid</h2><div class=panel><p class=hint>You passed these over twice and never chose them, so a product "
                     f"with such a word is no exact match. Tap a word to allow it again.</p><div class=chips>{chips}</div></div>")
        answers = core.learner.answers
        if all_ or words or answers:
            n = len(all_)
            level = lambda name, title, what, button: (  # noqa: E731
                f"<details class='choose clear'><summary>{title}</summary><p>{what}</p>{_form('clear', qs, button, {'what': name}, 'no', 'trash-2')}</details>")
            body += (f"<h2>{icon('trash-2')}Start again</h2><div class=panel><p class=hint>If only some answers are wrong, forget those above. That costs you fewer "
                     f"questions. Prices, orders, lists and your other replacement rules stay.</p>"
                     + (level("choices", "Forget all choices", f"Clears {_n(n, 'item')}: products, second choices, \"not this\" and \"any of these\". shopper "
                              "asks again at the next comparison. Avoided words and what the matching learned stay.", f"Forget {_n(n, 'item')}") if n else "")
                     + level("learned", "Forget all choices and everything learned", f"Also clears {_n(len(words), 'avoided word')} and the "
                             f"model trained on {_n(answers, 'answer')}. shopper is as on the first day.", "Forget everything")
                     + "<p class='muted small'>A copy of the database is saved first, and you can bring it back on this page.</p></div>")
        events = core.store.events()
        since = (now_utc() - timedelta(days=30)).isoformat()
        now, before = questions(events, since), questions(events, "", since)
        count = ("Not counted yet. The count starts with your next comparison." if now is None and before is None else
                 f"{'No comparison' if now is None else f'{now:g} per comparison'} in the last 30 days" + (f", {before:g} before." if before is not None else "."))
        body += f"<h2>{icon('circle-help')}How often shopper asks</h2><div class=panel><p>{count}</p></div>"
        body += f"<nav class=actionbar><a class=go href='/{qs}'>{icon('arrow-left')}Back to shopper</a></nav>"
        header = (f"<h1>What shopper remembers</h1><p>{_n(len(all_), 'item')} with an answer from you, {_n(learned['rejects'], 'rejected product')}, "
                  f"{_n(len(words), 'avoided word')}.</p>")
        return HTMLResponse(pwa.add_head(page("What shopper remembers", body, header), t))

    @api.post("/memory/{action}")
    async def change(action: str, key: str = Form(""), shop: str = Form(""), id: str = Form(""), word: str = Form(""), what: str = Form(""),
                     number: int = Form(-1), t: str | None = Query(None)):
        check(t)
        if action == "forget":
            ok = core.memory.forget_item(key)
        elif action == "allow":
            ok = core.memory.allow(key, shop, id)
        elif action == "word":
            ok = core.memory.allow_word(word)
        elif action == "undo":
            ok = core.memory.undo(number, core.learner)
        elif action == "clear" and what in ("choices", "learned"):
            try:
                ok = core.forget_all(what == "learned") > 0
            except (OSError, sqlite3.Error):
                return back(t, "backup")
        else:
            raise HTTPException(status_code=404)
        return back(t, "" if ok else "stale")
