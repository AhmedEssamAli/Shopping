"""Render a CompareResult as chat text (Telegram/CLI) or as an HTML comparison table."""
from __future__ import annotations

import re
from html import escape

from .adapters import Adapter
from .config import Settings
from .entry import BRANDS, TYPES
from .models import Proposal, now_utc
from .learner import confidence_label
from .memory import offer_key
from .service import CompareResult


def _per(unit: str) -> str:
    return {"ml": "L", "g": "kg"}.get(unit, "pc")


def tip_line(settings: Settings, r) -> str | None:
    t = r.tip
    if not t:
        return None
    u = _per(t.offer.size.unit)
    return (f"{t.offer.name} at {label(settings, t.offer.platform)} is {t.unit_price:,.1f}/{u} "
            f"vs {t.baseline:,.1f}/{u} (−{t.saving_pct:.0f}%)")


def snapshot_ages(result: CompareResult, older_than_min: int = 30) -> dict[str, str]:
    """Platforms whose offers were fetched well before this comparison (catalogue snapshots)."""
    out = {}
    for r in result.items:
        for p, offers in r.candidates.items():
            if offers and (result.created_at - offers[0].fetched_at).total_seconds() > older_than_min * 60:
                out[p] = offers[0].fetched_at.astimezone().strftime("%d %b %H:%M")
    return out


def age_notes(result: CompareResult, settings: Settings) -> list[str]:
    """Where prices are older than this comparison: catalogue snapshots, and prices typed in from apps."""
    out = []
    for p, t in snapshot_ages(result).items():
        cfg = settings.platforms.get(p)
        if cfg and cfg.status == "app":
            out.append(f"{label(settings, p)} prices are the ones you typed in from the app (latest {t}).")
        else:
            out.append(f"{label(settings, p)} prices are from its catalogue snapshot of {t}.")
    return out


def _egp(x: float) -> str:
    return f"EGP {x:,.2f}"


def label(settings: Settings, name: str) -> str:
    p = settings.platforms.get(name)
    return p.label if p else name


def cart_links(result: CompareResult, prop: Proposal, adapters: dict[str, Adapter]) -> dict[str, str]:
    out = {}
    for platform in prop.platforms:
        lines = [(m.offer, m.request.qty) for m in prop.assignments.values() if m.offer.platform == platform]
        link = adapters[platform].cart_link(lines) if platform in adapters else None
        if link:
            out[platform] = link
    return out


def _no_plan(result: CompareResult) -> str:
    if any(m for r in result.items for m in r.matches.values()):
        return ("No plan meets the shops' minimum orders. The prices are below; add items or allow more "
                "orders to get a plan.")
    return "No shop had an acceptable match for this list."


def _plan_lines(result: CompareResult, prop: Proposal, settings: Settings) -> list[str]:
    lines = []
    for platform in prop.platforms:
        lines.append(f"{label(settings, platform)} — {_egp(prop.subtotals[platform])} + fees {_egp(prop.fees[platform])}")
        for i, m in sorted(prop.assignments.items()):
            if m.offer.platform != platform:
                continue
            tag = "" if m.exact else " [close match]"
            if result.items[i].needs_pick:
                tag += " [choose your product]"
            lines.append(f"  • {m.request.qty} × {m.offer.name} @ {m.offer.price:,.2f}{tag}\n    {m.offer.url}")
    return lines


def to_text(result: CompareResult, settings: Settings, adapters: dict[str, Adapter], table_url: str | None = None) -> str:
    """Plain text for the CLI. Telegram uses ``to_chat``."""
    n = len(result.items)
    out = [f"{n} item{'s' if n != 1 else ''} · {settings.area_name} · searched {', '.join(label(settings, p) for p in result.platforms)}"]
    best = result.best
    if not best:
        out.append(_no_plan(result))
    else:
        names = " + ".join(label(settings, p) for p in best.platforms)
        out.append(f"\nBEST PLAN: {names} — {_egp(best.total)}")
        pending = [r.request.query for r in result.items if r.needs_pick]
        if pending:
            out.append(f"Not final: several products fit {len(pending)} line(s). Choose yours in the Full table: "
                       + "; ".join(pending))
        out += _plan_lines(result, best, settings)
        for platform, link in cart_links(result, best, adapters).items():
            out.append(f"  Cart link ({label(settings, platform)}): {link}")
        single = result.single
        if single and single is not best:
            diff = single.total - best.total
            out.append(f"\nBest single platform: {label(settings, single.platforms[0])} — {_egp(single.total)} "
                       f"({'+' if diff >= 0 else ''}{diff:,.2f} vs best plan)")
        if best.missing:
            out.append("\nNot found: " + "; ".join(result.items[i].request.query for i in best.missing))
        tips = [(r, tip_line(settings, r)) for r in result.items if r.tip]
        if tips:
            out.append("\nBetter-value packs:")
            out += [f"  • {r.request.query}: {line}\n    {r.tip.offer.url}" for r, line in tips]
    if result.unverified_fees:
        out.append("\nFees not verified (counted as 0): " + ", ".join(label(settings, p) for p in result.unverified_fees))
    for p, err in result.errors.items():
        out.append(f"Problem with {label(settings, p)}: {err}")
    out.append(f"Prices fetched {result.created_at.astimezone().strftime('%H:%M')}. Check the total in the app before paying.")
    out += age_notes(result, settings)
    if table_url:
        out.append(f"\nFull table: {table_url}")
    return "\n".join(out)


# Design: a shop's shelf edge. Prices sit on shelf labels, the cheapest exact one on the
# yellow "best price" label that supermarkets use; everything else stays quiet basil and white.
FONTS = ("<link rel=preconnect href='https://fonts.googleapis.com'><link rel=preconnect href='https://fonts.gstatic.com' crossorigin>"
         "<link rel=stylesheet href='https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700"
         "&family=Poppins:wght@500;600;700&display=swap'>")

def to_chat(result: CompareResult, settings: Settings, adapters: dict[str, Adapter], table_url: str | None = None) -> str:
    """The result for Telegram, in its HTML subset: product names are links, no bare URLs.
    Each line is complete on its own, so splitting a long message at line breaks is safe."""
    e = escape
    best = result.best
    n = len(result.items)
    if not best:
        out = [e(_no_plan(result))]
    else:
        orders = "1 order" if len(best.platforms) == 1 else f"{len(best.platforms)} orders"
        out = [f"<b>Best plan: {_egp(best.total)}</b>, {orders}"]
        pending = [r.request.query for r in result.items if r.needs_pick]
        if pending:
            out.append(f"<b>Not final.</b> Choose the product for {e('; '.join(pending))} with the buttons below.")
        for platform in best.platforms:
            out.append(f"\n<b>{e(label(settings, platform))}</b>  {_egp(best.subtotals[platform] + best.fees[platform])}"
                       f" (fees {best.fees[platform]:,.2f})")
            for i, m in sorted(best.assignments.items()):
                if m.offer.platform != platform:
                    continue
                note = "" if m.exact else " <i>close match</i>"
                if result.items[i].needs_pick:
                    note += " <i>choose below</i>"
                out.append(f"• {m.request.qty} × <a href=\"{e(m.offer.url)}\">{e(m.offer.name)}</a> — {m.line_total:,.2f}{note}")
        single = result.single
        if single and single is not best:
            diff = single.total - best.total
            out.append(f"\nOne shop only: {e(label(settings, single.platforms[0]))} {_egp(single.total)} "
                       f"({'+' if diff >= 0 else ''}{diff:,.2f})")
        if best.missing:
            out.append("Not found anywhere: " + e("; ".join(result.items[i].request.query for i in best.missing)))
        for r in result.items:
            if r.tip:
                out.append(f"Better value: <a href=\"{e(r.tip.offer.url)}\">{e(tip_line(settings, r))}</a>")
    if result.unverified_fees:
        out.append("\nFees not counted yet: " + e(", ".join(label(settings, p) for p in result.unverified_fees)))
    for p, err in result.errors.items():
        out.append(f"Problem with {e(label(settings, p))}: {e(err)}")
    out += [e(x) for x in age_notes(result, settings) if "typed in" in x]
    when = result.created_at.astimezone().strftime("%H:%M")
    out.append(f"Prices from {when}, {len(result.platforms)} shops, {n} item{'s' if n != 1 else ''}. "
               "Check the total in the app before you pay.")
    if table_url:
        out.append(f'<a href="{e(table_url)}">Open the full table</a>')
    return "\n".join(out)


