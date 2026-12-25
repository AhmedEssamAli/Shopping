"""shopper — command line.

  shopper platforms                     status of every platform
  shopper login <platform|all>          sign in once in the persistent browser profile
  shopper capture <platform>            record a platform's search traffic for calibration
  shopper search "<item>"               compare one item
  shopper basket "<list>" | -f FILE     compare a basket (one item per line)
  shopper health                        check sessions and live adapters
  shopper browser-check                 check that shopper can attach to Shopping Chrome, and how fast
  shopper watch-check                   re-price all watches now and print alerts
  shopper talabat-shops                 list every talabat grocery shop that delivers to you
  shopper instashop-shops [--save]      list (or save, for all_shops) the Instashop shops for your address
  shopper refresh talabat               re-read all talabat shop catalogues now (or one: talabat_<id>)
  shopper backup [--to FOLDER]          copy the database now (serve does it daily)
  shopper restore <file>                put a backup back (stop shopper serve first)
  shopper serve                         run Telegram bot + web page (home PC)
  shopper stats [--days 30]             the bulk-ordering measures from your own use
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from .app import HOUSEHOLD, App
from .adapters.talabat_pages import TalabatPageAdapter
from .browser import capture, login
from .catalog import grow
from .config import load_settings
from .models import ItemRequest
from .parsing import parse_list
from .report import debug_text, to_html


def _cmd_platforms(args) -> None:
    s = load_settings()
    for p in s.platforms.values():
        fee = "fees verified" if p.fees.verified else "fees not verified"
        print(f"{p.name:10} {p.status:8} {'on ' if p.enabled else 'off'}  {p.label}  ({fee})")


async def _cmd_login(args) -> None:
    app = App()
    # Only the browser platforms have a login; the catalogues and talabat need none.
    names = [n for n, a in app.adapters.items() if a.needs_browser] if args.platform == "all" else [args.platform]
    for n in names:
        a = app.adapters.get(n)
        if not a:
            sys.exit(f"Unknown platform: {n}")
        await login(app.settings, a.label, a.login_url)
    await app.close()


def _cmd_stats(args) -> None:
    from .stats import measures
    from .store import Store
    m = measures(Store(load_settings().db_path).events(), args.days)
    secs = m["review_to_compare_s"]
    print(f"Last {m['days']} days: {m['comparisons']} comparisons")
    print(f"  Checking a list (review to Compare): {'%d min %02d s' % divmod(secs, 60) if secs is not None else 'no data'}"
          "   target under 2 min")
    print(f"  Quantity changes without a new search: {m['qty_changes']}"
          + (f" ({m['qty_changes_per_comparison']} per comparison)" if m["comparisons"] else ""))
    if m["search_s"] is not None:
        print(f"  Time of a comparison: {m['search_s'] // 60} min {m['search_s'] % 60:02d} s"
              + (f"; Instashop shops left out: {m['slow_left_out']} of {m['slow_shops']}" if m["slow_shops"] else ""))
    if m["questions_per_comparison"] is not None:
        print(f"  \"Which one do you mean?\": {m['questions_per_comparison']:g} per comparison"
              + (f", {m['questions_per_comparison_before']:g} before" if m["questions_per_comparison_before"] is not None else ""))
    print(f"  Split plans with every order ticked Done: {m['split_plans_all_done']} of {m['split_plans']}"
          + (f" ({m['all_done_pct']}%)" if m["all_done_pct"] is not None else "") + "   target 80%")


async def _cmd_capture(args) -> None:
    app = App()
    a = app.adapters.get(args.platform)
    if not a:
        sys.exit(f"Unknown platform: {args.platform}. Choose one of: {', '.join(sorted(app.adapters))}")
    await capture(app.settings, args.platform, a.login_url)
    await app.close()


async def _compare(requests: list[ItemRequest], args) -> None:
    app = App()
    if args.platforms:
        only = set(args.platforms.split(","))
        for p in app.settings.platforms.values():
            p.enabled = p.name in only
    if args.debug:
        for a in app.adapters.values():
            if hasattr(a, "keep_page"):
                a.keep_page = True
    try:
        result, text, rid = await app.run(requests, max_orders=args.max_orders, exact_only=args.exact, everything=args.all or args.debug)
        print(text)
        if args.debug:
            print(debug_text(result, app.settings))
        if args.push:
            print("\nCart push:")
            print("\n".join(await app.push_carts(result)))
        if args.html:
            Path(args.html).write_text(to_html(result, app.settings, app.adapters), encoding="utf-8")
            print(f"\nHTML saved to {args.html}")
    finally:
        await app.close()


async def _cmd_search(args) -> None:
    # The same parser as the bot and the web page: "2 milk 1L" is 2 × milk, Arabic is translated.
    from .parsing import parse_list

    requests = parse_list(args.item, load_settings().anthropic_key)[:1] or [ItemRequest(args.item, 1)]
    await _compare(requests, args)


async def _cmd_basket(args) -> None:
    text = Path(args.file).read_text(encoding="utf-8") if args.file else (args.items or "")
    requests = parse_list(text, load_settings().anthropic_key)
    if not requests:
        sys.exit("Empty list.")
    await _compare(requests, args)


async def _cmd_health(args) -> None:
    app = App()
    print(data_report(app.settings))
    try:
        for p in app.settings.platforms.values():
            a = app.adapters.get(p.name)
            if not p.enabled or a is None:
                print(f"{p.name:10} off")
                continue
            if p.status == "live":
                try:
                    n = len(await a.search("milk", 3))
                    print(f"{p.name:10} live     search ok ({n} results)")
                except Exception as e:
                    print(f"{p.name:10} live     FAILED {type(e).__name__}: {e}")
            elif app.browser:
                n = await app.browser.cookie_count(a.login_url)
                hint = "" if n else "  -> run: shopper login " + p.name
                print(f"{p.name:10} browser  {n} cookies in profile{hint}")
    finally:
        await app.close()


async def _cmd_watch_check(args) -> None:
    from .watcher import check_watches

    app = App()
    try:
        alerts = await check_watches(app)
        for w in app.store.list_watches():
            print(f"#{w.id} chat {w.chat_id}: {w.query} -> {w.last_price} ({w.last_platform})")
        print("\n".join(a.text for a in alerts) or "No alerts.")
        for a in alerts:
            title, _, rest = a.text.partition("\n")
            await app.notify(title, rest.split("\n")[0], a.url)
        alerts = [a for a in alerts if a.chat_id != HOUSEHOLD]  # those were made in the app
        if alerts and app.settings.telegram_token:
            # This check saved the new prices, so the bot will not alert again: send them now.
            from telegram import Bot

            from .bot import alert_keyboard

            async with Bot(app.settings.telegram_token) as bot:
                for a in alerts:
                    await bot.send_message(a.chat_id, a.text, disable_web_page_preview=True, reply_markup=alert_keyboard(a))
            print(f"Sent {len(alerts)} alert(s) to Telegram.")
    finally:
        await app.close()


async def _cmd_refresh(args) -> None:
    app = App()
    try:
        names = [n for n in app.adapters if n.startswith("talabat_")] if args.platform == "talabat" else [args.platform]
        for n in names:
            a = app.adapters.get(n)
            if isinstance(a, TalabatPageAdapter):
                print(f"{a.label}: read in Shopping Chrome, one aisle at a time, when a search needs it. Nothing to refresh.")
                continue
            if not hasattr(a, "refresh"):
                sys.exit(f"{n} has no catalogue to refresh.")
            snap = await a.refresh()
            old = sum(1 for i in snap["items"] if i.get("at"))
            print(f"{a.label}: {len(snap['items']) - old} prices read now, {old} older ones kept, "
                  f"{snap.get('failed', 0)} of {snap.get('aisles', '?')} aisles failed")
            if snap.get("blocked"):  # the check is for the whole site, so the other shops would get it too
                sys.exit("STOPPED: talabat shows a bot check on this connection. shopper does not go around it, and did not "
                         "ask for the other shops. It tries again by itself after 6 hours.")
    finally:
        await app.close()


async def _cmd_talabat_shops(args) -> None:
    from .adapters import list_shops

    s = load_settings()
    o = next((p.options for p in s.platforms.values() if p.options.get("talabat_branch")), {})
    shops = await list_shops(int(o.get("area_id", 8192)), o.get("area_slug", "tagammoa-5-sodic"))
    on = {int(p.options["branch_id"]) for p in s.platforms.values() if p.options.get("talabat_branch")}
    for v in sorted(shops, key=lambda v: v["name"].lower()):
        if "charity" in v["kind"].lower():
            continue
        mark = "*" if v["branch_id"] in on else " "
        print(f"{mark} {v['name'][:28]:28} fee {str(v['delivery_fee']):>5} min {str(v['min_order']):>4}  {v['kind'][:40]}")
        print(f'    {{branch_id = {v["branch_id"]}, slug = "{v["slug"]}", label = "{v["name"]} (talabat)"}},')
    print("\n* = already in config/platforms.toml. Paste lines into [talabat] shops to add more.")


async def _cmd_instashop_shops(args) -> None:
    from .adapters.instashop import list_shops
    from .browser import BrowserSession

    s = load_settings()
    on = {p.options.get("slug") for p in s.platforms.values() if p.options.get("instashop_shop")}
    session = BrowserSession(s)
    try:
        shops = await list_shops(session, args.url)
    finally:
        await session.close()
    if args.save:
        import json

        from .config import INSTASHOP_CACHE
        path = s.home / INSTASHOP_CACHE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(shops, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Saved {len(shops)} Instashop shops to {path}. With all_shops = true in [instashop], "
              "every one is searched from now on (restart shopper serve).")
        return
    for v in sorted(shops, key=lambda v: (v["name"] or v["slug"]).lower()):
        mark = "*" if v["slug"] in on else " "
        name = v["name"] or v["slug"].replace("-", " ").title()
        print(f"{mark} {name[:40]}")
        print(f'    {{slug = "{v["slug"]}", label = "{name} (Instashop)"}},')
    print(f"\n{len(shops)} shops. * = already in config/platforms.toml. Paste lines into [instashop] shops to add more;"
          " each one is searched in Shopping Chrome, so pick the few you use.")


async def _cmd_browser_check(args) -> None:
    import time

    from .browser import BrowserSession, cdp_info

    s = load_settings()
    url = os.environ.get("BROWSER_CDP_URL", "").strip()
    if not url:
        sys.exit("BROWSER_CDP_URL is empty in .env: shopper launches its own Chrome instead (see README).")
    info = await cdp_info(url)
    if info is None:
        sys.exit(f"Nothing answers at {url}. Start Shopping Chrome: scripts\\windows\\start-shopping-chrome.cmd")
    print(f"Found {info['browser']} with {info['tabs']} open tabs at {url}.")
    t0 = time.monotonic()
    session = BrowserSession(s)
    try:
        page = await session.new_page()
        print(f"Attached in {time.monotonic() - t0:.1f}s.")
        await page.goto("https://www.noon.com/egypt-en/", wait_until="domcontentloaded", timeout=45000)
        print(f"Opened noon in a background tab: {await page.title()!r}")
        await page.close()
    finally:
        await session.close()
    print("OK: Shopping Chrome is ready.")


def _cmd_backup(args) -> None:
    from .store import Store

    s = load_settings()
    folder = Path(args.to).expanduser() if args.to else s.backups
    print(f"Saved {Store(s.db_path).backup(folder)}")


def _cmd_restore(args) -> None:
    """Checks the backup, keeps today's database beside it, then copies the backup in."""
    import sqlite3

    from .store import Store, copy_database

    s, source = load_settings(), Path(args.file).expanduser()
    if not source.is_file():
        sys.exit(f"No such file: {source}")
    db = sqlite3.connect(source)
    try:
        ok = db.execute("PRAGMA quick_check").fetchone()[0] == "ok" and db.execute("SELECT COUNT(*) FROM lists").fetchone()
    except sqlite3.DatabaseError:
        ok = False
    if not ok:
        sys.exit(f"{source} is not a good shopper backup. Nothing was changed.")
    if s.db_path.exists():
        before = s.db_path.with_name(f"before-restore-{datetime.now():%Y%m%d-%H%M%S}.sqlite3")
        copy_database(Store(s.db_path).db, before)
        print(f"Kept the current database as {before}")
    copy_database(db, s.db_path)
    db.close()
    print(f"Restored {source}. Start shopper serve again.")


