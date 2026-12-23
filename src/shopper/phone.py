"""Reach shopper from your phone: Tailscale, a private https address that only your own devices can open."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .desktop import QUIET


@dataclass
class Phone:
    installed: bool = False  # Tailscale is on this PC
    signed_in: bool = False
    url: str = ""  # https address of the app, once Tailscale forwards to it


def tailscale() -> str | None:
    exe = shutil.which("tailscale")
    path = Path(os.environ.get("ProgramFiles", "")) / "Tailscale" / "tailscale.exe"
    return exe or (str(path) if path.is_file() else None)


def _run(*args: str, timeout: float = 15) -> tuple[int, str]:
    try:
        r = subprocess.run([tailscale() or "tailscale", *args], capture_output=True, text=True, errors="replace",
                           stdin=subprocess.DEVNULL, timeout=timeout, **QUIET)
        return r.returncode, r.stdout + ("\n" + r.stderr if r.returncode else "")
    except subprocess.TimeoutExpired as e:  # `serve` waits when https is off for the account, after it prints a link
        text = lambda b: b.decode(errors="replace") if isinstance(b, bytes) else b or ""  # noqa: E731
        return 124, text(e.stdout) + "\n" + text(e.stderr)
    except OSError as e:
        return 127, str(e)


def _json(*args: str) -> dict:
    code, out = _run(*args)
    try:
        return json.loads(out) if code == 0 else {}
    except ValueError:
        return {}


def state(port: int) -> Phone:
    if not tailscale():
        return Phone()
    s = _json("status", "--json")
    if s.get("BackendState") != "Running":
        return Phone(installed=True)
    for host, web in (_json("serve", "status", "--json").get("Web") or {}).items():
        proxy = ((web.get("Handlers") or {}).get("/") or {}).get("Proxy", "")
        if re.search(rf"(127\.0\.0\.1|localhost):{port}/?$", proxy):
            name, _, at = host.rpartition(":")
            return Phone(True, True, f"https://{name}" + ("" if at == "443" else f":{at}"))
    return Phone(True, True)


def turn_on(port: int) -> tuple[bool, str]:
    """Forward the private https address to shopper. Returns (worked, what to do next)."""
    code, out = _run("serve", "--bg", str(port), timeout=25)
    if code == 0:
        return True, ""
    link = re.search(r"https://login\.tailscale\.com/\S+", out)
    if link:
        return False, link.group(0)
    return False, out.strip()[-400:] or "Tailscale gave no answer."


def qr_svg(url: str) -> str:
    """A QR code as inline SVG. Drawn on this PC: the link holds your access key, so no web service sees it."""
    import segno

    return segno.make(url, error="m").svg_inline(scale=5, border=3, dark="#0F172A", light="#FFFFFF")
