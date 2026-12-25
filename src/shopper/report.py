"""Render a CompareResult as chat text (Telegram/CLI) or as an HTML comparison table."""
from __future__ import annotations

import json
import re
from datetime import datetime
from html import escape

from .adapters import Adapter
from .config import Settings
from .icons import icon, item_icon_name, item_mark, shop_colour, shop_mark
from .models import Proposal, now_utc
from .learner import confidence_label
from .memory import offer_key
from .rowform import ROW_SCRIPT, item_row
from .rules import RULES, line_brand
from .service import CompareResult
from .theme import CSS, FONTS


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
    seen: dict[str, datetime] = {}
    for r in result.items:
        for p, offers in r.candidates.items():
            first = min((o.fetched_at for o in offers), default=result.created_at)  # one catalogue can hold older aisles
            if (result.created_at - first).total_seconds() > older_than_min * 60:
                seen[p] = min(first, seen.get(p, first))
    return {p: t.astimezone().strftime("%d %b %H:%M") for p, t in seen.items()}


OLD_HOURS = 30  # a daily catalogue is at most a day old; after this it could not be read again


def old_prices(result: CompareResult, prop: Proposal, settings: Settings) -> str:
    """The shops of a plan whose prices are days old, for a warning on the plan itself. Prices you typed in have their own note."""
    dates: dict[str, datetime] = {}
    for m in prop.assignments.values():
        cfg, at = settings.platforms.get(m.offer.platform), m.offer.fetched_at
        if (result.created_at - at).total_seconds() > OLD_HOURS * 3600 and not (cfg and cfg.status == "app"):
            dates[m.offer.platform] = min(at, dates.get(m.offer.platform, at))
    return ", ".join(f"{label(settings, p)} ({at.astimezone():%d %b})" for p, at in dates.items())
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


def missing_notes(result: CompareResult, missing: list[int]) -> list[str]:
    """Why items are not in the plan: no shop had them, or your rule left them out."""
    groups: dict[str, list[str]] = {}
    for i in missing:
        r = result.items[i]
        some = any(r.candidates.values())
        why = ("Not found anywhere" if r.rule == "ask" or not some else "Left out, because you want only your own product"
               if r.rule == "skip" else "Left out, because nothing fits your replacement rule")
        groups.setdefault(why, []).append(r.request.query)
    return [f"{why}: {'; '.join(lines)}" for why, lines in groups.items()]


def _plan_lines(result: CompareResult, prop: Proposal, settings: Settings) -> list[str]:
    lines = []
    for platform in prop.platforms:
        lines.append(f"{label(settings, platform)} — {_egp(prop.subtotals[platform])} + fees {_egp(prop.fees[platform])}")
        for i, m in sorted(prop.assignments.items()):
            if m.offer.platform != platform:
                continue
            tag = "" if m.exact else f" [replacement: {m.replaced}]" if m.replaced else " [close match]"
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
        if old_prices(result, best, settings):
            out.append(f"Old prices, check them in the shop: {old_prices(result, best, settings)}")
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
            out += ["", *missing_notes(result, best.missing)]
        tips = [(r, tip_line(settings, r)) for r in result.items if r.tip]
        if tips:
            out.append("\nBetter-value packs:")
            out += [f"  • {r.request.query}: {line}\n    {r.tip.offer.url}" for r, line in tips]
    if result.skipped:
        out.append("\n" + skipped_text(result, settings))
    if result.unverified_fees:
        out.append("\nFees not verified (counted as 0): " + ", ".join(label(settings, p) for p in result.unverified_fees))
    for p, err in result.errors.items():
        out.append(f"Problem with {label(settings, p)}: {err}")
    out.append(f"Prices fetched {result.created_at.astimezone().strftime('%H:%M')}. Check the total in the app before paying.")
    out += age_notes(result, settings)
    if table_url:
        out.append(f"\nFull table: {table_url}")
    return "\n".join(out)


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
                note = "" if m.exact else f" <i>replacement: {e(m.replaced)}</i>" if m.replaced else " <i>close match</i>"
                if result.items[i].needs_pick:
                    note += " <i>choose below</i>"
                out.append(f"• {m.request.qty} × <a href=\"{e(m.offer.url)}\">{e(m.offer.name)}</a> — {m.line_total:,.2f}{note}")
        single = result.single
        if single and single is not best:
            diff = single.total - best.total
            out.append(f"\nOne shop only: {e(label(settings, single.platforms[0]))} {_egp(single.total)} "
                       f"({'+' if diff >= 0 else ''}{diff:,.2f})")
        if best.missing:
            out += [e(x) for x in missing_notes(result, best.missing)]
        for r in result.items:
            if r.tip:
                out.append(f"Better value: <a href=\"{e(r.tip.offer.url)}\">{e(tip_line(settings, r))}</a>")
    if result.skipped:
        out.append("\n" + e(skipped_text(result, settings)))
    if result.best and old_prices(result, result.best, settings):
        out.append("\n<b>Old prices</b>, check them in the shop: " + e(old_prices(result, result.best, settings)))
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