CSS = """
:root{--page:#F8FAFC;--card:#FFFFFF;--ink:#0F172A;--muted:#64748B;--line:#E2E8F0;--primary:#15803D;--primary-hover:#166534;
--on-primary:#fff;--soft:#DCFCE7;--accent:#F59E0B;--on-accent:#1C1917;--accent-soft:#FEF3C7;--danger:#DC2626;--danger-bg:#FEE2E2;
--focus:#2563EB;--shadow:0 1px 2px rgba(15,23,42,.06),0 1px 3px rgba(15,23,42,.08);
--lift:0 8px 20px -6px rgba(23,23,23,.35);--lift-hover:0 14px 28px -8px rgba(23,23,23,.45);
--ui:'Inter',system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;--head:'Poppins','Inter',system-ui,sans-serif;--num:'Poppins','Inter',system-ui,sans-serif}
@media (prefers-color-scheme:dark){:root{--page:#0B1220;--card:#111827;--ink:#E2E8F0;--muted:#94A3B8;--line:#1F2937;
--primary:#22C55E;--primary-hover:#16A34A;--on-primary:#052E16;--soft:#14301F;--accent:#FBBF24;--accent-soft:#3A2A06;
--danger:#F87171;--danger-bg:#3B1515;--shadow:0 1px 2px rgba(0,0,0,.4);--lift:0 8px 20px -6px rgba(0,0,0,.6);--lift-hover:0 14px 28px -8px rgba(0,0,0,.7)}}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--page);color:var(--ink);font:16px/1.5 var(--ui)}
a{color:inherit;text-underline-offset:2px}:focus-visible{outline:3px solid var(--focus);outline-offset:2px}
.top{background:var(--card);border-bottom:1px solid var(--line)}.top .in{max-width:1152px;margin:0 auto;padding:28px 16px 40px}
.top h1{font-family:var(--head);font-size:clamp(1.875rem,3.6vw,2.75rem);line-height:1.1;font-weight:700;margin:0;letter-spacing:-.03em;max-width:22ch;text-wrap:balance}
.top p{margin:10px 0 0;color:var(--muted);font-size:16px;max-width:58ch}.top a{color:inherit}
main{max-width:1152px;margin:0 auto;padding:0 16px 64px}
h2{font-family:var(--head);font-size:24px;font-weight:700;margin:40px 0 14px;letter-spacing:-.02em;text-wrap:balance}h3{font-family:var(--head);font-size:17px;font-weight:600;margin:0}
@media (min-width:640px){h2{font-size:28px}}
.muted{color:var(--muted)}.small{font-size:13px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:20px;box-shadow:var(--shadow)}
.plan{margin-top:-20px;border-radius:24px;box-shadow:0 18px 40px -16px rgba(23,23,23,.25)}
.plan .head{display:flex;flex-wrap:wrap;align-items:center;gap:12px 16px}.plan .head h2{margin:0;flex:1 1 auto}
.tag{display:inline-flex;align-items:baseline;gap:4px;background:var(--accent-soft);color:var(--ink);font-family:var(--num);
font-weight:700;border-radius:10px;padding:4px 12px;line-height:1.1;font-variant-numeric:tabular-nums}
.tag small{font-size:.5em;font-weight:600}.tag.big{font-size:40px;padding:4px 14px}
.bag{border-top:1px solid var(--line);margin-top:14px;padding-top:12px}
.bag .row{display:flex;justify-content:space-between;gap:12px;align-items:baseline}
.bag ul{list-style:none;margin:8px 0 0;padding:0}.bag li{display:flex;justify-content:space-between;gap:12px;padding:5px 0;font-size:15px}
.bag li>span:last-child,.num{font-family:var(--num);font-size:18px;font-weight:600;white-space:nowrap;font-variant-numeric:tabular-nums}
.alt{margin-top:12px;font-size:14px}
.notice{border-left:4px solid var(--danger);background:var(--danger-bg);border-radius:4px 12px 12px 4px;padding:12px 14px;margin:18px 0 0}
.notice b{color:var(--danger)}
.shops{list-style:none;padding:0;margin:0;display:grid;gap:8px}
.shops li{display:grid;grid-template-columns:minmax(110px,1.2fr) 3fr auto;gap:12px;align-items:center;font-size:14px}
.bar{height:10px;border-radius:5px;background:var(--soft);overflow:hidden}.bar i{display:block;height:100%;background:var(--primary)}
.shops .best .bar i{background:var(--accent)}.shops .partial .bar i{background:repeating-linear-gradient(135deg,var(--muted) 0 4px,transparent 4px 8px);opacity:.5}
.line{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:20px;margin:14px 0;box-shadow:var(--shadow)}
.line>header{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 12px;margin-bottom:12px}
.qty{font-family:var(--num);font-weight:700;font-size:20px;color:var(--primary)}
.state{font-size:13px}.state.pick{color:var(--danger);font-weight:700}
.ask{font-size:13px;display:inline-flex;gap:6px;align-items:center;flex-wrap:wrap}
button.yes,button.no{padding:4px 14px;min-height:32px;font-size:13px;border-radius:12px;box-shadow:none}button.no{background:var(--danger-bg);color:var(--danger)}
button.yes:hover,button.no:hover{transform:none;box-shadow:none}button.no:hover{background:var(--danger);color:#fff}
.conf{font-size:12px;border-radius:999px;padding:1px 8px;background:var(--soft)}.conf.low{background:var(--danger-bg);color:var(--danger)}
.conf.high{background:var(--primary);color:var(--on-primary)}
.labels{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:10px}
.label{border:1px solid var(--line);border-radius:14px;padding:10px 12px 12px;background:var(--card)}
.label.best{background:var(--soft);border:2px solid var(--primary)}.label.best .amount{color:var(--primary)}
.label.close{border-style:dashed}
.label .shop{font-size:12px;font-weight:700}.label .amount{font-family:var(--num);font-size:30px;font-weight:700;line-height:1.05}
.label .product{display:block;font-size:13px;line-height:1.3;margin-top:4px}
.flag{font-size:12px;margin-top:4px}.flag.close{color:var(--danger)}
.missing{font-size:13px;margin:10px 0 0}
img.thumb,.thumb.nophoto{display:block;width:100%;height:84px;object-fit:contain;background:#fff;border-radius:10px;margin:0 0 8px}
.thumb.nophoto{background:repeating-linear-gradient(135deg,var(--soft) 0 6px,transparent 6px 12px);opacity:.6}
img.mini{width:36px;height:36px;object-fit:contain;background:#fff;border-radius:4px;flex:none}
.withimg{display:flex;gap:10px;align-items:center;min-width:0}.withimg>span{min-width:0;overflow-wrap:anywhere}
.bag li>span:first-child{min-width:0;overflow-wrap:anywhere}main a{overflow-wrap:anywhere}
.choices{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(230px,1fr);gap:10px;overflow-x:auto;padding-bottom:6px;scroll-snap-type:x mandatory}
.choice{scroll-snap-align:start;border:1px solid var(--line);border-radius:12px;padding:14px;background:var(--card);display:flex;flex-direction:column;gap:6px}
.choice ul.sold{list-style:none;margin:0;padding:0;font-size:13px}.choice ul.sold a{color:var(--primary);font-weight:600}.choice ul.sold li{display:flex;justify-content:space-between;gap:8px;padding:3px 0;border-top:1px solid var(--line)}
.choice h3{font-size:15px;line-height:1.3}.choice h3 a{text-decoration:none}.choice .push{margin-top:auto}
details.choose{margin:10px 0 0}details.choose.pick>summary{font-family:var(--head);font-weight:600;font-size:15px;color:var(--ink)}
details.choose>.choices{margin-top:10px}details.choose summary{cursor:pointer;font-size:14px;color:var(--muted)}
form.inline{display:inline;margin:0}
button{font:inherit;font-size:16px;font-weight:600;border:2px solid transparent;border-radius:12px;min-height:48px;padding:10px 26px;background:var(--primary);color:var(--on-primary);cursor:pointer;box-shadow:var(--lift);transition:transform .2s ease-out,box-shadow .2s ease-out,background-color .2s}
button:hover{background:var(--primary-hover);transform:translateY(-2px);box-shadow:var(--lift-hover)}button:active{transform:none}
@media (prefers-reduced-motion:reduce){button,button:hover{transform:none;transition:none}}
button.link{background:none;color:inherit;padding:2px 0;min-height:0;border:0;box-shadow:none;font-weight:500;font-size:13px;text-decoration:underline;opacity:.75}
button.link:hover{transform:none;box-shadow:none;background:none;opacity:1}
.saving{margin:8px 0 0;padding:8px 12px;border-radius:10px;background:var(--soft);font-size:15px}
.actionbar{display:none}
@media (max-width:720px){main{padding-bottom:84px}.actionbar{display:flex;gap:10px;position:fixed;left:0;right:0;bottom:0;
padding:10px 16px calc(10px + env(safe-area-inset-bottom));background:var(--card);border-top:1px solid var(--line);z-index:5}
.actionbar a{flex:1;text-align:center;padding:13px;border-radius:12px;border:2px solid var(--primary);color:var(--primary);font-weight:600;text-decoration:none}
.actionbar a.go{background:var(--primary);color:var(--on-primary);box-shadow:var(--lift)}}
.notes{margin-top:28px;font-size:13px}.notes p{margin:4px 0}.warn{color:var(--danger)}
textarea{width:100%;min-height:180px;font:inherit;padding:14px;border-radius:14px;border:2px dashed var(--line);background:var(--card);color:var(--ink)}
textarea:focus{border-color:var(--primary);outline:none}
.itemrow{display:grid;grid-template-columns:2fr 1.3fr 1.2fr 1.5fr .8fr 1.2fr;gap:8px;margin-bottom:10px;padding:10px;
border:1px solid var(--line);border-radius:12px;background:var(--page)}
.itemrow label{display:flex;flex-direction:column;gap:3px;font-size:12px;font-weight:600;color:var(--muted);min-width:0}
.itemrow label b{color:var(--danger)}
.itemrow input,.itemrow select,input[type=text]{font:inherit;font-size:15px;font-weight:400;min-width:0;width:100%;min-height:44px;padding:9px 12px;
border-radius:12px;border:1px solid var(--line);background:var(--card);color:var(--ink)}
.itemrow input:focus,.itemrow select:focus{border-color:var(--primary);outline:2px solid var(--soft)}
.sizebox{display:grid;grid-template-columns:1fr 70px;gap:4px}
.itemrow .preview{grid-column:1/-1;margin:0;font-size:13px;color:var(--muted)}.itemrow .preview b{color:var(--ink)}
@media (max-width:620px){.itemrow{grid-template-columns:1fr 1fr}.itemrow label:first-child{grid-column:1/-1}}
.fields{display:flex;flex-wrap:wrap;gap:6px;margin:-2px 0 10px;font-size:13px}
.fields span{background:var(--card);border:1px solid var(--line);border-radius:999px;padding:2px 10px}
.fields i{font-style:normal;color:var(--muted);margin-right:4px}.fields .open{opacity:.6}
.rules{font-size:14px;line-height:1.55}.rules ol{padding-left:20px;margin:6px 0}.rules li{margin:3px 0}
.guide{display:grid;grid-template-columns:auto 1fr;gap:4px 12px;margin:8px 0;font-size:14px}.guide b{white-space:nowrap}
select{font:inherit;max-width:100%;min-height:44px;padding:8px 12px;border-radius:12px;border:1px solid var(--line);background:var(--card);color:var(--ink)}
input[type=number]{font:inherit;width:4em;padding:4px 6px;border-radius:8px;border:1px solid var(--line);background:var(--card);color:var(--ink)}
code{font-size:.9em;background:var(--soft);padding:1px 5px;border-radius:4px}
.actions{display:flex;flex-wrap:wrap;gap:10px;margin-top:14px}button.quiet{background:transparent;color:var(--primary);border-color:var(--primary);box-shadow:none}
button.quiet:hover{background:var(--primary);color:var(--on-primary);box-shadow:none}
.chips{display:flex;flex-wrap:wrap;gap:8px}.chip{background:var(--card);color:var(--ink);border:1px solid var(--line);box-shadow:none;
border-radius:12px;min-height:36px;padding:6px 14px;font-weight:500;font-size:14px}.chip:hover{background:var(--soft);color:var(--ink);box-shadow:none}.chip:disabled{opacity:.45}
ul.list{list-style:none;margin:0;padding:0}ul.list li{display:flex;justify-content:space-between;align-items:baseline;gap:12px;
padding:8px 0;border-bottom:1px solid var(--line)}ul.list li:last-child{border-bottom:0}
@media (max-width:520px){.top h1{font-size:24px}.tag.big{font-size:34px}.shops li{grid-template-columns:1fr auto}.shops .bar{grid-column:1/-1;order:3}}
@media (prefers-reduced-motion:no-preference){.label.best{animation:pop .5s ease-out 1}@keyframes pop{from{transform:scale(.96)}to{transform:none}}}
/* quantity stepper: − n + */
.stepper{display:inline-flex;align-items:center;border:1px solid var(--line);border-radius:12px;background:var(--card);overflow:hidden}
.stepper button{min-height:40px;min-width:44px;padding:0;border:0;border-radius:0;box-shadow:none;background:transparent;color:var(--primary);font-size:22px;line-height:1}
.stepper button:hover{background:var(--soft);transform:none;box-shadow:none;color:var(--primary)}
.stepper input{width:3.2em;min-height:40px;border:0;border-inline:1px solid var(--line);text-align:center;font:600 16px var(--num);background:transparent;color:var(--ink)}
.stepper+.qty{display:none}
.itemrow .stepper{display:grid;grid-template-columns:38px minmax(0,1fr) 38px;width:100%}
.itemrow .stepper button{min-width:0}
.itemrow .stepper input{border:0;border-inline:1px solid var(--line);border-radius:0;min-height:42px;padding:0;outline:0}
.listline{display:flex;gap:14px;align-items:flex-start;min-width:0}.listline>span{min-width:0;overflow-wrap:anywhere;padding-top:8px}
.line>header .link{margin-left:auto}
/* order limit: 1 shop / up to 2 / up to 3 */
.segment{display:flex;flex-wrap:wrap;gap:8px;margin:-8px 0 28px;position:relative;z-index:1}
.segment form{flex:1 1 150px}.segment button{width:100%;display:flex;flex-direction:column;align-items:flex-start;gap:2px;
background:var(--card);color:var(--ink);border:2px solid var(--line);box-shadow:var(--shadow);padding:10px 16px;text-align:left}
.segment button small{font-weight:500;color:var(--muted);font-size:13px}.segment button:hover{background:var(--soft);color:var(--ink)}
.segment button.on{border-color:var(--primary);background:var(--soft)}.segment button.on small{color:var(--primary)}
/* a line's fields: tap to adjust and search again */
details.adjust{margin:-2px 0 12px}details.adjust>summary{list-style:none;cursor:pointer;display:flex;flex-wrap:wrap;gap:6px;align-items:center}
details.adjust>summary::-webkit-details-marker{display:none}details.adjust>summary .fields{margin:0}
details.adjust .edit{font-size:13px;font-weight:600;color:var(--primary);text-decoration:underline;text-underline-offset:2px}
details.adjust[open] .edit{color:var(--muted)}details.adjust form{margin-top:10px}.adjust .droprow{display:none}
.notice.small{font-size:14px;margin:10px 0}
/* filters and the one-shop table */
details.filters{margin:-8px 0 26px}details.filters>summary{cursor:pointer;font-size:16px}details.filters form{margin-top:12px}
.fgrid{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}
fieldset{border:1px solid var(--line);border-radius:12px;padding:10px 12px;margin:0 0 12px}legend{font-weight:600;font-size:14px;padding:0 4px}
label.check{display:flex;gap:8px;align-items:center;padding:4px 0;font-size:15px}label.check input{width:18px;height:18px;accent-color:var(--primary)}
fieldset.brands{display:flex;flex-wrap:wrap;gap:4px 16px}fieldset.brands legend{width:100%}
.lead{margin:0 0 12px;font-size:15px}.tablewrap{overflow-x:auto}
table.oneshop{width:100%;border-collapse:collapse;font-size:14px}table.oneshop th,table.oneshop td{text-align:left;padding:10px 8px;border-top:1px solid var(--line);vertical-align:top}
table.oneshop thead th{border-top:0;color:var(--muted);font-weight:600;font-size:13px}table.oneshop td.num{text-align:right;white-space:nowrap}
table.oneshop tbody th{font-weight:600}table.oneshop tbody th .link{display:block;margin-top:2px}table.oneshop tr.full th{color:var(--primary)}
table.oneshop details summary{cursor:pointer;color:var(--danger);font-size:13px}table.oneshop ul{margin:4px 0 0;padding-left:18px;font-size:13px}
.okay{color:var(--primary);font-size:13px;font-weight:600}details.notes summary{cursor:pointer}
@media (max-width:620px){table.oneshop thead{display:none}table.oneshop tr{display:grid;grid-template-columns:1fr auto;gap:2px 10px;padding:10px 0;border-top:1px solid var(--line)}
table.oneshop th,table.oneshop td{border:0;padding:0}table.oneshop td:nth-child(4),table.oneshop td:nth-child(5){display:none}
table.oneshop td:last-child{grid-column:1/-1}}
/* order cards: one per shop, numbered */
.orders{display:grid;gap:14px;margin-top:16px}@media (min-width:900px){.orders{grid-template-columns:repeat(auto-fit,minmax(340px,1fr))}}
.order{border:1px solid var(--line);border-radius:16px;padding:16px 18px;background:var(--card)}
.order>header{display:flex;justify-content:space-between;align-items:center}.order .eyebrow{margin-bottom:6px}
.order .row{display:flex;justify-content:space-between;gap:12px;align-items:baseline}
.order ul{list-style:none;margin:10px 0 0;padding:0}.order li{display:flex;justify-content:space-between;gap:12px;padding:6px 0;
border-top:1px solid var(--line);font-size:15px}.order li>span:last-child{font-family:var(--num);font-weight:600;white-space:nowrap}
.order.done{border-color:var(--primary);background:var(--soft)}.ok{font-size:13px;font-weight:700;color:var(--primary)}
.progress{margin:14px 0 0;font-size:15px}
.itemrow{position:relative}.itemrow .droprow{grid-column:1/-1;justify-self:end;margin-top:-4px}
a.back{align-self:center;font-size:15px;color:var(--muted)}
button.small{min-height:38px;padding:6px 16px;font-size:14px}.rowactions{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:flex-end}
.savelist{display:flex;flex-wrap:wrap;gap:10px;align-items:flex-end;margin-top:16px;padding-top:14px;border-top:1px solid var(--line)}
.savelist label{display:flex;flex-direction:column;gap:4px;font-size:13px;color:var(--muted);flex:1 1 200px}
.savelist input{font:inherit;min-height:44px;padding:8px 12px;border-radius:12px;border:1px solid var(--line);background:var(--card);color:var(--ink)}button.go{width:auto}
/* step bar: where you are in add, review, compare, order */
.steps{display:flex;flex-wrap:wrap;gap:6px 18px;list-style:none;margin:18px 0 0;padding:0;font-size:14px;color:var(--muted)}
.steps li{display:flex;align-items:center;gap:8px}.steps b{display:inline-grid;place-items:center;width:26px;height:26px;border-radius:999px;
border:2px solid var(--line);font-size:13px;font-family:var(--head)}.steps .on{color:var(--ink);font-weight:600}
.steps .on b{background:var(--primary);border-color:var(--primary);color:var(--on-primary)}.steps .done b{border-color:var(--primary);color:var(--primary)}
details.more{margin-top:10px}details.more>summary{cursor:pointer;padding:12px 0;font-weight:600;color:var(--primary)}
@media (min-width:621px){table.oneshop{table-layout:fixed}}
button[aria-busy]{opacity:.7;cursor:progress}
/* the app: tabs below on a phone, above on a laptop */
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}
.tabs{display:flex;background:var(--card);z-index:6}.tabs a{position:relative;display:flex;align-items:center;gap:8px;color:var(--muted);
font-weight:600;font-size:15px;text-decoration:none}.tabs svg{width:22px;height:22px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.tabs a[aria-current]{color:var(--primary)}.tabs .badge{position:absolute;top:4px;margin-left:16px;min-width:18px;padding:0 5px;border-radius:9px;background:var(--danger);color:#fff;font-size:11px;line-height:18px;text-align:center}
@media (min-width:721px){.tabs{position:sticky;top:0;justify-content:center;gap:28px;padding:0 16px;border-bottom:1px solid var(--line)}
.tabs a{padding:14px 4px;border-bottom:3px solid transparent}.tabs a[aria-current]{border-color:var(--primary)}[id]{scroll-margin-top:70px}}
@media (max-width:720px){.tabs{position:fixed;left:0;right:0;bottom:0;border-top:1px solid var(--line);padding-bottom:env(safe-area-inset-bottom)}
.tabs a{flex:1;flex-direction:column;gap:2px;padding:8px 0 7px;font-size:12px}body:has(.actionbar) .tabs{display:none}}
html[data-tab]:not([data-tab=shop]) .top,html[data-tab=shop] .tab:not(#tab-shop),html[data-tab=lists] .tab:not(#tab-lists),
html[data-tab=orders] .tab:not(#tab-orders),html[data-tab=prices] .tab:not(#tab-prices),html[data-tab=settings] .tab:not(#tab-settings){display:none}
.tab>h2:first-of-type{margin-top:28px}.chips.usual{margin:0 0 16px}.chip.on{border-color:var(--primary);background:var(--soft)}
a.btn{display:inline-flex;align-items:center;min-height:48px;padding:10px 26px;border-radius:12px;background:var(--primary);color:var(--on-primary);font-weight:600;text-decoration:none}
progress{width:100%;height:12px;accent-color:var(--primary)}
.feerow{padding:12px 0;border-top:1px solid var(--line)}.feegrid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px;margin-top:8px}
.feegrid label,.paid label{display:flex;flex-direction:column;gap:3px;font-size:13px;color:var(--muted)}
.feegrid input,.paid input[name=paid]{font:inherit;font-size:16px;width:100%;min-height:44px;padding:8px 12px;border-radius:12px;border:1px solid var(--line);background:var(--card);color:var(--ink)}
@media (max-width:620px){.feegrid{grid-template-columns:1fr 1fr}}
.paid{display:flex;gap:10px;align-items:flex-end;margin-top:12px;padding-top:12px;border-top:1px solid var(--line)}.paid label{flex:1}
.good,.high{display:block;font-size:13px;font-weight:600}.good{color:var(--primary)}.high{color:var(--muted)}
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:10px}.stat{background:var(--soft);border-radius:14px;padding:14px}
.stat b{display:block;font:700 24px/1.2 var(--num)}.stat span{font-size:13px}
table.plain{width:100%;border-collapse:collapse;font-size:14px}.plain th,.plain td{text-align:left;padding:8px;border-top:1px solid var(--line)}.plain .num{text-align:right;font-size:14px}@media (max-width:620px){.plain .wide{display:none}}
.listline form{flex:none}@media (max-width:620px){.listline .fields .open{display:none}}.feerow>summary{cursor:pointer}.feerow>summary .small{margin-left:18px}
.setup{list-style:none;margin:0;padding:0}.setup li{display:flex;gap:14px;padding:14px 0;border-top:1px solid var(--line)}.setup li:first-child{border:0}
.setup li>div{min-width:0;overflow-wrap:anywhere}.stepno{flex:none;display:grid;place-items:center;width:30px;height:30px;border-radius:999px;border:2px solid var(--line)}.stepno[data-ok]{background:var(--primary);border-color:var(--primary);color:var(--on-primary)}
.qr{margin:12px 0}.qr svg{max-width:100%;height:auto;border-radius:12px}
.eyebrow{display:inline-block;font-size:13px;font-weight:600;color:var(--primary);background:var(--soft);border-radius:999px;padding:3px 12px;margin-bottom:12px}
"""


