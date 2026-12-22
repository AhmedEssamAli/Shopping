# shopper: guide for Claude

A household tool. It compares grocery prices across shops that deliver to New Cairo and proposes the cheapest plan after fees. It runs on the owner's Windows PC (`shopper serve`); the phone uses a Telegram bot and a web app over Tailscale. Read `README.md` for behaviour, `docs/roadmap.md` for what is next.

## Commands

```
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest -q -n 4        # all tests; run before every commit
.venv/bin/shopper --help
```

Browser tests use Chromium at `/opt/pw-browsers/chromium` (override with `BROWSER_EXECUTABLE`).

## Hard rules

- Never bypass a login, captcha, bot check or encryption on any shop. Instashop's API is encrypted: read its page only.
- shopper never checks out and never pays.
- Never put a home address, cookie, token, order or phone number in the repo, a fixture, a commit or a pull request. Scrub captures first.
- Claude API calls go straight to Anthropic. No gateway, proxy or third-party provider.
- A cart push must never add an item twice. Claim it, save the claim, then touch the shop (`App.push_shop`).
- Label facts, assumptions and unknowns. A fee that is not known counts as 0 and the page must say so.

## How it fits together

`bot.py` and `web.py` are thin. Both call `app.py`, which owns every open comparison and its order state.
`service.compare` searches the shops; `service.assemble` matches and plans, and runs again without a search after any change.

| File | Job |
|---|---|
| `entry.py`, `parsing.py` | a typed line to six fields: item, brand, type, size, pieces, how many |
| `matching.py`, `memory.py`, `learner.py` | exact or close match; what you chose; what your answers taught |
| `optimizer.py` | cheapest plan for 1 to 4 orders, after fees and minimums |
| `store.py`, `saved.py` | SQLite, backups; open comparisons kept 7 days across restarts |
| `report.py` | all HTML and chat text of a result, and the CSS |
| `adapters/` | one reader per shop |

## Traps

- noon, Amazon, noon Minutes, Amazon Now and Instashop answer only from the owner's PC. A cloud session cannot test them live; use fixtures and ask for a `shopper ... --debug` folder.
- New per-comparison state in `App` must also go into `App._save` and `App._load`, or a restart loses it.
- Buttons carry the line's text or a key, never only a position: pages go stale.
- Pages are server-rendered strings. Escape every value with `html.escape`; quote class attributes that hold more than one class.
- Check pages at 390 px and 1200 px: no sideways scroll.

## Writing

Simplified technical English: short sentences, no emojis. Update `README.md` with any change in behaviour.
