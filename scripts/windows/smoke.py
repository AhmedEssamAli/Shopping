"""After "Install shopper.cmd": does shopper really work on Windows, from its icon? Run by GitHub Actions.

It uses the real home folder, so do not run it on the PC where you use shopper."""
import asyncio
import json
import os
import sys
import time
from pathlib import Path

import httpx

from shopper import cli, desktop
from shopper.browser import BrowserSession, cdp_info

if not os.environ.get("CI"):
    sys.exit("Only for the test machine.")


def wait_for(what, ok, seconds=90):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if ok():
                return print("ok  ", what, flush=True)
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    log = desktop.log_path(desktop.load_settings().home)
    print("FAIL", what, "\n", log.read_text(encoding="utf-8", errors="replace")[-3000:] if log.exists() else "no log")
    sys.exit(1)


s = desktop.load_settings()
url, get = desktop.local_url(s), lambda path: httpx.get(url + path, trust_env=False, timeout=20)
folders = desktop._powershell(desktop._FOLDERS + "$d.Desktop;$d.Programs;$d.Startup").splitlines()
icon = [Path(f) / desktop.SHORTCUT for f in folders]
wait_for("icons on the Desktop and in the Start menu, none at sign-in", lambda: [p.exists() for p in icon] == [True, True, False], 1)
os.startfile(icon[1])  # the Start menu icon, with nothing running
wait_for("the icon starts the server", lambda: desktop.ping(url))
key = s.web_token
wait_for("the home page opens", lambda: "What do you need?" in get(f"/?t={key}").text, 30)
wait_for("update and stop buttons are there", lambda: "Update shopper" in get(f"/?t={key}").text, 5)
httpx.post(f"{url}/app/autostart?t={key}", trust_env=False, timeout=60)
wait_for("Settings turns the start with Windows on", icon[2].exists, 10)
httpx.post(f"{url}/app/autostart?t={key}", trust_env=False, timeout=60)
wait_for("and off again", lambda: not icon[2].exists(), 10)
boot = get("/ping").json()["boot"]
httpx.post(f"{url}/app/restart?t={key}", trust_env=False, timeout=20)
wait_for("restart", lambda: get("/ping").json()["boot"] != boot)
boot = get("/ping").json()["boot"]
httpx.post(f"{url}/app/update?t={key}", trust_env=False, timeout=20)
wait_for("update", lambda: get("/ping").json()["boot"] != boot, 240)
state = json.loads((s.home / "update.json").read_text(encoding="utf-8"))
print("ok  " if state["ok"] else "FAIL", state, flush=True)
if not state["ok"]:
    sys.exit(1)
os.startfile(icon[0])  # the Desktop icon, with the server already running


def app_windows():
    return desktop._powershell("(Get-CimInstance Win32_Process|?{$_.CommandLine -like '*--app=http://127.0.0.1*'}|measure).Count")


wait_for("the Desktop icon opens the app window", lambda: int(app_windows() or 0) > 0, 60)


async def chrome():
    session = BrowserSession(s)
    print("     Shopping Chrome before:", await cdp_info(session.cdp_url))
    page = await session.new_page()
    await page.goto(f"{url}/?t={key}")
    title = await page.title()
    await page.close()
    await session.close()
    return title


print("ok   Shopping Chrome opens by itself and shopper attaches:", asyncio.run(chrome()))
print("ok   keep awake:", cli.keep_awake(True), cli.keep_awake(False))
httpx.post(f"{url}/app/stop?t={key}", trust_env=False, timeout=20)
wait_for("stop", lambda: not desktop.port_taken(s), 30)
time.sleep(4)
wait_for("it stays stopped", lambda: not desktop.port_taken(s), 1)