STEPS = ("Add items", "Review", "Compare", "Order")


def steps_html(current: int) -> str:
    """The step bar: 1 Add items, 2 Review, 3 Compare, 4 Order; ``current`` counts from 1."""
    return "<ol class=steps aria-label=Steps>" + "".join(
        f"<li class='{'on' if k == current else 'done' if k < current else ''}'"
        f"{' aria-current=step' if k == current else ''}><b>{k}</b>{name}</li>"
        for k, name in enumerate(STEPS, 1)) + "</ol>"


# On every page: a form is sent once (a double tap must not search or order twice), and a search says so.
BUSY_SCRIPT = ("<script>addEventListener('submit',e=>{const f=e.target;if(f.dataset.busy){e.preventDefault();return}"
               "f.dataset.busy=1;const b=e.submitter;if(b&&/compare|research|refresh|push/.test(b.formAction||f.action)){"
               "b.dataset.was=b.textContent;b.textContent=/push/.test(f.action)?'Adding to the cart…':'Searching the shops…';"
               "b.setAttribute('aria-busy','true')}});"
               "addEventListener('pageshow',e=>{if(e.persisted)document.querySelectorAll('form').forEach(f=>{delete f.dataset.busy;"
               "f.querySelectorAll('[aria-busy]').forEach(b=>{b.textContent=b.dataset.was;b.removeAttribute('aria-busy')})})})</script>")