def data_report(s) -> str:
    """For `shopper health`: is the data intact, how big is it, and when was it last backed up."""
    from .store import Store, backups

    store, last = Store(s.db_path), next(iter(backups(s.backups)), None)
    rows = store.db.execute("SELECT COUNT(*) FROM offers").fetchone()[0]
    return (f"data       {'ok' if store.intact() else 'DAMAGED: run shopper restore <backup>'}  "
            f"{s.db_path.stat().st_size / 1e6:.1f} MB, {rows:,} prices kept\n"
            f"backup     {last if last else 'none yet: run shopper backup'}")


def names_seen(app, per_shop: int = 5000) -> list[str]:
    """Listing names this PC has seen: past searches and the talabat catalogues."""
    names = app.store.recent_names()
    for name, a in app.adapters.items():
        if name.startswith("talabat_"):
            names += a.titles()[:per_shop]
    return list(dict.fromkeys(names))


async def backup_loop(app) -> None:
    """One copy when shopper starts and one a day after that."""
    while True:
        try:
            app.store.backup(app.settings.backups)
        except Exception as e:
            print(f"Backup failed: {type(e).__name__}: {e}")
        await asyncio.sleep(24 * 3600)


async def restock_loop(app) -> None:
    """The weekly restock list, at the time you chose."""
    from .restock import tell

    while True:
        try:
            await tell(app)
        except Exception as e:
            print(f"Restock list failed: {type(e).__name__}: {e}")
        await asyncio.sleep(60)


