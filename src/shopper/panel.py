"""The parts of the app that make Telegram, .env and the command line optional: phone link, notifications, fees,
watches, savings, shop health, and update, restart and stop buttons."""
from __future__ import annotations

import asyncio
import json
import os
from dataclasses import replace
from datetime import datetime
from html import escape
from urllib.parse import quote

from fastapi import Body, FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from . import notify, phone, pwa
from .app import ADDING, HOUSEHOLD, App, Job
from .desktop import RESTART, UPDATE, set_autostart
from .icons import icon, shop_mark
from .report import label, page
from .stats import spending

FEE_FIELDS = (("delivery", "Delivery fee", "delivery_fee"), ("free", "Free above", "free_delivery_over"),
              ("service", "Service %", "service_fee_pct"), ("minimum", "Minimum order", "min_order"))


def when(iso: str | None) -> str:
    try:
        return datetime.fromisoformat(iso).astimezone().strftime("%d %b, %H:%M") if iso else ""
    except ValueError:
        return ""


def _money(text: str, what: str) -> float | None:
    """"35", "35.5", "EGP 1,250.00" or "35,5"; empty is None."""
    t = text.upper().replace("EGP", "").replace(" ", "")
    if not t:
        return None
    if "," in t:
        t = t.replace(",", "") if "." in t or len(t.rsplit(",", 1)[1]) == 3 else t.replace(",", ".")
    try:
        n = float(t)
    except ValueError:
        n = -1.0
    if not 0 <= n < 1_000_000:  # also refuses "nan" and "inf"
        raise HTTPException(status_code=400, detail=f"{what} must be a number, like 25 or 25.50.")
    return n


def _field(name: str, text: str, value: str) -> str:
    return f"<label>{text}<input name={name} inputmode=decimal autocomplete=off value='{escape(value)}'></label>"


def fee_row(core: App, name: str, note: str = "", fold: bool = True) -> str:
    """One shop's fee fields, folded to one line in Settings. An empty delivery fee means the fees are not known."""
    fees = core.settings.platforms[name].fees
    show = lambda x: "" if x in (None, "") else f"{x:g}"  # noqa: E731
    cells = "".join(_field(k, text, show(getattr(fees, attr)) if fees.verified and (k in ("delivery",) or getattr(fees, attr)) else "")
                    for k, text, attr in FEE_FIELDS)
    name_text = escape(label(core.settings, name))
    state = (f"<span class='state muted'>{'free delivery' if not fees.delivery_fee else f'delivery {fees.delivery_fee:g}'}</span>"
             if fees.verified else "<span class='state pick'>not known</span>")
    tag, head = ("details", "summary") if fold else ("div", "div")
    return (f"<{tag} class=feerow><{head}>{shop_mark(name, label(core.settings, name)) if fold else ''}<span class=who><b>{name_text}</b> {state}{note}</span></{head}>"
            f"<input type=hidden name=shop value='{escape(name)}'><div class=feegrid>{cells}</div></{tag}>")


def ask_fees_html(core: App, rid: str, q: str) -> str:
    """On a result: the fee fields of the shops in the plan whose fees are not known. The plan changes at once."""
    result = core.results.get(rid)
    unknown = [p for p in (result.best.platforms if result and result.best else ())
               if p in result.unverified_fees and p in core.settings.platforms]
    if not unknown:
        return ""
    return (f"<details class='choose askfees'><summary>Enter these fees now</summary><form method=post action='/fees{q}'>"
            f"<p class='muted small'>Copy them from the shop's checkout. No delivery fee: type 0. shopper keeps them and plans "
            f"again at once.</p><input type=hidden name=rid value='{escape(rid)}'>{''.join(fee_row(core, p, fold=False) for p in unknown)}"
            f"<div class=actions><button>{icon('check')}Save and plan again</button></div></form></details>")