STEPS = ("Add items", "Review", "Compare", "Order")


def steps_html(current: int) -> str:
    """The step bar: 1 Add items, 2 Review, 3 Compare, 4 Order; ``current`` counts from 1."""
    return "<ol class=steps aria-label=Steps>" + "".join(
        f"<li class='{'on' if k == current else 'done' if k < current else ''}'"
        f"{' aria-current=step' if k == current else ''}>{name}</li>"
        for k, name in enumerate(STEPS, 1)) + "</ol>"


# On every page: a form is sent once (a double tap must not search or order twice), and a search says so.
BUSY_SCRIPT = ("<script>addEventListener('submit',e=>{const f=e.target;if(f.dataset.busy){e.preventDefault();return}"
               "f.dataset.busy=1;const b=e.submitter;if(b&&/compare|research|refresh|push/.test(b.formAction||f.action)){"
               "b.dataset.was=b.innerHTML;b.textContent=/push/.test(f.action)?'Adding to the cart…':'Searching the shops…';"
               "b.setAttribute('aria-busy','true')}});"
               "addEventListener('pageshow',e=>{if(e.persisted)document.querySelectorAll('form').forEach(f=>{delete f.dataset.busy;"
               "f.querySelectorAll('[aria-busy]').forEach(b=>{b.innerHTML=b.dataset.was;b.removeAttribute('aria-busy')})})})</script>")


def page(title: str, body: str, header: str = "") -> str:
    """``header``: inner HTML of the green band on top (title and summary)."""
    top = f"<div class=top><div class=in>{header}</div></div>" if header else ""
    return (f"<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{escape(title)}</title>{FONTS}<style>{CSS}</style></head><body>{top}<main>{body}</main>{BUSY_SCRIPT}</body></html>")


def _button(action: str | None, q: str, text: str, fields: dict, cls: str = "link", sign: str = "") -> str:
    if not action:
        return ""
    hidden = "".join(f"<input type=hidden name={k} value='{escape(str(v))}'>" for k, v in fields.items())
    return f"<form method=post action='{escape(action)}{q}' class=inline>{hidden}<button class='{cls}'>{icon(sign) if sign else ''}{escape(text)}</button></form>"


def rule_html(action: str | None, q: str, rule: str, own: bool, default: str, fields: dict, can: set[str], lead: str = "If it is missing") -> str:
    """The replacement rule of one item: one line that opens to the choices. ``can``: rules that make sense for it."""
    if not action:
        return ""
    signs = {"ask": "circle-help", "skip": "badge-check", "brand": "tag", "any": "layers", "size": "ruler"}
    hidden = "".join(f"<input type=hidden name={k} value='{escape(str(v))}'>" for k, v in fields.items())
    choice = lambda value, sign, name, what, on: (  # noqa: E731
        f"<button name=rule value='{value}' aria-pressed={'true' if on else 'false'}>{icon(sign)}<span>{name}<small>{what}</small></span></button>")
    rows = [choice("", "list-checks", "Same as every item", f"Now: {RULES[default][0].lower()}. Change it in Settings", not own)]
    rows += [choice(k, signs[k], name, what, own and rule == k) for k, (name, what) in RULES.items() if k in can or (own and rule == k)]
    return (f"<details class=rule><summary>{icon('arrow-right-left')}<span>{lead}: <b>{RULES[rule][0].lower() if rule != 'skip' else 'leave it out'}</b></span>"
            f"</summary><form method=post action='{escape(action)}{q}' class=rulebook>{hidden}{''.join(rows)}</form></details>")