def page(title: str, body: str, header: str = "") -> str:
    """``header``: inner HTML of the basil top band (title and summary)."""
    top = f"<div class=top><div class=in>{header}</div></div>" if header else ""
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{escape(title)}</title>{FONTS}<style>{CSS}</style></head><body>{top}<main>{body}</main>{BUSY_SCRIPT}</body></html>")


def _button(action: str | None, q: str, text: str, fields: dict, cls: str = "link") -> str:
    if not action:
        return ""
    hidden = "".join(f"<input type=hidden name={k} value='{escape(str(v))}'>" for k, v in fields.items())
    return f"<form method=post action='{escape(action)}{q}' class=inline>{hidden}<button class={cls}>{escape(text)}</button></form>"


def _unit(o) -> str:
    return f"{o.unit_price:,.1f}/{_per(o.size.unit)}" if o.unit_price else ""


def _tag(amount: float, big: bool = False) -> str:
    return f"<span class='tag{' big' if big else ''}'><small>EGP</small>{amount:,.2f}</span>"


def _img(o, cls: str = "thumb") -> str:
    """The product photo, loaded from the shop; nothing when the shop gave none."""
    if not getattr(o, "image", ""):
        return ""
    return (f"<img class={cls} src='{escape(o.image)}' alt='' loading=lazy decoding=async referrerpolicy=no-referrer "
            "onerror=\"this.remove()\">")