def shops_html(core: App, q: str) -> str:
    """Every shop: does it answer, and what does it charge."""
    health = json.loads(core.store.pref("health") or "{}")
    on = [p.name for p in core.settings.platforms.values() if p.enabled and p.status != "pending"]

    def note(name: str) -> str:
        h = health.get(name)
        if not h:
            return ""
        if h["fails"]:
            return (f"<div class='small warn'>Did not answer {h['fails']} time{'s' if h['fails'] != 1 else ''} in a row"
                    f"{', last worked ' + when(h['ok']) if h['ok'] else ''}. {escape(h['error'])}</div>")
        return f"<div class='small muted'>Answered {when(h['ok'])}</div>"

    def blocked(name: str) -> str:
        said = core.adapters[name].warning() if name in core.adapters else ""
        return f"<span class='small warn'><br>{escape(said)}</span>" if said else ""

    typed = [n for n in on if not n.startswith("talabat_")]
    insta = [n for n in typed if n.startswith("instashop_")]
    typed = sorted((n for n in typed if n not in insta), key=lambda n: (core.settings.platforms[n].fees.verified, n))
    tal = [n for n in on if n.startswith("talabat_")]
    fold = lambda title, rows, n: (f"<details class=choose><summary>{title} ({n})</summary>{rows}</details>") if n else ""  # noqa: E731
    talabat = "".join(f"<p><b>{escape(label(core.settings, n))}</b>{note(n)}{blocked(n)}</p>" for n in tal)
    return (f"<h2 id=fees>{icon('truck')}Shops and fees</h2><form method=post action='/fees{q}' class=panel><p class=hint"
            f">Copy the numbers from one checkout per shop. The cheapest plan is only right when these are "
            f"right. Leave the delivery fee empty when you do not know it; type 0 when it is free.</p>"
            f"{''.join(fee_row(core, n, note(n)) for n in typed)}"
            f"{fold('Instashop shops', ''.join(fee_row(core, n, note(n)) for n in insta), len(insta))}"
            f"<div class=actions><button>{icon('check')}Save fees</button></div></form>"
            + (f"<div class=panel style='margin-top:12px'>{fold('talabat shops: fees come from talabat', talabat, len(tal))}</div>"
               if tal else ""))


def savings_html(core: App) -> str:
    s = spending(core.store.orders())
    if not s["months"]:
        return (f"<h2 id=orders>{icon('piggy-bank')}What you save</h2><div class='panel empty'><span class=tile>{icon('receipt-text')}</span><p>Nothing yet. "
                "Press <b>Done: order placed</b> under an order, then type what you really paid. shopper adds it up here.</p></div>")
    m = s["month"] or {"baskets": 0, "spent": 0.0, "saved": 0.0, "counted": 0}
    tile = lambda sign, big, small: f"<div class=stat><span class=tile>{icon(sign)}</span><div><b>{big}</b><span>{small}</span></div></div>"  # noqa: E731
    egp = lambda x: f"EGP {x:,.0f}"  # noqa: E731
    gap = (f"{s['gap_pct']:+.1f}%" if s["gap_pct"] is not None else "—")
    rows = "".join(
        f"<tr><th scope=row>{escape(label(core.settings, shop))}</th><td class='num wide'>{x['orders']}</td><td class='num wide'>{x['planned']:,.2f}</td>"
        f"<td class=num>{x['paid']:,.2f}</td><td class=num>{x['paid'] - x['planned']:+,.2f}</td></tr>"
        for shop, x in sorted(s["shops"].items(), key=lambda kv: -abs(kv[1]["paid"] - kv[1]["planned"])))
    table = (f"<div class=tablewrap><table class=plain><thead><tr><th>Shop</th><th class='num wide'>Orders</th><th class='num wide'>Plan</th>"
             f"<th class=num>Paid</th><th class=num>Difference</th></tr></thead><tbody>{rows}</tbody></table></div>"
             f"<p class='muted small'>A steady difference means the fees of that shop are wrong. Correct them in Settings.</p>") if rows else ""
    return (f"<h2 id=orders>{icon('piggy-bank')}What you save</h2><div class=panel><div class=stats>"
            + tile("piggy-bank", egp(m["saved"]), "saved this month") + tile("wallet", egp(m["spent"]), "spent this month")
            + tile("receipt-text", gap, "really paid against the plan") + tile("badge-check", egp(s["saved"]), "saved in total") + "</div>"
            f"<p class='muted small'>Saved = the whole basket at the cheapest single shop, minus what you spent. This month it counts "
            f"{m['counted']} of {m['baskets']} baskets: those with every order placed and a shop that had everything.</p>{table}</div>")


