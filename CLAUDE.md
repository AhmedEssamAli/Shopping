# shopper: guide for Claude

A household tool. It compares grocery prices across shops that deliver to New Cairo and proposes the cheapest plan after fees. It runs on the owner's Windows PC as an app (`python -m shopper.desktop`, installed by `Install shopper.cmd`); the phone uses the same web app over Tailscale. Telegram is optional: every function must also work in the app. Read `README.md` for behaviour, `docs/roadmap.md` for what is next.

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
| `catalog.py`, `data/`, `rowform.py` | the item tree (kind, brand, type, size, pack) and the item rows: one line or boxes |
| `matching.py`, `memory.py`, `learner.py` | exact or close match; what you chose; what your answers taught |
| `memorypage.py` | the page "What shopper remembers": forget, clear all, undo |
| `rules.py` | replacement rules per item; a replacement is never an exact match (`Match.replaced`) |
| `restock.py`, `restockpage.py` | what you bought (written by `App.mark_done`), how long one lasts, the weekly list |
| `shelf.py` | what each shop had the last time; `service._slow_shops` searches a slow shop (`Adapter.slow`) only while it can win |
| `optimizer.py` | cheapest plan for 1 to 4 orders, after fees and minimums |
| `store.py`, `saved.py` | SQLite, backups; open comparisons kept 7 days across restarts |
| `panel.py`, `phone.py`, `notify.py` | settings, fees, watches, savings; Tailscale link; encrypted push |
| `desktop.py` | the launcher: hidden server, restart, update, Windows shortcuts |
| `report.py` | all HTML and chat text of a result |
| `theme.py`, `icons.py` | colour tokens (light, dark), fonts, all CSS; Lucide icons, item tiles, shop marks |
| `adapters/` | one reader per shop |

## Traps

- noon, Amazon, noon Minutes, Amazon Now and Instashop answer only from the owner's PC. A cloud session cannot test them live; use fixtures and ask for a `shopper ... --debug` folder.
- talabat answers item requests with a bot check, from the cloud and the home PC (2026-12-25): stop there (`Blocked`), never go around it. talabat Mart and Carrefour are read as pages in Shopping Chrome (`talabat_pages.py`, `in_chrome` in the config), one page at a time; a check there stops both (`cache/talabat_check.json`). A new item kind needs a line in `data/talabat_aisles.txt`. A price that could not be read again keeps its own date (`at`). `Adapter.warning()` says what is wrong with a shop that still answered.
- `desktop.py` and `*.cmd` run on Windows only. GitHub Actions checks them (`scripts/windows/smoke.py`); read the check's annotations for the log.
- Keep the code valid for Python 3.11: no same-quote nesting inside f-strings.
- `data/catalog.json` is built: edit `kinds.txt` or `brands.txt`, then run `scripts/build_catalog.py build <folder>`. Never edit it by hand. It holds no product names or prices.
- Both ways of entering an item fill the same six form fields. `typed` is read on the server only when `item` is empty.
- `tree()` can be swapped while the server runs (`grow`): do not keep a `Kind` or the tree in a global.
- `CompareResult.platforms` holds only the shops that were searched; `skipped` holds the slow ones left out. The page must name them.
- A search runs as a `Job` (`App.start`). Do not make a page wait for the shops.
- New per-comparison state in `App` must also go into `App._save` and `App._load`, or a restart loses it.
- A new field of `Recall` must go into `saved.py` too, with a default for older files. A new table of answers must go into `Memory.forget_all`, or a clear leaves it behind.
- `restock.item_key` changes when the item tree grows: make it when reading, never store it.
- Buttons carry the line's text or a key, never only a position: pages go stale.
- Pages are server-rendered strings. Escape every value with `html.escape`; quote class attributes that hold more than one class.
- Check pages at 390 px and 1200 px, light and dark: no sideways scroll. Change a colour in `theme.py` only; `tests/test_design.py` checks contrast.
- The yellow price label is for the price that won, and nothing else.
- shopper must not start with Windows unless the owner turns it on in Settings (pref `autostart`).

## Writing

Simplified technical English: short sentences, no emojis. Update `README.md` with any change in behaviour.