def _link(o, cls: str = "") -> str:
    return f"<a class='{cls}' href='{escape(o.url)}' target='_blank' rel='noopener'>{escape(o.name)}</a>"


def shop_link(platform: str, lines: list, adapters: dict[str, Adapter]) -> str:
    """Where "open shop" goes: the shop's cart link, its start page, or the site of its first product."""
    a = adapters.get(platform)
    link = (a.cart_link(lines) if a else None) or (a.login_url if a else "")
    if not link and lines:
        from urllib.parse import urlsplit
        u = urlsplit(lines[0][0].url)
        link = f"{u.scheme}://{u.netloc}/" if u.netloc else ""
    return link


def _order_cards(result: CompareResult, prop: Proposal, settings: Settings, adapters: dict[str, Adapter],
                 base: str | None, q: str, state: dict, usual=None) -> str:
    """One numbered card per shop, largest order first, each with its one action and a Done tick."""
    done, pushed = state.get("done", set()), state.get("pushed", {})
    order = sorted(prop.platforms, key=lambda p: -prop.subtotals[p])
    cards = []
    for k, platform in enumerate(order, 1):
        ms = [m for _, m in sorted(prop.assignments.items()) if m.offer.platform == platform]
        lines = [(m.offer, m.request.qty) for m in ms]
        items = "".join(
            f"<li><span class=withimg>{_img(m.offer, 'mini')}<span><b>{m.request.qty} ×</b> {_link(m.offer)}"
            f"{'' if m.exact else ' <span class=warn>close match</span>'}{_price_note(m.offer, usual)}</span></span><span>{m.line_total:,.2f}</span></li>"
            for m in ms)
        fee = prop.fees[platform]
        name = label(settings, platform)
        a = adapters.get(platform)
        count = sum(m.request.qty for m in ms)
        is_done = platform in done
        if not base:
            action = ""
        elif platform in pushed:
            action = "<p class='muted small'>" + escape("; ".join(pushed[platform])) + "</p>"
        elif a and a.supports_cart_push and not state.get("plan_pushed"):
            action = _button(f"{base}/push-shop", q, f"Add {count} item{'s' if count != 1 else ''} to cart", {"shop": platform}, "go")
        else:
            text = "\n".join(f"{m.request.qty} × {m.offer.name}" for m in ms)
            url = shop_link(platform, lines, adapters)
            action = (f"<button type=button class=copy data-text='{escape(text)}' data-url='{escape(url)}'>"
                      f"Copy list and open {escape(name)}</button>")
        tick = _button(base and f"{base}/done", q, "Mark as not placed" if is_done else "Done: order placed",
                       {"shop": platform, "done": 0 if is_done else 1}, "quiet" if not is_done else "link")
        paid = state.get("paid", {}).get(platform)
        real = (f"<form method=post action='{escape(base)}/paid{q}' class=paid><input type=hidden name=shop value='{escape(platform)}'>"
                f"<label>What did you really pay? (EGP)<input name=paid inputmode=decimal autocomplete=off placeholder="
                f"'{prop.subtotals[platform] + fee:,.2f}' value='{'' if paid is None else f'{paid:.2f}'}'></label>"
                f"<button class='quiet small'>Save</button></form>") if base and is_done else ""
        cards.append(f"<article class='order{' done' if is_done else ''}' id=order-{k}>"
                     f"<header><span class=eyebrow>Order {k} of {len(order)}</span>{'<span class=ok>Placed</span>' if is_done else ''}</header>"
                     f"<div class=row><h3>{escape(name)}</h3><span class=num>{prop.subtotals[platform] + fee:,.2f}</span></div>"
                     f"<div class='muted small'>{count} item{'s' if count != 1 else ''} · items {prop.subtotals[platform]:,.2f} · "
                     f"fees {fee:,.2f}</div><ul>{items}</ul><div class=actions>{action}{tick}</div>{real}</article>")
    placed = len(done & set(order))
    head = (f"<p class=progress><b>{placed} of {len(order)}</b> order{'s' if len(order) != 1 else ''} placed</p>"
            if base and len(order) > 1 else "")
    return head + "<div class=orders>" + "".join(cards) + "</div>"


def _price_note(offer, usual) -> str:
    """Is this a good price for this product? Said only after prices from 3 different days."""
    seen = usual(offer) if usual else None
    if not seen or seen[2] < 3:
        return ""
    normal, lowest, _ = seen
    if offer.price <= lowest * 1.005 and offer.price <= normal * 0.97:
        return f" <span class=good>Lowest in 90 days, usually {normal:,.2f}</span>"
    if offer.price <= normal * 0.95:
        return f" <span class=good>Good price, usually {normal:,.2f}</span>"
    if offer.price >= normal * 1.05:
        return f" <span class=high>Usually {normal:,.2f}, lowest {lowest:,.2f}</span>"
    return ""


def _plan_html(result: CompareResult, prop: Proposal, settings: Settings, adapters: dict[str, Adapter],
               base: str | None = None, q: str = "", state: dict | None = None, usual=None) -> str:
    shops = " and ".join(label(settings, p) for p in prop.platforms)
    split = "one order" if len(prop.platforms) == 1 else f"{len(prop.platforms)} orders"
    missing = ("<p class='warn small'>Not found anywhere: " + escape("; ".join(result.items[i].request.query for i in prop.missing))
               + "</p>") if prop.missing else ""
    single = result.single
    saving = ""
    if single and single is not prop and single.total > prop.total and not single.missing:
        saving = (f"<p class=saving>You save <b>{_egp(single.total - prop.total)}</b> against buying everything at "
                  f"{escape(label(settings, single.platforms[0]))} ({_egp(single.total)}).</p>")
    unknown = [label(settings, p) for p in prop.platforms if p in result.unverified_fees]
    fee_note = (f"<p class='notice small'><b>Fees not known</b> for {escape(' and '.join(unknown))}, so they count as 0 here. "
                "The real total can be higher.</p><!--fees-->") if unknown else ""
    return (f"<div class=head><h2 id=plan>Best plan</h2>{_tag(prop.total, big=True)}</div>"
            f"<p class='muted small'>{escape(shops)}, {split}</p>{saving}{fee_note}{missing}"
            f"{_order_cards(result, prop, settings, adapters, base, q, state or {}, usual)}<!--cart-push-->")