def watches_html(core: App, q: str) -> str:
    link = lambda u: u if u.startswith("http") else f"{u}{q}"  # noqa: E731
    notices = core.store.notices()
    told = (f"<h2 id=notices>{icon('bell')}What shopper told you</h2><div class=panel><ul class=list>" + "".join(
        f"<li><span><b>{escape(title)}</b><br><span class=small>{escape(body)}</span></span><span class=rowactions>"
        f"<span class='muted small'>{when(at)}</span><a class=small href='{escape(link(url))}'"
        f"{' target=_blank rel=noopener' if url.startswith('http') else ''}>Open</a></span></li>"
        for at, title, body, url, _ in notices) + "</ul></div>") if notices else ""
    rows = "".join(
        f"<li><span><b>{escape(w.query)}</b><br><span class='muted small'>"
        + (f"EGP {w.last_price:,.2f} at {escape(label(core.settings, w.last_platform or ''))}, {when(w.checked_at)}" if w.last_price
           else "No exact match seen yet")
        + (f". Tells you at EGP {w.target:,.2f}" if w.target is not None else ". Tells you when it drops")
        + f"</span></span><form method=post action='/watch/stop{q}' class=inline><input type=hidden name=id value={w.id}>"
          f"<button class=link>Stop</button></form></li>" for w in core.store.list_watches())
    return (f"<h2 id=watches>{icon('trending-down')}Watch a price</h2><div class=panel><form method=post action='/watch/add{q}' class=savelist "
            f"style='margin:0;padding:0;border:0'><label>Item, with its size<input name=what list=past required maxlength=120 "
            f"placeholder='Nescafe classic 200g' autocomplete=off></label><label>Tell me at (EGP, optional)<input name=target "
            f"inputmode=decimal autocomplete=off placeholder='any drop'></label><button>{icon('eye')}Watch</button></form>"
            f"<p class='muted small'>Checked every {core.settings.watch_interval_hours:g} hours while the PC is on.</p>"
            f"{f'<ul class=list>{rows}</ul>' if rows else ''}</div>{told}")