def rules_for(request, recall) -> set[str]:
    """Rules an item can have: "same brand" needs a brand, "nearest size" needs a size."""
    out = {"ask", "skip", "any"}
    if line_brand(request, recall):
        out.add("brand")
    if request.size or (recall and recall.pins):
        out.add("size")
    return out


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
            f"<li><span class=withimg>{_img(m.offer, 'mini') or item_mark(m.request.query)}<span><b>{m.request.qty} ×</b> {_link(m.offer)}"
            f"{_swap_note(m)}{_price_note(m.offer, usual)}</span></span><span>{m.line_total:,.2f}</span></li>"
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
            action = _button(f"{base}/push-shop", q, f"Add {count} item{'s' if count != 1 else ''} to cart", {"shop": platform}, "go", "shopping-cart")
        else:
            text = "\n".join(f"{m.request.qty} × {m.offer.name}" for m in ms)
            url = shop_link(platform, lines, adapters)
            action = (f"<button type=button class=copy data-text='{escape(text)}' data-url='{escape(url)}'>{icon('copy')}"
                      f"Copy list and open {escape(name)}</button>")
        tick = _button(base and f"{base}/done", q, "Mark as not placed" if is_done else "Done: order placed",
                       {"shop": platform, "done": 0 if is_done else 1}, "quiet" if not is_done else "link",
                       "" if is_done else "check")
        paid = state.get("paid", {}).get(platform)
        real = (f"<form method=post action='{escape(base)}/paid{q}' class=paid><input type=hidden name=shop value='{escape(platform)}'>"
                f"<label>What did you really pay? (EGP)<input name=paid inputmode=decimal autocomplete=off placeholder="
                f"'{prop.subtotals[platform] + fee:,.2f}' value='{'' if paid is None else f'{paid:.2f}'}'></label>"
                f"<button class='quiet small'>Save</button></form>") if base and is_done else ""
        cards.append(f"<article class='order{' done' if is_done else ''}' id=order-{k}>"
                     f"<header>{shop_mark(platform, name)}<div><h3>{escape(name)}</h3><span class='muted small'>{count} item{'s' if count != 1 else ''} "
                     f"for {prop.subtotals[platform]:,.2f}, fees {fee:,.2f}</span></div><div><span class=num>{prop.subtotals[platform] + fee:,.2f}</span>"
                     f"{f'<div class=ok>{PLACED}</div>' if is_done else ''}</div></header><ul>{items}</ul><div class=actions>{action}{tick}</div>{real}</article>")
    placed = len(done & set(order))
    head = (f"<p class=progress><b>{placed} of {len(order)}</b> order{'s' if len(order) != 1 else ''} placed</p>"
            if base and len(order) > 1 else "")
    return head + "<div class=orders>" + "".join(cards) + "</div>"


PLACED = icon("check") + "Placed"


def _swap_note(m) -> str:
    if m.exact:
        return ""
    return f"<span class=swap>{icon('arrow-right-left')}{'Replacement, ' + escape(m.replaced) if m.replaced else 'Close match'}</span>"


def _price_note(offer, usual) -> str:
    """Is this a good price for this product? Said only after prices from 3 different days."""
    seen = usual(offer) if usual else None
    if not seen or seen[2] < 3:
        return ""
    normal, lowest, _ = seen
    if offer.price <= lowest * 1.005 and offer.price <= normal * 0.97:
        return f" <span class=good>{icon('trending-down')}Lowest in 90 days, usually {normal:,.2f}</span>"
    if offer.price <= normal * 0.95:
        return f" <span class=good>{icon('trending-down')}Good price, usually {normal:,.2f}</span>"
    if offer.price >= normal * 1.05:
        return f" <span class=high>Usually {normal:,.2f}, lowest {lowest:,.2f}</span>"
    return ""