FOLD_AFTER = 4  # shops shown per item and in the one-shop table; the rest fold away (19 shops made 25 phone screens)


def _more(inner: str, n: int) -> str:
    return f"<details class=more><summary>Show {n} more shop{'s' if n != 1 else ''}</summary>{inner}</details>" if n > 0 else ""


def _one_shop_html(result: CompareResult, settings: Settings, base: str | None = None, q: str = "") -> str:
    """What the whole basket costs at each shop on its own, and what each shop is missing."""
    singles = sorted((p for p in result.proposals if len(p.platforms) == 1), key=lambda p: (len(p.missing), p.total))
    if len(singles) < 2:
        return ""
    n, best = len(result.items), result.best
    full = [p for p in singles if not p.missing]
    if full and best:
        extra = full[0].total - best.total
        lead = (f"<p class=lead><b>{len(full)} of {len(singles)}</b> shops have every item. The cheapest of them is "
                f"<b>{escape(label(settings, full[0].platforms[0]))}</b> at <b>{_egp(full[0].total)}</b>"
                + (f", {_egp(extra)} more than the best plan." if extra > 0.005 else ", the same as the best plan.") + "</p>")
    else:
        lead = f"<p class=lead>No single shop has all {n} items. The table shows what each one has and misses.</p>"
    rows = []
    for k, p in enumerate(singles):
        shop = p.platforms[0]
        have = n - len(p.missing)
        exact = sum(m.exact for m in p.assignments.values())
        diff = p.total - best.total if best else 0
        vs = ("best plan" if abs(diff) < 0.005 else f"+{diff:,.2f}") if not p.missing else "—"
        miss = ("<details><summary>" + f"{len(p.missing)} missing</summary><ul>"
                + "".join(f"<li>{escape(result.items[i].request.query)}</li>" for i in p.missing) + "</ul></details>"
                if p.missing else "<span class=okay>Has everything</span>")
        only = _button(base and base + "/filter", q, "Use only this shop", {"only": shop}, "link") if base else ""
        rows.append(f"<tr class='{'full' if not p.missing else 'partial'}'><th scope=row>{escape(label(settings, shop))}{only}</th>"
                    f"<td class=num>{p.total:,.2f}</td><td>{have} of {n}<span class='muted small'> · {exact} exact</span></td>"
                    f"<td class=num>{p.fees_total:,.2f}</td><td class=num>{vs}</td><td>{miss}</td></tr>")
    table = lambda some: (  # noqa: E731
        "<div class=tablewrap><table class=oneshop><thead><tr><th>Shop</th><th>Total</th><th>Items</th><th>Fees</th>"
        f"<th>vs plan</th><th>Missing</th></tr></thead><tbody>{''.join(some)}</tbody></table></div>")
    return (f"<h2>If you buy everything in one shop</h2><div class=panel>{lead}{table(rows[:FOLD_AFTER])}"
            f"{_more(table(rows[FOLD_AFTER:]), len(rows) - FOLD_AFTER)}<p class='muted small'>Totals include the fees shopper knows "
            f"(see the notes). Shops that miss items are cheaper only because they sell less.</p></div>")


SHOP_KINDS = ("Supermarkets", "Quick delivery", "Marketplaces", "From the apps")


def shop_kind(name: str, settings: Settings) -> str:
    p = settings.platforms.get(name)
    if p and p.status == "app":
        return "From the apps"
    if name.startswith(("talabat", "instashop")) or name in ("noon_minutes", "amazon_now"):
        return "Quick delivery"
    if name in ("amazon_eg", "noon"):
        return "Marketplaces"
    return "Supermarkets"


def _filters_html(result: CompareResult, settings: Settings, base: str | None, q: str) -> str:
    """Which shops the plan may use, which brands, exact matches only. Applying re-plans without a search."""
    if not base:
        return ""
    from .memory import brand_of
    found = {p: sum(1 for r in result.items if r.candidates.get(p)) for p in result.platforms}
    groups = {k: [] for k in SHOP_KINDS}
    for p in result.platforms:
        on = "" if p in result.excluded else " checked"
        groups[shop_kind(p, settings)].append(
            f"<label class=check><input type=checkbox name=shop value='{escape(p)}'{on}> {escape(label(settings, p))}"
            f"<span class='muted small'> {found[p]}/{len(result.items)}</span></label>")
    shops = "".join(f"<fieldset><legend>{k}</legend>{''.join(v)}</fieldset>" for k, v in groups.items() if v)
    counts: dict[str, int] = {}
    for r in result.items:
        for offers in r.candidates.values():
            for o in offers:
                b = brand_of(o.name)
                if b:
                    counts[b] = counts.get(b, 0) + 1
    top = sorted(counts, key=lambda b: -counts[b])[:16]
    brands = "".join(f"<label class=check><input type=checkbox name=brand value='{escape(b)}'"
                     f"{' checked' if b in result.brands else ''}> {escape(b.title())}</label>" for b in sorted(top))
    active = bool(result.excluded or result.brands or result.exact_only)
    state = (f"{len(result.shops)} of {len(result.platforms)} shops"
             + (f", {len(result.brands)} brand{'s' if len(result.brands) != 1 else ''}" if result.brands else "")
             + (", exact only" if result.exact_only else ""))
    return (f"<details class='panel filters'{' open' if active else ''}><summary><b>Filters</b> <span class='muted small'>{escape(state)}</span></summary>"
            f"<form method=post action='{escape(base)}/filter{q}'><input type=hidden name=apply value=1>"
            f"<div class=fgrid>{shops}</div>"
            + (f"<fieldset class=brands><legend>Brands <span class='muted small'>(none ticked: any brand)</span></legend>{brands}</fieldset>" if brands else "")
            + f"<label class=check><input type=checkbox name=exact value=1{' checked' if result.exact_only else ''}> Exact matches only</label>"
            f"<div class=actions><button>Apply filters</button>"
            f"<button class=quiet name=reset value=1>Show all shops and brands</button></div></form></details>")


def _cards_html(result: CompareResult, settings: Settings, i: int, base: str | None, q: str) -> str:
    """One card per product: its photo, name, size and pack, and the shops that sell that same product."""
    r = result.items[i]
    cards = []
    for c in r.cards:
        best = c.cheapest()
        shops = c.per_platform()
        listings = "".join(f"<li><a href='{escape(o.url)}' target='_blank' rel='noopener'>{escape(label(settings, p))}</a>"
                           f"<span class=num>{o.price:,.2f}</span></li>"
                           for p, o in shops.items())
        tag = "" if c.exact else "<span class='flag close'>other size or wording</span>"
        pic = next((o for o in c.offers if getattr(o, "image", "")), None)
        cards.append(f"<div class=choice>{_img(pic) if pic else ''}<h3>{_link(best)}</h3>"
                     f"<p class='muted small'>{escape(c.detail)}</p>{tag}"
                     f"<div>{_tag(best.price)} <span class='muted small'>{_unit(best)}</span></div>"
                     f"<p class='small muted' style='margin:4px 0 0'>Sold at {len(shops)} shop{'s' if len(shops) != 1 else ''}</p>"
                     f"<ul class=sold>{listings}</ul><div class=push>{_button(base and base + '/pick', q, 'This one', {'item': i, 'card': c.key}, 'pick')}</div></div>")
    return f"<div class=choices>{''.join(cards)}</div>"


UNITS = ("", "L", "ml", "kg", "g")
_SIZE = re.compile(r"^(\d+(?:[.,]\d+)?)\s*(ml|l|kg|g)$", re.I)