def app_html(core: App, q: str) -> str:
    """Settings, first panel: phone, notifications, and the program itself."""
    try:
        last = json.loads((core.settings.home / "update.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        last = None
    action = lambda name, text, cls="quiet small": (  # noqa: E731
        f"<form method=post action='/app/{name}{q}' class=inline><button class='{cls}'>{text}</button></form>")
    row = lambda sign, title, what, do, rid="": (  # noqa: E731
        f"<li{rid}><span class=tile>{icon(sign)}</span><div><b>{title}</b><p>{what}</p></div><div class=do>{do}</div></li>")
    kept = bool(core.stop and os.environ.get("SHOPPER_KEEPER"))
    updated = f" {escape(last['text'])}, {when(last['at'])}." if last else ""
    program = (row("refresh-cw", "Update", f"Gets the newest version and starts again.{updated}", action("update", "Update shopper"))
               + row("power", "Stop or restart", "After a stop, open shopper from its icon on the PC. The phone cannot start it.",
                     f"<div class=rowactions>{action('restart', 'Restart')}{action('stop', 'Stop shopper', 'link')}</div>") if kept else
               row("info", "Started by hand", "Double-click <b>Install shopper</b> in its folder once. Then it opens from an icon and updates from here.", ""))
    awake, auto = core.store.pref("keep_awake") == "1", core.store.pref("autostart")
    start = row("play", "Start with Windows", (
        "On. shopper starts hidden when you sign in, so the phone and the price watches work without opening it." if auto == "1" else
        "Off. shopper starts when you open it. Until then the phone cannot reach it, and price watches wait.")
        + (" An old start task is still there: run <code>schtasks /Delete /TN shopper /F</code> as administrator." if auto == "task" else ""),
        action("autostart", "Turn off" if auto == "1" else "Turn on")) if kept else ""
    n = len(core.store.devices())
    return (f"<h2 id=app>{icon('smartphone')}Your phone and notifications</h2><div class=panel><ul class=rows>"
            + row("smartphone", "Use shopper on your phone", "Scan one code, then open it from its own icon.",
                  f"<a class='btn' href='/phone{q}'>Set up the phone</a>")
            + f"<li id=install hidden><span class=tile>{icon('download')}</span><div><b>Install as an app</b><p>Its own window and icon on this device.</p></div>"
              "<div class=do><button type=button class='quiet small'>Install</button></div></li>"
            + f"<li><span class=tile>{icon('bell')}</span><div><b>Notifications on this device</b><p id=pushsaid role=status>When a search is ready or a "
              f"watched price drops. On for {n} device{'s' if n != 1 else ''} now.</p></div><div class=do><button type=button class='quiet small' id=pushon "
              f"data-key='{notify.public_key(core.store)}'>Turn on</button></div></li></ul></div>"
            f"<h2 id=pc>{icon('monitor')}The home PC</h2><div class=panel><ul class=rows>"
            + row("globe", "Shopping Chrome", "noon, Amazon, Instashop, talabat Mart and Carrefour are read through it. shopper opens it minimised when a search needs it. "
                  "This button brings it to the front of the PC.", action("chrome", "Open to sign in"))
            + start
            + row("moon", "Sleep", "The PC may sleep. Your phone reaches shopper only while it is awake." if not awake else
                  "The PC stays awake while it is plugged in. Closing the lid still puts it to sleep.",
                  action("awake", "Let the PC sleep again" if awake else "Keep the PC awake"))
            + program + f"</ul></div>{PUSH_SCRIPT.replace('__Q__', q)}")


PUSH_SCRIPT = """<script>(()=>{const b=document.getElementById('pushon'),said=t=>document.getElementById('pushsaid').textContent=t;
const i=document.getElementById('install');let ask;addEventListener('beforeinstallprompt',e=>{e.preventDefault();ask=e;i.hidden=false});
i.querySelector('button').onclick=async()=>{ask.prompt();await ask.userChoice;i.hidden=true};
b.onclick=async()=>{if(!('serviceWorker' in navigator)||!('PushManager' in window)||!('Notification' in window)){
said('This browser cannot show notifications here. On an iPhone, add shopper to the Home Screen first, then open it from there. On Android, open it by its https address.');return}
b.disabled=true;try{if(await Notification.requestPermission()!=='granted'){said('Notifications are blocked for shopper. Allow them in the browser settings, then press the button again.');return}
const r=await navigator.serviceWorker.ready,s=await r.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:b.dataset.key});
const a=await fetch('/notify/on__Q__',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(s)});
said(a.ok&&(await a.json()).sent?'On. A test notification is on its way.':'Saved, but the test notification could not be sent. Check the PC\\'s internet connection.')}
catch(e){said('Could not turn them on: '+e.message)}finally{b.disabled=false}}})()</script>"""


def register(api: FastAPI, core: App, check, q) -> None:
    def show(title: str, body: str, header: str, t: str | None, status: int = 200) -> HTMLResponse:
        return HTMLResponse(pwa.add_head(page(title, body, header), t), status_code=status)

    @api.get("/ping")
    async def ping():
        return {"app": "shopper", "boot": core.boot}

    # --- a search in progress ---
    def job_of(jid: str) -> Job:
        job = core.jobs.get(jid)
        if job is None:
            raise HTTPException(status_code=410, detail="shopper restarted during this search. Your list is still on the home "
                                "page: press Compare prices again.")
        return job

    def progress(job: Job) -> dict:
        waiting = [label(core.settings, p) for p, n in job.shops.items() if n < len(job.lines)]
        return {"answered": job.answered, "shops": len(job.shops), "found": job.found, "error": job.error,
                "steps": sum(min(n, len(job.lines)) for n in job.shops.values()), "of": max(len(job.shops) * len(job.lines), 1),
                "waiting": waiting[:4], "more": max(len(waiting) - 4, 0), "url": f"/r/{job.rid}" if job.rid else None}

    @api.get("/wait/{jid}/state")
    async def wait_state(jid: str, t: str | None = Query(None)):
        import time

        check(t)
        job = job_of(jid)
        job.watched = time.monotonic()
        return progress(job)

    @api.get("/wait/{jid}", response_class=HTMLResponse)
    async def wait(jid: str, t: str | None = Query(None)):
        check(t)
        job = job_of(jid)
        if job.rid:
            return RedirectResponse(f"/r/{job.rid}{q(t)}", status_code=303)
        p = progress(job)
        lines = "".join(f"<li><span>{escape(x)}</span><span class='muted small' data-line>{n} prices</span></li>"
                        for x, n in zip(job.lines, job.found))
        slow = ("<p class='muted small'>A slow shop (Instashop, talabat Mart, Carrefour) is searched only while it can still beat the plan, so the search can end before "
                "all shops are finished.</p>" if not job.of and any(core.adapters[s].slow for s in job.shops if s in core.adapters) else "")
        body = (f"<div class='panel plan'><p class=lead><b id=answered>{p['answered']} of {p['shops']}</b> shops finished</p>"
                f"<progress id=bar max={p['of']} value={p['steps']}></progress><p class='muted small' id=waiting role=status></p>"
                f"<ul class=list>{lines}</ul>{slow}<p class=small>You can close this page or lock the phone. The search goes on, and the "
                f"result is under <b>Orders</b>. With notifications on, shopper tells you.</p></div>"
                f"<script>(()=>{{const $=i=>document.getElementById(i),tick=async()=>{{let s;try{{const r=await fetch('/wait/{jid}/state{q(t)}');"
                f"if(r.status==410){{location.reload();return}}s=await r.json()}}catch(e){{$('waiting').textContent='The PC does not answer. Trying again…';return}}"
                f"if(s.url){{location.replace(s.url+'{q(t)}');return}}if(s.error){{clearInterval(timer);$('waiting').textContent=s.error;$('waiting').className='warn';return}}"
                f"$('answered').textContent=s.answered+' of '+s.shops;$('bar').value=s.steps;"
                f"$('waiting').textContent=s.waiting.length?'Waiting for '+s.waiting.join(', ')+(s.more?' and '+s.more+' more':''):'Working out the cheapest plan…';"
                f"document.querySelectorAll('[data-line]').forEach((e,i)=>e.textContent=s.found[i]+' prices')}};"
                f"const timer=setInterval(tick,1000);document.addEventListener('visibilitychange',()=>document.hidden||tick());tick()}})()</script>")
        return show("Searching", body, "<h1>Searching the shops</h1><p>Prices come in shop by shop.</p>", t)

    # --- fees and real totals ---
    @api.post("/fees")
    async def fees(shop: list[str] = Form([]), delivery: list[str] = Form([]), free: list[str] = Form([]),
                   service: list[str] = Form([]), minimum: list[str] = Form([]), rid: str = Form(""),
                   t: str | None = Query(None)):
        check(t)
        columns = (shop, delivery, free, service, minimum)
        if len({len(c) for c in columns}) != 1:
            raise HTTPException(status_code=400, detail="Part of the form was missing. Go back and try again.")
        changes = []
        for name, *typed in zip(*columns):  # read every row before saving any
            p = core.settings.platforms.get(name)
            if p is None:
                raise HTTPException(status_code=400, detail="That shop is not in the list any more.")
            d, f, s, m = (_money(x, f"{p.label}, {text}") for x, (_, text, _) in zip(typed, FEE_FIELDS))
            if d is None:
                if f is not None or s is not None or m is not None:
                    raise HTTPException(status_code=400, detail=f"{p.label}: fill in the delivery fee too. Type 0 when it is free.")
                if p.fees.verified:
                    changes.append((name, None))
                continue
            new = replace(p.fees, delivery_fee=d, free_delivery_over=f, service_fee_pct=s or 0.0, min_order=m or 0.0, verified=True)
            if new != p.fees:
                changes.append((name, new))
        for name, new in changes:
            core.set_fees(name, new)
        if rid and core.replan(rid):
            return RedirectResponse(f"/r/{quote(rid)}{q(t)}#plan", status_code=303)
        return RedirectResponse(f"/{q(t)}#fees", status_code=303)

    @api.post("/r/{rid}/paid")
    async def paid(rid: str, shop: str = Form(...), paid: str = Form(""), t: str | None = Query(None)):
        check(t)
        if not core.set_paid(rid, shop, _money(paid, "What you paid")):
            raise HTTPException(status_code=410, detail="This order is not ticked as placed any more.")
        return RedirectResponse(f"/r/{rid}{q(t)}#plan", status_code=303)

    # --- watches and notices ---
    @api.post("/watch/{action}")
    async def watch(action: str, what: str = Form(""), target: str = Form(""), id: int = Form(-1), t: str | None = Query(None)):
        check(t)
        if action == "add" and what.strip():
            query = " ".join(what.split())[:120]
            wid = core.store.add_watch(HOUSEHOLD, query, _money(target, "The price"))
            await asyncio.wait({core.background(core.price_watch(wid, query))}, timeout=1)  # the first price can come later
        elif action == "stop":
            w = next((w for w in core.store.list_watches() if w.id == id), None)
            if w:
                core.store.delete_watch(w.chat_id, id)
        else:
            raise HTTPException(status_code=400, detail="Type the item to watch.")
        return RedirectResponse(f"/{q(t)}#watches", status_code=303)

    @api.post("/notices/seen")
    async def seen(t: str | None = Query(None)):
        check(t)
        core.store.see_notices()
        return {"ok": True}

    @api.post("/notify/on")
    async def notify_on(sub: dict = Body(...), t: str | None = Query(None)):
        check(t)
        keys = sub.get("keys") or {}
        endpoint, p256dh, auth = str(sub.get("endpoint", "")), str(keys.get("p256dh", "")), str(keys.get("auth", ""))
        try:
            if not endpoint.startswith("https://"):
                raise ValueError("endpoint")
            notify.encrypt(b"", p256dh, auth)  # refuses keys that are not real
        except Exception as e:
            raise HTTPException(status_code=400, detail="The browser gave no usable address for notifications.") from e
        core.store.add_device(endpoint, p256dh, auth)
        sent = await notify.send(core.store, "Notifications are on", "shopper tells you here when a search is ready or a price drops.",
                                 f"/{q(t)}")
        return {"sent": sent}

    # --- the phone ---
    @api.get("/phone", response_class=HTMLResponse)
    async def phone_page(request: Request, said: str = Query(""), t: str | None = Query(None)):
        check(t)
        p = await asyncio.to_thread(phone.state, core.settings.web_port)
        done = lambda ok, n: f"<b class=stepno{' data-ok' if ok else ''}>{'✓' if ok else n}</b>"  # noqa: E731
        if p.url:
            core.settings.web_base_url = p.url
        link = f"{p.url}/{q(t)}" if p.url else ""
        said_html = ""
        if said and not p.url:
            asks = said.startswith("https://login.tailscale.com/")
            said_html = ("<p class=notice><b>One more click.</b> " + (f"Tailscale asks you to allow https once: <a href='{escape(said)}' "
                         "target=_blank rel=noopener>allow it here</a>, then press the button again." if asks else
                         f"Tailscale said: {escape(said)}<br>If it says access is denied, open the Start menu, type <b>cmd</b>, choose "
                         f"<b>Run as administrator</b>, and run <code>tailscale serve --bg {core.settings.web_port}</code>.") + "</p>")
        steps = (
            f"<li>{done(p.installed, 1)}<div><b>Tailscale on this PC.</b> A free private link between your own devices. "
            + ("Installed." if p.installed else "<a href='https://tailscale.com/download' target=_blank rel=noopener>Download it</a>, install it "
               "and sign in, then reload this page.") + "</div></li>"
            f"<li>{done(p.signed_in, 2)}<div><b>Signed in.</b> " + ("Yes." if p.signed_in else "Click the Tailscale icon near the clock and "
               "sign in.") + "</div></li>"
            f"<li>{done(bool(p.url), 3)}<div><b>Phone link on.</b> " + (f"{escape(p.url)}" if p.url else
               f"<form method=post action='/phone/on{q(t)}' class=inline><button class=small{'' if p.signed_in else ' disabled'}>Turn on the phone link"
               f"</button></form>") + "</div></li>"
            f"<li>{done(False, 4)}<div><b>Tailscale on your phone.</b> Install it from the Play Store or App Store. Sign in with the same account "
            "and turn it on.</div></li>")
        code = ""
        if link:
            code = (f"<li>{done(False, 5)}<div><b>Scan this with the phone's camera.</b><div class=qr>{phone.qr_svg(link)}</div>"
                    f"<span class='muted small'>The code holds your access key. Do not share a picture of it.</span></div></li>"
                    f"<li>{done(False, 6)}<div><b>Put it on the Home Screen.</b> Android, Chrome: menu ⋮, then <b>Install app</b>. "
                    f"iPhone, Safari: Share, then <b>Add to Home Screen</b>. Then open shopper from its icon.</div></li>")
        return show("Use shopper on your phone", f"<div class='panel plan'>{said_html}<ol class=setup>{steps}{code}</ol></div>",
                    "<h1>Use shopper on your phone</h1><p>Do this once, on the PC. After that you open shopper from its icon on the "
                    "phone, at home or outside.</p>", t)

    @api.post("/phone/on")
    async def phone_on(t: str | None = Query(None)):
        check(t)
        ok, said = await asyncio.to_thread(phone.turn_on, core.settings.web_port)
        return RedirectResponse(f"/phone{q(t)}" + ("" if ok else f"{'&' if t else '?'}said={quote(said)}"), status_code=303)

    # --- the program ---
    @api.post("/app/{action}")
    async def control(action: str, t: str | None = Query(None)):
        check(t)
        if action == "awake":
            core.store.set_pref("keep_awake", "0" if core.store.pref("keep_awake") == "1" else "1")
            return RedirectResponse(f"/{q(t)}#pc", status_code=303)
        if action == "autostart":
            on = core.store.pref("autostart") != "1"
            try:
                done = await asyncio.to_thread(set_autostart, core.settings.home, on)
            except Exception as e:
                raise HTTPException(status_code=409, detail=f"Windows did not allow the change: {e}") from e
            core.store.set_pref("autostart", "1" if on else "0" if done else "task")
            return RedirectResponse(f"/{q(t)}#pc", status_code=303)
        if action == "chrome":
            from .browser import open_shopping_chrome
            url = core.browser.cdp_url if core.browser else ""
            if not (url and await open_shopping_chrome(url, "https://www.noon.com/egypt-en/")):
                raise HTTPException(status_code=409, detail="shopper could not open Shopping Chrome. Google Chrome must be installed on "
                                    "the PC, and BROWSER_CDP_URL must be set in .env.")
            return RedirectResponse(f"/{q(t)}#pc", status_code=303)
        if action not in ("restart", "update", "stop") or not (core.stop and os.environ.get("SHOPPER_KEEPER")):
            raise HTTPException(status_code=404)
        filling = [v for v in (*core.push_log.values(), *core.shop_pushes.values()) if v and v[0] in ADDING]
        if filling or any(j.running for j in core.jobs.values()):
            raise HTTPException(status_code=409, detail="shopper is still searching or filling a cart. Wait until it is done, then try again.")
        code = {"restart": RESTART, "update": UPDATE, "stop": 0}[action]
        asyncio.get_running_loop().call_later(0.5, core.stop, code)  # after this answer is on its way
        if action == "stop":
            return show("Stopped", "<div class='panel plan'><p>Your lists and results are saved. Open shopper from its icon on the PC to "
                        "start it again. Until then the phone cannot reach it.</p></div>", "<h1>shopper stopped</h1>", t)
        text = "Getting the newest version. This can take a few minutes." if action == "update" else "This takes a few seconds."
        return show("One moment", f"<div class='panel plan'><progress></progress><p id=said role=status>{text}</p></div><script>(()=>{{"
                    f"const t0=Date.now(),go=async()=>{{try{{const r=await(await fetch('/ping',{{cache:'no-store'}})).json();"
                    f"if(r.boot!=='{core.boot}'){{location.replace('/{q(t)}#pc');return}}}}catch(e){{}}"
                    f"if(Date.now()-t0>600000){{document.getElementById('said').textContent='shopper did not come back. Open it from its icon on the PC.';return}}"
                    f"setTimeout(go,1000)}};setTimeout(go,1500)}})()</script>",
                    f"<h1>{'Updating' if action == 'update' else 'Restarting'} shopper</h1>", t)