async def home_pc_loop(app) -> None:
    """Find the phone address by itself, and keep the PC awake while it is plugged in, if you chose that."""
    from . import desktop, phone

    s = app.settings
    if desktop.WINDOWS and os.environ.get("SHOPPER_KEEPER"):
        await asyncio.to_thread(desktop.autostart_once, app.store, s.home)
    while True:
        try:
            if s.web_base_url.startswith("http://127.0.0.1"):  # .env has no phone address: use Tailscale's
                found = await asyncio.to_thread(phone.state, s.web_port)
                s.web_base_url = found.url or s.web_base_url
            keep_awake(app.store.pref("keep_awake") == "1")
        except Exception as e:
            print(f"Phone address check failed: {type(e).__name__}: {e}")
        await asyncio.sleep(60)


def keep_awake(on: bool) -> bool:
    """Tell Windows not to sleep while plugged in. Closing the lid still sleeps, as Windows is set to."""
    if sys.platform != "win32":
        return False
    import ctypes

    class Power(ctypes.Structure):
        _fields_ = [("ac", ctypes.c_byte), ("flag", ctypes.c_byte), ("percent", ctypes.c_byte), ("saver", ctypes.c_byte),
                    ("left", ctypes.c_ulong), ("full", ctypes.c_ulong)]
    p = Power()
    plugged = bool(ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(p))) and p.ac == 1
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | (0x1 if on and plugged else 0))
    return on and plugged