def item_row(e=None) -> str:
    """One row of the item form, empty or filled from an Entry (the review step)."""
    v = lambda x: f" value='{escape(str(x))}'" if x else ""  # noqa: E731
    amount, unit = "", ""
    if e is not None and e.size:
        m = _SIZE.match(e.size)
        if m:
            amount, unit = m.group(1), "L" if m.group(2).lower() == "l" else m.group(2).lower()
    units = "".join(f"<option{' selected' if u == unit else ''}>{u}</option>" for u in UNITS)
    pieces = e.pieces if e is not None and e.pieces > 1 else ""
    return ("<div class=itemrow>"
            f"<label><span>Item <b>*</b></span><input name=item list=past placeholder='milk' autocomplete=off{v(e and e.item)}></label>"
            f"<label>Brand<input name=brand list=brands placeholder='any brand' autocomplete=off{v(e and e.brand)}></label>"
            f"<label>Type<input name=kind list=types placeholder='any type' autocomplete=off{v(e and e.type)}></label>"
            f"<label>Size of one<span class=sizebox><input name=amount inputmode=decimal placeholder='1'{v(amount)}>"
            f"<select name=unit aria-label=Unit>{units}</select></span></label>"
            f"<label>Pieces in pack<input name=pieces inputmode=numeric placeholder='1'{v(pieces)}></label>"
            "<label>How many<span class=stepper><button type=button class=dec aria-label='One less'>−</button>"
            f"<input name=qty inputmode=numeric placeholder='1' aria-label='How many'{v(e and e.qty)}>"
            "<button type=button class=inc aria-label='One more'>+</button></span></label>"
            "<p class=preview></p><button type=button class='link droprow' aria-label='Remove this item'>Remove</button></div>")


ROW_LISTS = ("<datalist id=brands>" + "".join(f"<option value='{escape(b)}'>" for b in BRANDS) + "</datalist>"
             "<datalist id=types>" + "".join(f"<option value='{escape(x)}'>" for x in TYPES) + "</datalist>")


def _chips(query: str, tag: str = "p") -> str:
    from .entry import read_entry
    e = read_entry(query)
    parts = [("Item", e.item), ("Brand", e.brand or "any"), ("Type", e.type or "any"), ("Size", e.size or "any"),
             ("Pack", f"{e.pieces} pieces" if e.pieces > 1 else "single")]
    return f"<{tag} class=fields>" + "".join(
        f"<span class='{'open' if v in ('any', 'single') else ''}'><i>{k}</i> {escape(v)}</span>" for k, v in parts) + f"</{tag}>"


def fields_html(query: str) -> str:
    """What shopper understood from the line, field by field; an open field reads "any"."""
    return _chips(query)


# Rows outside the home form (a line's "Adjust search"): the "Searches for" preview and − / +.
ROW_SCRIPT = ("<script>(()=>{const prev=r=>{const v=n=>((r.querySelector(`[name=${n}]`)||{}).value||'').trim();"
              "const item=v('item'),low=item.toLowerCase(),size=v('amount')&&v('unit')?v('amount')+v('unit'):'',"
              "n=parseInt(v('pieces'))||1,qty=parseInt(v('qty'))||1;"
              "const w=[v('brand')&&!low.includes(v('brand').toLowerCase())?v('brand'):'',"
              "v('kind')&&!low.includes(v('kind').toLowerCase())?v('kind'):'',item,n>1?(size?n+'x'+size:n+' pcs'):size];"
              "const p=r.querySelector('.preview');if(!p)return;p.textContent='';if(item){p.append('Searches for: ');"
              "const b=document.createElement('b');b.textContent=qty+' × '+w.filter(Boolean).join(' ');p.append(b)}};"
              "document.querySelectorAll('.adjust .itemrow').forEach(prev);"
              "document.addEventListener('input',e=>{const r=e.target.closest('.adjust .itemrow');if(r)prev(r)});"
              "document.addEventListener('click',e=>{const b=e.target.closest('.adjust .inc,.adjust .dec');if(!b)return;"
              "const i=b.parentElement.querySelector('input'),n=(parseInt(i.value)||1)+(b.classList.contains('inc')?1:-1);"
              "i.value=Math.max(1,n);prev(b.closest('.itemrow'))})})()</script>")


def adjust_html(r, i: int, base: str | None, q: str, missing: bool) -> str:
    """The line's fields as chips; tap them to change any field and search this item again."""
    if not base:
        return fields_html(r.request.query) + ("<p class=muted>No shop had this item.</p>" if missing else "")
    from .entry import entry_of
    hint = ("<p class='notice small'><b>No shop had this item.</b> Check how it was read, change a field "
            "(a shorter item name or no size often helps), and search again.</p>") if missing else ""
    return (f"<details class=adjust{' open' if missing else ''}><summary>{_chips(r.request.query, 'span')}"
            f"<span class=edit>Adjust search</span></summary>{hint}"
            f"<form method=post action='{escape(base)}/research{q}'><input type=hidden name=index value={i}>"
            f"<input type=hidden name=line value='{escape(r.request.query)}'>{item_row(entry_of(r.request))}"
            f"<div class=actions><button>Search again for this item</button></div></form></details>")


def _line_html(result: CompareResult, settings: Settings, i: int, base: str | None, q: str) -> str:
    r = result.items[i]
    found = [(p, m) for p, m in r.matches.items() if m]
    exact = [m for _, m in found if m.exact]
    cheapest = min(exact or [m for _, m in found], key=lambda m: m.offer.price, default=None)
    found.sort(key=lambda pm: (not pm[1].exact, pm[1].offer.price))
    labels = []
    for p, m in found:
        o = m.offer
        cls = "best" if m is cheapest else "" if m.exact else "close"
        flag = ("your pick" if m.pinned else "" if m.exact else "close match")
        was = f"was {o.regular_price:,.2f}" if o.on_deal else ""
        flags = ", ".join(x for x in (flag, was) if x)
        no = "" if m.pinned else _button(base and base + "/reject", q, "not this",
                                         {"item": i, "platform": p, "offer": offer_key(o)})
        pic = _img(o) or "<div class='thumb nophoto'></div>"
        labels.append(f"<li class='label {cls}'>{pic}<div class=shop>{escape(label(settings, p))}</div>"
                      f"<div class=amount>{o.price:,.2f}</div><div class='muted small'>{_unit(o)}</div>{_link(o, 'product')}"
                      f"<div class='flag {'close' if not m.exact else ''}'>{escape(flags)}</div>{no}</li>")
    missing = [label(settings, p) for p in result.shops if not r.matches.get(p)]
    state = ""
    plan = result.best.assignments.get(i) if result.best else None
    if r.pinned:
        state = "<span class='state muted'>your product</span>" + _button(base and base + "/forget", q, "change", {"item": i, "line": r.request.query})
    elif r.needs_pick:
        state = f"<a class='state pick' href='#pick-{i}'>choose your product</a>"
    elif plan and base:
        f = {"item": i, "platform": plan.offer.platform, "offer": offer_key(plan.offer)}
        conf = f" <span class='conf {confidence_label(r.confidence)}'>match {confidence_label(r.confidence)}</span>" if r.confidence is not None else ""
        state = (f"<span class=ask>{conf} Right product? {_button(base + '/confirm', q, 'Yes', f, 'yes')}"
                 f"{_button(base + '/deny', q, 'No', f, 'no')}</span>")
    shelf = lambda some: f"<ul class=labels>{''.join(some)}</ul>"  # noqa: E731
    body = shelf(labels[:FOLD_AFTER]) + _more(shelf(labels[FOLD_AFTER:]), len(labels) - FOLD_AFTER) if labels else ""
    miss = f"<p class='missing muted'>Not found at {escape(', '.join(missing))}</p>" if labels and missing else ""
    choose = ""
    if r.cards and not r.pinned:
        cards = _cards_html(result, settings, i, base, q)
        n = len(r.cards)
        choose = (f"<details class='choose pick' id=pick-{i} open><summary>Which one do you mean? "
                  f"<span class='muted small'>{n} product{'s' if n != 1 else ''}</span></summary>{cards}</details>"
                  if r.needs_pick else f"<details class=choose id=pick-{i}><summary>Wrong product? Choose "
                  f"<span class='muted small'>{n} product{'s' if n != 1 else ''}</span></summary>{cards}</details>")
    key = {"item": i, "line": r.request.query}
    qty = stepper(base and base + "/qty", q, r.request.qty, key, r.request.query)
    drop = _button(base and base + "/remove", q, "Remove line", key) if len(result.items) > 1 else ""
    return (f"<section class=line id=line-{i}><header>{qty}<h3>{escape(r.request.query)}</h3>{state}{drop}</header>"
            f"{adjust_html(r, i, base, q, not labels)}{body}{miss}{choose}</section>")


