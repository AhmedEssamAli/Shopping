"""shopper as a desktop app: one icon starts everything, with no console window.

``python -m shopper.desktop``            open the app window; start the server first if it is not running
``python -m shopper.desktop background`` start the server only (at sign-in, if you turned that on in Settings)
``python -m shopper.desktop install``    Desktop and Start menu shortcuts (Windows)
``python -m shopper.desktop uninstall``  remove those shortcuts; your data stays
``python -m shopper.desktop keep``       internal: runs the server and starts it again after a crash or an update

Closing the window does not stop the server: the phone still needs it. Settings > Stop shopper does.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from .config import REPO_ROOT, load_settings

RESTART, UPDATE = 75, 76  # exit codes of the server that ask the keeper to start it again
WINDOWS = sys.platform == "win32"
# The server and its helpers must not open a console window.
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if WINDOWS else {}
SHORTCUT = "shopper.lnk"


def ping(url: str) -> bool:
    """Does shopper (and not another program) answer at ``url``?"""
    import httpx

    try:
        return httpx.get(f"{url}/ping", timeout=2, trust_env=False).json().get("app") == "shopper"
    except Exception:  # noqa: BLE001 - closed port, another program, or an old shopper
        return False


def local_url(s) -> str:
    host = "127.0.0.1" if s.web_host in ("0.0.0.0", "::", "") else s.web_host
    return f"http://{host}:{s.web_port}"


def port_taken(s) -> bool:
    import socket

    with socket.socket() as sock:
        sock.settimeout(1)
        return sock.connect_ex((local_url(s).split("/")[2].split(":")[0], s.web_port)) == 0


# --- the browser ---

def find_browser(edge_first: bool = False) -> str | None:
    """Google Chrome, or Microsoft Edge, which every Windows 11 PC has."""
    roots = [os.environ.get(k, "") for k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
    chrome = [Path(r) / "Google/Chrome/Application/chrome.exe" for r in roots if r]
    edge = [Path(r) / "Microsoft/Edge/Application/msedge.exe" for r in roots if r]
    for exe in edge + chrome if edge_first else chrome + edge:
        if exe.exists():
            return str(exe)
    return None


def open_window(url: str) -> None:
    """The app in its own window, without tabs or an address bar."""
    exe = find_browser() if WINDOWS else None
    if exe:
        subprocess.Popen([exe, f"--app={url}"])
    else:
        import webbrowser

        webbrowser.open(url)


def start_shopping_chrome(cdp_url: str, page: str | None = None) -> bool:
    """Open "Shopping Chrome", the Chrome window that is signed in to the shops. With ``page`` it opens in front of
    you, to sign in; without, minimised. False when this PC has no Chrome or the address is not this PC."""
    from urllib.parse import urlsplit

    where = urlsplit(cdp_url)
    roots = [os.environ.get(k, "") for k in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
    exe = next((str(p) for r in roots if r and (p := Path(r) / "Google/Chrome/Application/chrome.exe").exists()), None)
    if not (WINDOWS and exe and where.hostname in ("127.0.0.1", "localhost")):
        return False
    show = {}
    if not page:
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = 7  # SW_SHOWMINNOACTIVE: minimised, and your window keeps the focus
        show["startupinfo"] = info
    # The same profile as scripts\windows\start-shopping-chrome.cmd, so you stay signed in.
    subprocess.Popen([exe, f"--remote-debugging-port={where.port or 9222}", "--remote-debugging-address=127.0.0.1",
                      f"--user-data-dir={Path(os.environ['LOCALAPPDATA']) / 'shopper-chrome'}", "--no-first-run",
                      page or "about:blank"], **show)
    return True


# --- the server ---

def log_path(home: Path) -> Path:
    return home / "serve.log"


def update(home: Path) -> str:
    """Get the newest version of this branch and its libraries. Never overwrites your own changes."""
    def run(*cmd: str) -> tuple[bool, str]:
        r = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, errors="replace", timeout=900,
                           stdin=subprocess.DEVNULL, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, **QUIET)
        return r.returncode == 0, (r.stdout + r.stderr).strip()

    try:
        ok, out = run("git", "pull", "--ff-only")
        if ok:
            ok, out2 = run(sys.executable.replace("pythonw.exe", "python.exe"), "-m", "pip", "install", "-q", "-e", ".")
            out += "\n" + out2
    except (OSError, subprocess.TimeoutExpired) as e:
        ok, out = False, f"{type(e).__name__}: {e}"
    text = "Updated" if ok else "The update failed, so the version you had is still running"
    (home / "update.json").write_text(json.dumps({"at": datetime.now().astimezone().isoformat(), "ok": ok,
                                                  "text": text, "log": out[-2000:]}), encoding="utf-8")
    return out


def keep(command: list[str] | None = None) -> int:
    """Run the server; start it again after a restart request, an update or a crash."""
    home = load_settings().home
    home.mkdir(parents=True, exist_ok=True)
    log = log_path(home)
    if log.exists() and log.stat().st_size > 5_000_000:
        log.replace(log.with_suffix(".old.log"))
    command = command or [sys.executable.replace("pythonw.exe", "python.exe"), "-u", "-m", "shopper.cli", "serve"]
    env = {**os.environ, "SHOPPER_KEEPER": "1", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    crashes = 0
    while True:
        started = time.monotonic()
        with log.open("a", encoding="utf-8", errors="replace") as out:
            out.write(f"\n--- {datetime.now():%Y-%m-%d %H:%M:%S} shopper starts\n")
            out.flush()
            code = subprocess.run(command, cwd=REPO_ROOT, env=env, stdout=out, stderr=out, stdin=subprocess.DEVNULL,
                                  **QUIET).returncode
            if code == UPDATE:
                out.write(update(home) + "\n")
        if code in (RESTART, UPDATE):
            crashes = 0
        elif code == 0:
            return 0
        else:
            crashes = 1 if time.monotonic() - started > 300 else crashes + 1
            if crashes >= 5:  # it cannot run: the launcher shows the end of the log
                return code
            time.sleep(min(2 ** crashes, 30))


def ensure_server(s, wait_s: float = 60) -> str | None:
    """Start the server in the background unless it already runs. Returns what went wrong, or None."""
    url = local_url(s)
    if ping(url):
        return None
    if port_taken(s):
        return (f"Another program uses port {s.web_port}. If it is an older shopper in a black window, close that window. "
                "Otherwise restart the PC, then open shopper again.")
    flags = {}
    if WINDOWS:
        flags["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        flags["start_new_session"] = True
    child = subprocess.Popen([sys.executable, "-m", "shopper.desktop", "keep"], cwd=REPO_ROOT, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        if ping(url):
            return None
        if child.poll() is not None:
            break
        time.sleep(0.3)
    log = log_path(s.home)
    tail = "\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-8:]) if log.exists() else ""
    return f"shopper did not start. The end of {log}:\n\n{tail}"


def tell(text: str) -> None:
    if WINDOWS:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, text, "shopper", 0x30)
    else:
        print(text, file=sys.stderr)


# --- Windows shortcuts ---

def _ico(path: Path) -> Path:
    """The app icon as .ico: a PNG inside the small Windows header."""
    import struct

    from .pwa import icon_png

    png = icon_png(256)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(struct.pack("<HHH", 0, 1, 1) + struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), 22) + png)
    return path


_FOLDERS = "$w=New-Object -ComObject WScript.Shell;$d=@{Desktop=$w.SpecialFolders('Desktop');" \
           "Programs=$w.SpecialFolders('Programs');Startup=$w.SpecialFolders('Startup')};"


def _powershell(script: str) -> str:
    exe = shutil.which("powershell") or shutil.which("pwsh") or "powershell"
    r = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                        "$ErrorActionPreference='Stop';" + script], capture_output=True, text=True, errors="replace", **QUIET)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip())
    return r.stdout.strip()


def _drop_old_task() -> bool:
    """The scheduled task of install-autostart.cmd would start shopper at every sign-in. False: it is still there."""
    if subprocess.run(["schtasks", "/Query", "/TN", "shopper"], capture_output=True, **QUIET).returncode == 0:
        subprocess.run(["schtasks", "/End", "/TN", "shopper"], capture_output=True, **QUIET)
        gone = subprocess.run(["schtasks", "/Delete", "/TN", "shopper", "/F"], capture_output=True, **QUIET).returncode == 0
        print("Replaced the old start task." if gone else
              'Could not remove the old start task. Run as administrator: schtasks /Delete /TN "shopper" /F')
        return gone
    return True


def _quote(x) -> str:
    return "'" + str(x).replace("'", "''") + "'"


def _shortcut(folder: str, icon: Path, args: str = "") -> str:
    return (f"$l=$w.CreateShortcut((Join-Path $d.{folder} '{SHORTCUT}'));"
            f"$l.TargetPath={_quote(Path(sys.executable).with_name('pythonw.exe'))};"
            f"$l.Arguments='-m shopper.desktop{args}';$l.WorkingDirectory={_quote(REPO_ROOT)};"
            f"$l.IconLocation={_quote(icon)};$l.Description='Cheapest basket in New Cairo';$l.Save();")


def set_autostart(home: Path, on: bool) -> bool:
    """Start with Windows, or not. Off also removes what older versions and guides put there: the sign-in shortcut, a
    shortcut to a file in shopper's folder (Shopping Chrome), and the scheduled task. Nothing else in the Startup
    folder is touched. Returns False when Windows refused a part of it."""
    if not WINDOWS:
        return True
    if on:
        _powershell(_FOLDERS + _shortcut("Startup", _ico(home / "shopper.ico"), " background"))
        return True
    gone = _drop_old_task()
    _powershell(_FOLDERS + f"$home2={_quote(str(REPO_ROOT).rstrip(chr(92)) + chr(92))};"
                "Get-ChildItem -LiteralPath $d.Startup -Filter *.lnk|%{$l=$w.CreateShortcut($_.FullName);"
                f"if($_.Name -eq '{SHORTCUT}' -or $l.TargetPath.StartsWith($home2,'OrdinalIgnoreCase')"
                " -or $l.Arguments -like '*start-shopping-chrome*'){Remove-Item -LiteralPath $_.FullName}};"
                "Get-ChildItem -LiteralPath $d.Startup -Filter 'start-shop*.cmd'|Remove-Item")
    return gone


def autostart_once(store, home: Path) -> None:
    """shopper used to start with Windows. Since 2026-12-23 it does so only if you turn it on, so take the old
    shortcuts away once."""
    if store.pref("autostart") is None:
        try:
            done = set_autostart(home, False)
            store.set_pref("autostart", "0" if done else "task")
        except Exception as e:  # noqa: BLE001 - try again at the next start
            print("Could not turn off the start with Windows:", e, file=sys.stderr)


def install() -> None:
    from .cli import ensure_web_token

    s = load_settings()
    ensure_web_token(s.home)
    if not WINDOWS:
        sys.exit("The shortcuts are for Windows. Here, run: python -m shopper.desktop")
    from .store import Store

    icon = _ico(s.home / "shopper.ico")
    _powershell(_FOLDERS + _shortcut("Desktop", icon) + _shortcut("Programs", icon))
    autostart_once(Store(s.db_path), s.home)
    print("Installed: shopper is on your Desktop and in the Start menu. It starts when you open it.")


def uninstall() -> None:
    _powershell(_FOLDERS + f"$d.Values|%{{$p=Join-Path $_ '{SHORTCUT}';if(Test-Path $p){{Remove-Item $p}}}}")
    print("Shortcuts removed. Your data is still in", load_settings().home)


def main(argv: list[str] | None = None) -> int:
    mode = next(iter(sys.argv[1:] if argv is None else argv), "open")
    if sys.stdout is None:  # pythonw has no console, and libraries write to it
        sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
    if mode == "keep":
        return keep()
    if mode == "install":
        install()
        return 0
    if mode == "uninstall":
        uninstall()
        return 0
    if mode not in ("open", "background"):
        print(__doc__)
        return 2
    from urllib.parse import quote

    from .cli import ensure_web_token

    s = load_settings()
    token = s.web_token or ensure_web_token(s.home)
    problem = ensure_server(s)
    if problem:
        if mode == "open":
            tell(problem)
        return 1
    if mode == "open":
        open_window(f"{local_url(s)}/?t={quote(token)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