def ensure_web_token(home: Path) -> str:
    """A random access key for the web page, created once and kept in SHOPPER_HOME."""
    import secrets

    path = home / "web_token"
    if path.exists() and path.read_text().strip():
        return path.read_text().strip()
    home.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(16)
    path.write_text(token)
    return token


async def _cmd_serve(args) -> None:
    import uvicorn

    from .bot import build_bot, setup_menu, watch_loop
    from .web import create_app

    app = App()
    s = app.settings
    if not s.web_token:
        s.web_token = ensure_web_token(s.home)
        print("WEB_TOKEN was empty, so the web page was open to anyone who can reach it. Using the key saved in "
              f"{s.home / 'web_token'} instead; put it in .env as WEB_TOKEN to keep it.")
    server = uvicorn.Server(uvicorn.Config(create_app(app), host=s.web_host, port=s.web_port, log_level="info", timeout_graceful_shutdown=5))
    bot = None
    loop_task = None
    if s.telegram_token:
        bot = build_bot(app)
        await bot.initialize()
        await setup_menu(bot)
        await bot.start()
        await bot.updater.start_polling()
        print("Telegram bot running.")
    else:
        print("TELEGRAM_BOT_TOKEN not set: the app works without it.")
    loop_task = asyncio.create_task(watch_loop(app, bot, s.watch_interval_hours * 3600))
    print(f"Watches re-checked every {s.watch_interval_hours:g} h.")
    app.stop = lambda code: (app.exit_codes.append(code), setattr(server, "should_exit", True))
    print(f"Web page: {s.web_base_url}/{'?t=' + s.web_token if s.web_token else ''}")
    async def warm_talabat() -> None:  # one shop at a time, so talabat sees a polite request rate
        for name, a in app.adapters.items():
            if name.startswith("talabat_") and s.platforms[name].enabled:
                try:
                    await a.snapshot(wait=True)
                except Exception as e:
                    print(f"{a.label}: catalogue download failed: {e}")
        await asyncio.to_thread(grow, names_seen(app))  # with today's catalogues, the item tree knows more brands and sizes
    warm = asyncio.create_task(warm_talabat())  # so the first search is fast
    saver = asyncio.create_task(backup_loop(app))
    helper = asyncio.create_task(home_pc_loop(app))
    weekly = asyncio.create_task(restock_loop(app))
    try:
        await server.serve()
    finally:
        saver.cancel()
        helper.cancel()
        weekly.cancel()
        warm.cancel()
        if loop_task:
            loop_task.cancel()
        if bot:
            await bot.updater.stop()
            await bot.stop()
            await bot.shutdown()
        await app.close()
    if app.exit_codes:
        sys.exit(app.exit_codes[-1])


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(prog="shopper", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("platforms").set_defaults(fn=_cmd_platforms, sync=True)
    p = sub.add_parser("login"); p.add_argument("platform"); p.set_defaults(fn=_cmd_login)
    p = sub.add_parser("capture"); p.add_argument("platform"); p.set_defaults(fn=_cmd_capture)
    p = sub.add_parser("stats"); p.add_argument("--days", type=int, default=30); p.set_defaults(fn=_cmd_stats, sync=True)
    for name, fn in (("search", _cmd_search), ("basket", _cmd_basket)):
        p = sub.add_parser(name)
        if name == "search":
            p.add_argument("item")
        else:
            p.add_argument("items", nargs="?")
            p.add_argument("-f", "--file")
        p.add_argument("--exact", action="store_true", help="only exact matches")
        p.add_argument("--max-orders", type=int, default=None)
        p.add_argument("--html", help="also write the comparison table to this file")
        p.add_argument("--platforms", help="comma-separated subset, e.g. gourmet,seoudi")
        p.add_argument("--all", action="store_true", help="also search the slow shops that cannot win at their last prices")
        p.add_argument("--debug", action="store_true", help="show every platform's top candidates and scores")
        p.add_argument("--push", action="store_true", help="add the best plan to your carts where supported (noon, Amazon)")
        p.set_defaults(fn=fn)
    sub.add_parser("health").set_defaults(fn=_cmd_health)
    sub.add_parser("watch-check").set_defaults(fn=_cmd_watch_check)
    p = sub.add_parser("refresh"); p.add_argument("platform"); p.set_defaults(fn=_cmd_refresh)
    sub.add_parser("talabat-shops").set_defaults(fn=_cmd_talabat_shops)
    sub.add_parser("browser-check").set_defaults(fn=_cmd_browser_check)
    p = sub.add_parser("instashop-shops"); p.add_argument("--url", default="https://instashop.com/en-eg")
    p.add_argument("--save", action="store_true", help="save the list so all_shops = true searches every shop")
    p.set_defaults(fn=_cmd_instashop_shops)
    p = sub.add_parser("backup"); p.add_argument("--to", help="folder (default: BACKUP_DIR, else ~/.shopper/backups)")
    p.set_defaults(fn=_cmd_backup, sync=True)
    p = sub.add_parser("restore"); p.add_argument("file"); p.set_defaults(fn=_cmd_restore, sync=True)
    sub.add_parser("serve").set_defaults(fn=_cmd_serve)
    args = ap.parse_args(argv)
    if getattr(args, "sync", False):
        args.fn(args)
    else:
        asyncio.run(args.fn(args))


if __name__ == "__main__":
    main()