def branch_note(a) -> str:
    """Which branch's prices a shop with branches gave, and why."""
    area, branch = getattr(a, "area", None), getattr(a, "branch", None)
    if area and branch:
        return f"{a.label} prices are for its {branch} branch, which serves {area} (your area, set on the home page)."
    if area:
        return (f"{a.label} lists {area} without a branch, so it may not deliver there. "
                f"Prices are from its default store. Choose a nearby area on the home page to compare a branch.")
    if branch:
        return (f"{a.label} prices are for its {branch} branch, found from AREA_LAT/AREA_LON. "
                f"If that is not yours, choose your area on the home page.")
    return ""


def stepper(action: str | None, q: str, qty: int, fields: dict, label_text: str) -> str:
    """− qty + as one small form. Without ``action`` (a page from history) only the number shows."""
    if not action:
        return f"<span class=qty>{qty}×</span>"
    hidden = "".join(f"<input type=hidden name={k} value='{escape(str(v))}'>" for k, v in fields.items())
    return (f"<form method=post action='{escape(action)}{q}' class=stepper>{hidden}"
            f"<button name=delta value=-1 aria-label='One less {escape(label_text)}'>−</button>"
            f"<input name=qty value={qty} inputmode=numeric aria-label='How many {escape(label_text)}' "
            f"onkeydown=\"if(event.key==='Enter'){{event.preventDefault();this.form.submit()}}\" "
            f"onchange='this.form.submit()'><button name=delta value=1 aria-label='One more {escape(label_text)}'>+</button>"
            f"</form><span class=qty>{qty}×</span>")


def _orders_html(result: CompareResult, settings: Settings, options: dict | None, base: str | None, q: str) -> str:
    """1 shop · up to 2 · up to 3, each with its best total; the current limit is pressed."""
    if not options or not base:
        return ""
    now = result.max_orders or settings.max_orders
    parts = []
    for k, prop in options.items():
        name = "1 shop" if k == 1 else f"Up to {k} shops"
        total = _egp(prop.total) if prop else "no plan"
        miss = f", {len(prop.missing)} missing" if prop and prop.missing else ""
        on = " aria-pressed=true class=on" if k == now else " aria-pressed=false"
        parts.append(f"<form method=post action='{escape(base)}/orders{q}' class=inline><input type=hidden name=limit value={k}>"
                     f"<button{on}><span>{name}</span><small>{escape(total + miss)}</small></button></form>")
    return f"<div class=segment role=group aria-label='How many orders'>{''.join(parts)}</div>"


def to_html(result: CompareResult, settings: Settings, adapters: dict[str, Adapter],
            base: str | None = None, token: str | None = None, learned: dict[str, int] | None = None,
            options: dict | None = None, undo: bool = False, orders: dict | None = None, usual=None) -> str:
    """``base`` (like "/r/<id>") turns on the pick / not this / change buttons, quantities and order limits."""
    q = f"?t={escape(token)}" if token else ""
    n = len(result.items)
    when = result.created_at.astimezone().strftime("%d %b, %H:%M")
    header = (f"<span class=eyebrow>{len(result.platforms)} shops searched</span><h1>Your plan</h1>"
              f"<p>{n} item{'s' if n != 1 else ''} for {escape(settings.area_name)}, prices from {when}. "
              f"Check the total in the app before you pay.</p>"
              f"{steps_html(4 if result.best and not any(r.needs_pick for r in result.items) else 3)}")
    pending = [r for r in result.items if r.needs_pick]
    plan = (_plan_html(result, result.best, settings, adapters, base, q, orders, usual) if result.best
            else f"<h2>No plan yet</h2><p class=muted>{escape(_no_plan(result))}</p>")
    notice = (f"<p class=notice><b>Not final.</b> Several products fit {len(pending)} line{'s' if len(pending) != 1 else ''}. "
              "Choose yours below; shopper remembers it for next time.</p>") if pending else ""
    tips = [(r, tip_line(settings, r)) for r in result.items if r.tip]
    tips_html = ("<h2>Better-value packs</h2><div class=panel><ul>" + "".join(
        f"<li>{escape(r.request.query)}: <a href='{escape(r.tip.offer.url)}' target='_blank' rel='noopener'>{escape(line)}</a></li>"
        for r, line in tips) + "</ul></div>") if tips else ""
    lines = "".join(_line_html(result, settings, i, base, q) for i in range(n))
    notes = []
    if result.unverified_fees:
        notes.append("Fees not verified, counted as 0: " + ", ".join(label(settings, p) for p in result.unverified_fees))
    notes += [f"{label(settings, p)}: {e}" for p, e in result.errors.items()]
    notes += age_notes(result, settings)
    notes += [branch_note(a) for p, a in adapters.items() if p in result.platforms and branch_note(a)]
    if learned:
        notes.append(f"Learned so far: {learned.get('answers', 0)} answer{'s' if learned.get('answers', 0) != 1 else ''}, "
                     f"{learned['lines']} chosen product{'s' if learned['lines'] != 1 else ''}, "
                     f"{learned['rejects']} rejected listing{'s' if learned['rejects'] != 1 else ''}, "
                     f"{learned['avoid']} avoided word{'s' if learned['avoid'] != 1 else ''}.")
    problems = len(result.errors)
    notes_html = (f"<details class='notes muted'{' open' if problems and not result.best else ''}><summary>Notes: fees, sources and branches "
                  f"({len(notes)}{f', {problems} shop problem' + ('s' if problems != 1 else '') if problems else ''})</summary>"
                  + "".join(f"<p class='{'warn' if any(x.startswith(label(settings, p) + ':') for p in result.errors) else ''}'>{escape(x)}</p>"
                            for x in notes) + "</details>") if notes else ""
    first_pick = next((i for i, r in enumerate(result.items) if r.needs_pick), None)
    bar = ("<nav class=actionbar>"
           + (f"<a class=go href='#pick-{first_pick}'>Choose products</a>" if first_pick is not None else
              "<a class=go href='#plan'>Best plan</a>")
           + f"<a href='/{q}'>New list</a></nav>") if base else ""
    undo_html = (f"<div class=notice><form method=post action='{escape(base)}/undo{q}' class=inline><b>Line removed.</b> "
                 f"<button class=link>Undo</button></form></div>" if undo and base else "")
    refresh = "<!--refresh-->" if base else ""  # filled when the page is served, once prices are old
    body = (f"{_orders_html(result, settings, options, base, q)}{_filters_html(result, settings, base, q)}<div class='panel plan'>{plan}</div>{undo_html}{refresh}{notice}"
            f"{_one_shop_html(result, settings, base, q)}{tips_html}"
            f"<h2>{'Choose your products and compare' if pending else 'Every price, item by item'}</h2>{lines}{notes_html}{bar}")
    script = (ROW_SCRIPT + "<script>document.querySelectorAll('button.copy').forEach(b=>b.addEventListener('click',async()=>{"
              "try{await navigator.clipboard.writeText(b.dataset.text);b.textContent='Copied. Opening the shop…'}"
              "catch(e){prompt('Copy this list',b.dataset.text)}if(b.dataset.url)window.open(b.dataset.url,'_blank','noopener')}))</script>")
    return page("Basket comparison", body + ROW_LISTS + script, header)


def debug_text(result: CompareResult, settings: Settings, top: int = 3) -> str:
    """Per platform: how many offers came back and how the best few scored."""
    from .matching import ACCEPT_SCORE, score

    out = []
    for r in result.items:
        out.append(f"\n## {r.request.qty} × {r.request.query}")
        for p in result.platforms:
            offers = r.candidates.get(p)
            if offers is None:
                out.append(f"  {label(settings, p)}: no response ({result.errors.get(p, 'not searched')})")
                continue
            ranked = sorted((score(r.request, o) for o in offers), key=lambda m: -m.score)[:top]
            out.append(f"  {label(settings, p)}: {len(offers)} offers")
            out += [f"     {m.score:5.1f} {'EXACT' if m.exact else 'close' if m.score >= ACCEPT_SCORE else 'below cut-off'}"
                    f" {m.offer.price:>9,.2f}  {m.offer.name}" for m in ranked]
    return "\n".join(out)