def _plan_html(result: CompareResult, prop: Proposal, settings: Settings, adapters: dict[str, Adapter],
               base: str | None = None, q: str = "", state: dict | None = None, usual=None) -> str:
    shops = " and ".join(label(settings, p) for p in prop.platforms)
    split = "one order" if len(prop.platforms) == 1 else f"{len(prop.platforms)} orders"
    missing = "".join(f"<p class='notice small'>{icon('circle-alert')}<span>{escape(x)}</span></p>" for x in missing_notes(result, prop.missing))
    single = result.single
    saving = ""
    if single and single is not prop and single.total > prop.total and not single.missing:
        saving = (f"<p class=saving>{icon('piggy-bank')}<span>You save <b>{_egp(single.total - prop.total)}</b> against buying everything at "
                  f"{escape(label(settings, single.platforms[0]))} ({_egp(single.total)}).</span></p>")
    unknown = [label(settings, p) for p in prop.platforms if p in result.unverified_fees]
    fee_note = (f"<p class='notice small'>{icon('circle-alert')}<span><b>Fees not known</b> for {escape(' and '.join(unknown))}, so they count as 0 here. "
                "The real total can be higher.</span></p><!--fees-->") if unknown else ""
    old = old_prices(result, prop, settings)
    fee_note += (f"<p class='notice small'>{icon('clock')}<span><b>Old prices:</b> {escape(old)}. shopper could not read newer ones. "
                 "Check them in the shop before you order.</span></p>") if old else ""
    order = sorted(prop.platforms, key=lambda p: -prop.subtotals[p])
    cost = {p: prop.subtotals[p] + prop.fees[p] for p in order}
    share = ("<div class=split aria-hidden=true>" + "".join(
        f"<i style='flex:{max(cost[p], 0.01):.2f};background:{shop_colour(p, label(settings, p))}'></i>" for p in order) + "</div><ul class=legend>"
        + "".join(f"<li class=named>{shop_mark(p, label(settings, p))}{escape(label(settings, p))} <b>{cost[p]:,.2f}</b></li>" for p in order)
        + "</ul>") if len(order) > 1 else ""
    return (f"<div class=head><div><h2 id=plan>Best plan</h2><p class='muted small'>{escape(shops)}, {split}</p></div>"
            f"{_tag(prop.total, big=True)}</div>{share}{saving}{fee_note}{missing}"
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
                if p.missing else f"<span class=okay>{icon('check')}Has everything</span>")
        only = _button(base and base + "/filter", q, "Use only this shop", {"only": shop}, "link") if base else ""
        rows.append(f"<tr class='{'full' if not p.missing else 'partial'}'><th scope=row><span class=named>{shop_mark(shop, label(settings, shop))}<span>{escape(label(settings, shop))}</span></span>{only}</th>"
                    f"<td class=num>{p.total:,.2f}</td><td>{have} of {n}<span class='muted small'>, {exact} exact</span></td>"
                    f"<td class=num>{p.fees_total:,.2f}</td><td class=num>{vs}</td><td>{miss}</td></tr>")
    table = lambda some: (  # noqa: E731
        "<div class=tablewrap><table class=oneshop><thead><tr><th>Shop</th><th>Total</th><th>Items</th><th>Fees</th>"
        f"<th>vs plan</th><th>Missing</th></tr></thead><tbody>{''.join(some)}</tbody></table></div>")
    return (f"<h2>{icon('store')}If you buy everything in one shop</h2><div class=panel>{lead}{table(rows[:FOLD_AFTER])}"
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
    return (f"<details class='panel filters'{' open' if active else ''}><summary>{icon('sliders-horizontal')}<b>Filters</b> <span class='muted small'>{escape(state)}</span></summary>"
            f"<form method=post action='{escape(base)}/filter{q}'><input type=hidden name=apply value=1>"
            f"<div class=fgrid>{shops}</div>"
            + (f"<fieldset class=brands><legend>Brands <span class='muted small'>(none ticked: any brand)</span></legend>{brands}</fieldset>" if brands else "")
            + f"<label class=check><input type=checkbox name=exact value=1{' checked' if result.exact_only else ''}> Exact matches only</label>"
            f"<div class=actions><button>Apply filters</button>"
            f"<button class=quiet name=reset value=1>Show all shops and brands</button></div></form></details>")


FIELDS = {"size": "size", "pack": "pack type", "type": "type"}
NARROW = (("brand", "Brand"), ("type", "Type"), ("pack", "Pack"), ("size", "Size"))


def why_html(differ: dict[str, list[str]]) -> str:
    """Why shopper asks: "It asks because the pack type differs: jar, pouch or sachet."."""
    if not differ:
        return ""
    either = lambda v: ", ".join(v[:-1]) + " or " + v[-1] if len(v) > 1 else v[0]  # noqa: E731
    parts = [f"the {FIELDS[k]} differs: <b>{escape(either(v[:5]))}</b>" for k, v in differ.items()]
    return f"<p class=why>{icon('info')}<span>shopper asks because {', and '.join(parts)}.</span></p>"


def narrow_html(cards: list) -> str:
    """Buttons that shorten the cards: brand, type, pack and size, each with its lowest price. Only values that some cards
    have and some do not."""
    if len(cards) < 3:
        return ""
    out = []
    for key, name in NARROW:
        price: dict[str, float] = {}
        count: dict[str, int] = {}
        for c in cards:
            for v in c.facets[key]:
                price[v] = min(price.get(v, 1e9), c.cheapest().price)
                count[v] = count.get(v, 0) + 1
        some = sorted((v for v in count if count[v] < len(cards)), key=lambda v: (-count[v], price[v]))[:10]
        if some:
            chips = "".join(f"<button type=button class=opt data-f={key} data-v='{escape(v)}' aria-pressed=false>{escape(v)} "
                            f"<small>from {price[v]:,.0f}</small></button>" for v in some)
            out.append(f"<div class=optline role=group aria-label='{name}'><span>{name}</span><div>{chips}</div></div>")
    return f"<div class=narrow>{''.join(out)}</div>" if out else ""


def _lowest_unit(cards: list) -> object | None:
    """The card with the lowest price per litre, kilo or piece, when at least two can be compared."""
    units: dict[str, list] = {}
    for c in cards:
        o = c.cheapest()
        if c.exact and o.unit_price:
            units.setdefault(o.size.unit, []).append(c)
    most = max(units.values(), key=len, default=[])
    return min(most, key=lambda c: c.cheapest().unit_price) if len(most) > 1 else None


def _cards_html(result: CompareResult, settings: Settings, i: int, base: str | None, q: str, second: list | None = None) -> str:
    """One card per product: its photo, name, size and pack, and the shops that sell that same product. ``second``: the
    products that can be your second choice, instead of the line's own."""
    r = result.items[i]
    every = r.cards if second is None else second
    lowest, cards = _lowest_unit(every), []
    action, text = ("/pick", "This one") if second is None else ("/second", "Take this instead")
    for c in every:
        best = c.cheapest()
        shops = c.per_platform()
        listings = "".join(f"<li><span class=named>{shop_mark(p, label(settings, p))}<a href='{escape(o.url)}' target='_blank' rel='noopener'>"
                           f"{escape(label(settings, p))}</a></span>"
                           f"<span class=num>{o.price:,.2f}</span></li>"
                           for p, o in shops.items())
        tag = "" if c.exact else "<span class='flag close'>other size or wording</span>"
        cheap = f"<span class=lowest>lowest per {_per(best.size.unit)}</span>" if c is lowest else ""
        pic = next((o for o in c.offers if getattr(o, "image", "")), None)
        has = escape(json.dumps({k: sorted(v) for k, v in c.facets.items()}, ensure_ascii=False))
        cards.append(f"<div class=choice data-has='{has}' data-price={best.price}>{_img(pic) if pic else _nophoto(r.request.query)}<h3>{_link(best)}</h3>"
                     f"<p class='muted small'>{escape(c.detail)}</p>{tag}"
                     f"<div>{_tag(best.price)} <span class='muted small'>{_unit(best)}</span> {cheap}</div>"
                     f"<p class='small muted' style='margin:4px 0 0'>Sold at {len(shops)} shop{'s' if len(shops) != 1 else ''}</p>"
                     f"<ul class=sold>{listings}</ul><div class=push>{_button(base and base + action, q, text, {'item': i, 'card': c.key, 'line': r.request.query}, 'pick', 'check')}</div></div>")
    fine = ""
    if base and second is None:
        fields = "".join(f"<input type=hidden name={k} value='{escape(str(v))}'>" for k, v in
                         {"item": i, "line": r.request.query, "brand": "", "type": "", "pack": "", "size": ""}.items())
        fine = (f"<div class=anyfit{'' if r.needs_pick else ' hidden data-narrowed'}><form method=post action='{escape(base)}/group{q}' class=inline>{fields}"
                f"<button class='quiet small'>{icon('layers')}<span>{'Any of these is fine' if r.needs_pick else ''}</span></button></form>"
                f"<span class='muted small'>shopper takes the cheapest and does not ask again.</span></div>")
    return (f"<div class=asks>{narrow_html(every) if base else ''}{fine}<div class=choices>{''.join(cards)}</div>"
            f"<p class='muted small count' role=status></p></div>")


# Narrowing: the cards that fit stay, buttons that would leave nothing go, and "Any of these" carries the description.
NARROW_SCRIPT = """<script>document.querySelectorAll('.asks').forEach(A=>{const C=[...A.querySelectorAll('.choice')],B=[...A.querySelectorAll('.opt')],W={};
const any=A.querySelector('.anyfit'),say=A.querySelector('.count'),H=C.map(c=>JSON.parse(c.dataset.has)),plain=any&&any.querySelector('button span').textContent;
const fit=(h,w)=>Object.entries(w).every(([k,v])=>h[k].includes(v));
const draw=()=>{const on=Object.keys(W).length,n=H.filter((h,i)=>{const y=fit(h,W);C[i].hidden=!y;return y}).length;
B.forEach(b=>{const k=b.dataset.f,v=b.dataset.v,me=W[k]===v;b.setAttribute('aria-pressed',me);const left=C.filter((c,i)=>fit(H[i],{...W,[k]:v})).map(c=>+c.dataset.price);
b.hidden=!me&&!left.length;if(left.length)b.querySelector('small').textContent='from '+Math.round(Math.min(...left)).toLocaleString('en')});
A.querySelectorAll('.optline').forEach(l=>l.hidden=![...l.querySelectorAll('.opt')].some(b=>!b.hidden));
say.textContent=on?n+(n===1?' product fits.':' products fit.'):'';
if(any){for(const k of ['brand','type','pack','size'])any.querySelector(`[name=${k}]`).value=W[k]||'';
any.querySelector('button span').textContent=on?'Any '+['brand','type','pack','size'].map(k=>W[k]).filter(Boolean).join(' ')+' is fine':plain;
if('narrowed' in any.dataset)any.hidden=!on}};
B.forEach(b=>b.addEventListener('click',()=>{const k=b.dataset.f;if(W[k]===b.dataset.v)delete W[k];else W[k]=b.dataset.v;draw();A.querySelector('.choices').scrollLeft=0}))})</script>"""


def _nophoto(query: str) -> str:
    return f"<div class='thumb nophoto'>{icon(item_icon_name(query))}</div>"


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


def adjust_html(r, i: int, base: str | None, q: str, missing: bool) -> str:
    """The line's fields as chips; tap them to change any field and search this item again."""
    if not base:
        return fields_html(r.request.query) + ("<p class=muted>No shop had this item.</p>" if missing else "")
    from .entry import entry_of
    why = ("<b>Nothing fits your replacement rule.</b> Change the rule, or change a field and search again." if r.rule != "ask"
           and any(r.candidates.values()) else "<b>No shop had this item.</b> Check how it was read, change a field (a shorter item name or no "
           "size often helps), and search again.")
    hint = f"<p class='notice small'>{icon('circle-alert')}<span>{why}</span></p>" if missing else ""
    return (f"<details class=adjust{' open' if missing else ''}><summary>{_chips(r.request.query, 'span')}"
            f"<span class=edit>{icon('pencil')}Adjust search</span></summary>{hint}"
            f"<form method=post action='{escape(base)}/research{q}'><input type=hidden name=index value={i}>"
            f"<input type=hidden name=line value='{escape(r.request.query)}'>{item_row(entry_of(r.request), typed=False)}"
            f"<div class=actions><button>{icon('search')}Search again for this item</button></div></form></details>")


def _line_html(result: CompareResult, settings: Settings, i: int, base: str | None, q: str, default: str = "ask") -> str:
    r = result.items[i]
    found = [(p, m) for p, m in r.matches.items() if m]
    exact = [m for _, m in found if m.exact]
    cheapest = min(exact or [m for _, m in found], key=lambda m: m.offer.price, default=None)
    found.sort(key=lambda pm: (not pm[1].exact, pm[1].offer.price))
    labels = []
    for p, m in found:
        o = m.offer
        cls = "best" if m is cheapest else "" if m.exact else "close"
        flag = ("your product" if m.pinned else "" if m.exact else m.replaced or "close match")
        was = f"was {o.regular_price:,.2f}" if o.on_deal else ""
        flags = ", ".join(x for x in (flag, was) if x)
        no = "" if m.pinned else _button(base and base + "/reject", q, "not this",
                                         {"item": i, "platform": p, "offer": offer_key(o)})
        pic = _img(o) or _nophoto(r.request.query)
        labels.append(f"<li class='label {cls}'>{pic}<div class=shop>{shop_mark(p, label(settings, p))}{escape(label(settings, p))}</div>"
                      f"<div class=amount>{o.price:,.2f}</div><div class='muted small'>{_unit(o)}</div>{_link(o, 'product')}"
                      f"<div class='flag {'close' if not m.exact else ''}'>{escape(flags)}</div>{no}</li>")
    missing = [label(settings, p) for p in result.shops if not r.matches.get(p)]
    state = ""
    plan = result.best.assignments.get(i) if result.best else None
    if r.pinned:
        mine = f"any {escape(_group_name(r))}" if r.recall.group else "your product"
        state = f"<span class='state muted'>{mine}</span>" + _button(base and base + "/forget", q, "change", {"item": i, "line": r.request.query})
    elif r.needs_pick:
        state = f"<a class='state pick' href='#pick-{i}'>choose your product</a>"
    elif plan and base and not r.settled and not plan.replaced:  # a rule already answers this
        f = {"item": i, "platform": plan.offer.platform, "offer": offer_key(plan.offer)}
        conf = f" <span class='conf {confidence_label(r.confidence)}'>{confidence_label(r.confidence)} match</span>" if r.confidence is not None else ""
        state = (f"<span class=ask>{conf} Right product? {_button(base + '/confirm', q, 'Yes', f, 'yes')}"
                 f"{_button(base + '/deny', q, 'No', f, 'no')}</span>")
    shelf = lambda some: f"<ul class=labels>{''.join(some)}</ul>"  # noqa: E731
    body = shelf(labels[:FOLD_AFTER]) + _more(shelf(labels[FOLD_AFTER:]), len(labels) - FOLD_AFTER) if labels else ""
    miss = f"<p class='missing muted'>Not found at {escape(', '.join(missing))}</p>" if labels and missing else ""
    choose = ""
    if r.cards and not r.pinned:
        cards = _cards_html(result, settings, i, base, q)
        n = len(r.cards)
        asked = [k for k, x in enumerate(result.items) if x.needs_pick]
        turn = f"question {asked.index(i) + 1} of {len(asked)}, " if r.needs_pick and len(asked) > 1 else ""
        choose = (f"<details class='choose pick' id=pick-{i} open><summary>Which one do you mean? "
                  f"<span class='muted small'>{turn}{n} product{'s' if n != 1 else ''}</span></summary>{why_html(r.differ)}{cards}</details>"
                  if r.needs_pick else f"<details class=choose id=pick-{i}><summary>Wrong product? Choose "
                  f"<span class='muted small'>{n} product{'s' if n != 1 else ''}</span></summary>{cards}</details>")
    key = {"item": i, "line": r.request.query}
    doubt = r.recall.doubt(next((m.offer for _, m in found if m.pinned), None)) if r.pinned and base else ""
    if doubt:
        doubt = (f"<p class='notice small doubt'>{icon('clock')}<span>{escape(doubt)} Is it still right? "
                 f"{_button(base + '/keep', q, 'Keep it', key)} {_button(base + '/forget', q, 'Choose again', key)}</span></p>")
    if r.pinned and base:
        choose = _second_html(result, settings, i, base, q)
    qty = stepper(base and base + "/qty", q, r.request.qty, key, r.request.query)
    drop = _button(base and base + "/remove", q, "Remove line", key, "link", "trash-2") if len(result.items) > 1 else ""
    rule = rule_html(base and base + "/rule", q, r.rule, bool(r.recall and r.recall.own_rule), default, key, rules_for(r.request, r.recall))
    return (f"<section class=line id=line-{i}><header>{item_mark(r.request.query)}<h3>{escape(r.request.query)}</h3>{state}{qty}{drop}</header>"
            f"<div class=under>{adjust_html(r, i, base, q, not labels)}{rule}</div>{doubt}{body}{miss}{choose}</section>")


def _group_name(r) -> str:
    """"Juhayna full cream 1L": what you narrowed to, without the words the line already has."""
    have = r.request.query.lower()
    return " ".join(w for w in (r.recall.canonical or "").split() if w.lower() not in have.split() and w.lower() not in have.replace(" ", "")) or r.request.query


def _second_html(result: CompareResult, settings: Settings, i: int, base: str, q: str) -> str:
    """The product to take where yours is missing: the one you named, or the cards to name one."""
    r, key = result.items[i], {"item": i, "line": result.items[i].request.query}
    if r.recall.second:
        return (f"<p class='second small'>{icon('arrow-right-left')}<span>If it is missing: <b>{escape(r.recall.second_name)}</b> "
                f"{_button(base + '/nosecond', q, 'remove', key)}</span></p>")
    cards = r.others(result.excluded)
    if not cards:
        return ""
    n = len(cards)
    return (f"<details class=choose id=second-{i}><summary>Add a second choice <span class='muted small'>{n} product{'s' if n != 1 else ''}</span></summary>"
            f"<p class='muted small'>shopper takes it only where your own product is missing, and marks it as a replacement.</p>"
            f"{_cards_html(result, settings, i, base, q, cards)}</details>")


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
            options: dict | None = None, undo: bool = False, orders: dict | None = None, usual=None, default_rule: str = "ask",
            chance: list[str] = ()) -> str:
    """``chance``: shops that were left out and could win now. ``base`` (like "/r/<id>") turns on the pick / not this / change buttons, quantities and order limits."""
    q = f"?t={escape(token)}" if token else ""
    n = len(result.items)
    when = result.created_at.astimezone().strftime("%d %b, %H:%M")
    header = (f"<h1>Your plan</h1>"
              f"<p>{n} item{'s' if n != 1 else ''} in {len(result.platforms)} shops, for {escape(settings.area_name)}. Prices from {when}. "
              f"Check the total in the app before you pay.</p>"
              f"{steps_html(4 if result.best and not any(r.needs_pick for r in result.items) else 3)}")
    pending = [r for r in result.items if r.needs_pick]
    plan = (_plan_html(result, result.best, settings, adapters, base, q, orders, usual) if result.best
            else f"<h2>No plan yet</h2><p class=muted>{escape(_no_plan(result))}</p>")
    notice = (f"<p class=notice>{icon('circle-help')}<span><b>Not final.</b> Several products fit {len(pending)} line{'s' if len(pending) != 1 else ''}. "
              f"Choose yours below; <a href='/memory{q}'>shopper remembers it</a> for next time.</span></p>") if pending else ""
    tips = [(r, tip_line(settings, r)) for r in result.items if r.tip]
    tips_html = (f"<h2>{icon('package')}Better-value packs</h2><div class=panel><ul>" + "".join(
        f"<li>{escape(r.request.query)}: <a href='{escape(r.tip.offer.url)}' target='_blank' rel='noopener'>{escape(line)}</a></li>"
        for r, line in tips) + "</ul></div>") if tips else ""
    lines = "".join(_line_html(result, settings, i, base, q, default_rule) for i in range(n))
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
           + (f"<a class=go href='#pick-{first_pick}'>{icon('list-checks')}Choose products</a>" if first_pick is not None else
              f"<a class=go href='#plan'>{icon('receipt-text')}Best plan</a>")
           + f"<a href='/{q}'>{icon('plus')}New list</a></nav>") if base else ""
    undo_html = (f"<div class=notice><form method=post action='{escape(base)}/undo{q}' class=inline><b>Line removed.</b> "
                 f"<button class=link>Undo</button></form></div>" if undo and base else "")
    refresh = "<!--refresh-->" if base else ""  # filled when the page is served, once prices are old
    body = (f"{_orders_html(result, settings, options, base, q)}{_filters_html(result, settings, base, q)}<div class='panel plan'>{plan}</div>{undo_html}{refresh}{notice}{skipped_html(result, settings, chance, base, q)}"
            f"{_one_shop_html(result, settings, base, q)}{tips_html}"
            f"<h2>{icon('tag')}{'Choose your products and compare' if pending else 'Every price, item by item'}</h2>{lines}{notes_html}{bar}")
    script = (ROW_SCRIPT + NARROW_SCRIPT + "<script>document.querySelectorAll('button.copy').forEach(b=>b.addEventListener('click',async()=>{"
              "try{await navigator.clipboard.writeText(b.dataset.text);b.textContent='Copied. Opening the shop…'}"
              "catch(e){prompt('Copy this list',b.dataset.text)}if(b.dataset.url)window.open(b.dataset.url,'_blank','noopener')}))</script>")
    return page("Basket comparison", body + script, header)


def skipped_text(result: CompareResult, settings: Settings) -> str:
    """The shops that were not searched, and why."""
    n = len(result.skipped)
    if not n:
        return ""
    names = ", ".join(label(settings, p) for p in result.skipped[:3]) + (f" and {n - 3} more" if n > 3 else "")
    return f"Not searched: {names}. At {'its' if n == 1 else 'their'} last known prices, even 10% lower, {'it does' if n == 1 else 'they do'} not beat this plan."


def skipped_html(result: CompareResult, settings: Settings, chance: list[str], base: str | None, q: str) -> str:
    if not result.skipped:
        return ""
    n, names = len(result.skipped), escape(", ".join(label(settings, p) for p in result.skipped))
    kind = "Instashop shop" if all(p.startswith("instashop_") for p in result.skipped) else "slow shop"
    count = f"{n} {kind}{'s' if n != 1 else ''}"
    button = _button(base + "/rest", q, "Search it now" if n == 1 else "Search them now", {}, "quiet small", "search") if base else ""
    if chance and not (result.excluded or result.brands):  # with a filter on, the plan is not the best one by your own choice
        text = (f"<b>{'It' if n == 1 else f'{len(chance)} of them'} could win now.</b> {count} {'was' if n == 1 else 'were'} not searched, and this "
                f"comparison changed since. Could win: {escape(', '.join(label(settings, p) for p in chance[:4]))}{' and more' if len(chance) > 4 else ''}.")
        return f"<div class='notice skipped'>{icon('circle-help')}<div><p>{text}</p>{button}</div></div>"
    text = (f"<b>{count} not searched, to save time.</b> At {'its' if n == 1 else 'their'} last known prices, even 10% lower, "
            f"{'it does' if n == 1 else 'they do'} not beat this plan.")
    return (f"<div class='saving skipped'>{icon('store')}<div><p>{text}</p><details class=choose><summary>Which {'one' if n == 1 else 'ones'}</summary>"
            f"<p class='muted small'>{names}</p><p class='muted small'>An item shopper has not seen there in the "
            f"last 30 days counts as up to 25% cheaper than anywhere else. A bigger price drop since then is not visible here.</p></details>{button}</div></div>")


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
