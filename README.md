# shopper — best basket price across Egyptian shopping platforms

Type one item or a whole list. shopper searches each platform that delivers to New Cairo, matches the exact product and size, and then proposes the cheapest plan: one platform, or a split across platforms, after fees. You get product links, cart links where the platform supports them, and a full comparison table.

It runs on your home PC as an app. You open it from its icon, on the PC or on your phone. Telegram is optional. You sign in to each platform **once**, in one browser profile that stays signed in.

## Start here (Windows)

1. Double-click **Install shopper** in this folder, once. It puts shopper on your Desktop and in the Start menu. It needs Python 3.11 or newer and Google Chrome.
2. Open **shopper** from its icon. No black window: the server runs hidden, and starts again after a crash. It does not start with Windows unless you turn that on (see below).
3. **Settings > Shopping Chrome > Open to sign in**: sign in to noon and Amazon once. Later, shopper opens this window minimised when a search needs it.
4. **Settings > Use shopper on your phone**: four steps on one page, then scan the code with the phone.
5. **Settings > Notifications on this device > Turn on**, on each phone or laptop that should get them.

Closing the window does not stop shopper, because the phone still needs it. **Settings** also has **Update shopper**, **Restart** and **Stop shopper**. Double-click **Install shopper** again at any time: it keeps your lists, settings and sign-ins. `python -m shopper.desktop uninstall` removes the icons and keeps your data.

| Tab | What it does |
|---|---|
| Shop | What you usually buy as one-tap buttons, item rows, paste a list, compare |
| Lists | The household list and saved lists |
| Orders | What you save each month, really paid against the plan, recent comparisons, Buy again |
| Prices | Watch a price; what shopper told you |
| Settings | Phone, notifications, the PC, shops and fees, delivery area, prices from the apps |

**A search runs in the background.** The page shows how many shops have answered. You can close it or lock the phone; the result is under Orders, and a notification tells you when it is ready.

## What works today

| Platform | Status | How |
|---|---|---|
| Gourmet Egypt, Seoudi Market, Spinneys Egypt | **live**, tested 2026-10-18 | public Magento GraphQL catalogue, no login |
| **Metro Markets** (own site) | **live**, tested 2026-10-20 | its public search page; delivery to your address not verified |
| **Oscar** (own site) | **live**, tested 2026-12-25 from the cloud | its own search box, no login; 1 to 10 seconds a search. It lists New Cairo as a delivery region and says "Delivery within 2 Days". Delivery fee, minimum order, and whether prices differ by branch: not verified |
| HyperOne | built, **off by default** | public Magento catalogue; no New Cairo branch found, so check the app before you enable it |
| **talabat Mart, Carrefour** (talabat) | **built 2026-12-25, not yet tested on the home PC** | Shopping Chrome: shopper opens the aisle of the item and reads the products in the page. See "talabat shops" below |
| Other talabat shops: Spinneys, Metro, Lulu, Zaher Dairy, The Grove, Zidan (79 shops deliver to Tagammoa 5) | **no prices**: a bot check from the cloud and on the home PC, 2026-12-25 | talabat's own data routes, no login. They worked on 2026-10-18. shopper tries again every 6 hours; delivery fee and minimum order still come live from talabat |
| noon | **search live on the home PC**, tested 2026-10-19; cart push rebuilt, not yet verified live | Shopping Chrome. Cart push presses Add to Cart on the product page; noon refused shopper's direct cart call (HTTP 403). On a failed search, shopper saves the page to `~/.shopper/captures/noon/failed-search-*`; send that folder |
| Amazon.eg | **search and cart push live on the home PC**, tested 2026-10-19 | Shopping Chrome. Cart push opens each product and presses Add to Cart. Amazon's cart-link form did not add items on .eg, so shopper no longer shows it |
| Instashop shops (Mahmoud ElFar by default) | **search live on the home PC**, tested 2026-10-19 | reads the shop page in Shopping Chrome. shopper types the query, presses Enter and reads the results popup (verified from your dump). The popup has no product links, so offers link to the shop page. The product tiles are verified from your capture. Instashop encrypts its API and requires reCAPTCHA, and shopper does not bypass either |
| **noon Minutes**, **Amazon Now** | **search live on the home PC**, tested 2026-10-20; fees from real checkouts | Shopping Chrome, from the links you gave; a failed search saves the page to `~/.shopper/captures/<shop>/failed-search-*` |
| Carrefour direct site | not needed | Carrefour comes through talabat |
| Breadfast, Rabbit | **app shops**, from 2026-10-20 | their websites have no catalogue (checked again 2026-10-20). Send a screenshot of the app's search results to the bot (caption `breadfast` or `rabbit`) or upload it on the home page; Claude reads each product and price. Typing `item = price` lines still works. Comparisons use each price for 30 days and say how old it is |

Every other shop that was checked is in [docs/retailers.md](docs/retailers.md), with the next step for each.

## Why it runs at home, not in the cloud

- From a cloud server, Amazon.eg returned a bot check, and talabat, noon, Carrefour and Instashop refused or dropped the connection.
- Your prices depend on your delivery address and branch. Only your own signed-in session sees your real New Cairo price.
- Your sessions stay on your machine. The tool never stores a password.

## Setup by hand (macOS, or without the installer)

1. Install Python 3.11+ and Google Chrome. Without Chrome, run `playwright install chromium` after step 2.
2. Install the project:
   ```
   git clone https://github.com/AhmedEssamAli/Shopping.git && cd Shopping
   py -m venv .venv                # Windows (py launcher); macOS: python3 -m venv .venv
   .venv\Scripts\activate          # PowerShell: .venv\Scripts\Activate.ps1; macOS: source .venv/bin/activate
   python -m pip install -e .      # inside the venv, `python` works on Windows too
   ```
3. Copy `.env.example` to `.env`.
4. Check that it works with the live platforms. No login is needed:
   ```
   shopper search "Juhayna skimmed milk 1L" --platforms gourmet,seoudi,spinneys
   ```
5. Open **Shopping Chrome** and sign in once. Only noon and Amazon need it; talabat and the grocers need no login.
   - Run `scripts\windows\start-shopping-chrome.cmd`. A normal Chrome window opens with its own profile, `%LOCALAPPDATA%\shopper-chrome`.
   - In that window, sign in to noon and Amazon.eg (OTP) and set your New Cairo address. Browse there as usual.
   - Keep it open; minimised is fine. shopper attaches to it (`BROWSER_CDP_URL` in `.env`) and only opens and closes background tabs.
   - Why a separate profile: Chrome 136 and later block this kind of attach on your default profile. This window behaves like everyday Chrome, without the "automated software" mode that triggers bot checks.
   - Check it with `shopper browser-check`. It reports the Chrome version, the tab count and the attach time.
   - To have shopper launch its own browser instead, empty `BROWSER_CDP_URL` and use `shopper login noon`.
6. Enter real fees in the app: **Settings > Shops and fees**, or **Enter these fees now** on a result. Copy the delivery fee, free-delivery limit, service fee and minimum order from one checkout per shop; type 0 when delivery is free. They are saved in the database and beat `config/platforms.toml`. Until you do, fees count as 0 and the plan says so.
7. Set up the phone link:
   - **Bot.** In Telegram, open @BotFather, send `/newbot`, and pick a name and a username that ends in `bot`. Put the token it returns in `TELEGRAM_BOT_TOKEN`.
   - **Your chat ID.** Run `shopper serve` and send `/start` to your bot. It replies with your chat ID. Stop the server with Ctrl+C and put the ID in `TELEGRAM_ALLOWED_CHAT_IDS`. Add family members with commas.
   - **Web token.** Set `WEB_TOKEN` to the output of `python -c "import secrets;print(secrets.token_urlsafe(16))"`.
   - **Tailscale** (for the phone; the app's phone page does these steps with you). Install it on the PC and on the phone, signed in with the same account. On the PC, run `tailscale serve --bg 8765`, then set `WEB_BASE_URL` to the `https://<pc>.<tailnet>.ts.net` address it prints. Keep `WEB_HOST=127.0.0.1`: Tailscale forwards to it, so nothing is exposed to the internet.
   - Start `shopper serve` again. Keep the PC awake while you shop.

## How to write an item

There are two ways, with a switch above the rows. shopper remembers your choice.

- **One line** (the usual way). Type it the way you say it: `30 eggs`, `2 Juhayna skimmed milk 1L`, `لبن جهينة 1 لتر`. shopper shows how it reads the line ("milk, Juhayna, skimmed, 1L") and, below it, the brands, types, sizes and packs that exist for that item. Tap one to add it, tap again to remove it, or leave it all open. Enter goes to the next item. `rice 5kg, tea` or a pasted list becomes one row per item.
- **Separate boxes.** Six boxes. Each box offers the choices that exist for the item, narrowed by the other boxes. If you type more in the Item box (`60 pampers size 4`), shopper moves the rest to its own box.

**The item tree.** Both ways use one tree: item, then brand, type, size and pack. It has 232 kinds of item and about 1,280 brands, built from the public catalogues of Gourmet, Seoudi, Spinneys and HyperOne (59,221 listings, 2026-12-23). So eggs offer trays of 6 to 30 and no litres; milk offers litres; diapers offer sizes 2 to 6. At each start, shopper adds the names this PC has seen in searches and in the talabat catalogues. The tree holds no prices.

- Facts, measured on listings from the same shops: the tree finds a kind for 94% of names, and the brand the shop gives for 96% of the names that start with it. How well it reads your own typing is not measured.
- An item that is not in the tree (socks) is searched as typed, and the row says so.
- A small spelling mistake is put right (`yougurt`), and Arabic becomes the English words the shops use. The row shows the result before you compare.
- A number is a pack only if shops sell that pack: `30 eggs` is one tray, `2 eggs` is a pack of 2, `2 toilet paper` is two packs.

An item has six fields. Only the item is required. Every field you fill must match; every field you leave empty is open.

| Field | Means | Examples |
|---|---|---|
| Item | what it is | milk, rice, instant coffee |
| Brand | only this brand counts as exact; empty = any brand | Juhayna, Al Doha |
| Type | variant, flavour or grade | skimmed, full cream, basmati |
| Size of one | one piece | 1L, 200ml, 5kg |
| Pieces in pack | pieces in one pack | 6 (a 6-pack), 30 (eggs) |
| How many | packs to buy; empty = 1 | 2 |

**How a typed line is split** (also on the home page, under "How shopper reads a typed line"):

- **Exact way:** `item | brand | type | size | pieces | how many`, for example `milk | Juhayna | skimmed | 1L | 6 | 2`. Read by position; nothing is guessed; an empty field stays open.
- **Free way**, in this order: how many (a number at the start or end that is not a size: `2 milk`, `milk x2`); size (`1L`, `200 ml`, `5 kg`); pieces (`6x1L`, `pack of 6`, `30 pcs`, `30 eggs`); item (looked up in the tree); brand and type (words that are a brand or a type of that item). A word the tree does not know stays part of the item. With `ANTHROPIC_API_KEY`, Claude reads pasted lists in any mix of Arabic and English into the same fields.

Typed and pasted lines use the same order: how many, brand, type, item, pieces x size. `2 Juhayna skimmed milk 6x1L` is two six-packs of 1 L Juhayna skimmed milk. Telegram's **Add an item** asks the fields one by one, with buttons for the brands, types and sizes in the tree. Result pages, the list and the bot show how each line was read.

## The home page

Open `WEB_BASE_URL/?t=<WEB_TOKEN>`. It shows:
- A step bar: **Add items, Review, Compare, Order**.
- Item rows (see above) with − / + quantity, and a box to paste a list. Rows compare at once; a pasted list, or **Compare the list**, first opens **Check your list**: every line as editable fields, with Remove, **Compare N items** and **Save as my list**. The item field suggests lines you used before.
- **Products you chose before** as chips: tap one to put that line in the box.
- **The household list**, with − / + per line, Remove, **Compare the list**, **Clear the list**, and **Keep a copy as** a named list.
- **Saved lists** ("Weekly", "Monthly"): **Review and compare**, **Make it my list**, Delete. Recent comparisons have **Buy again**.
- **Recent comparisons**, each with its item count and best total. A comparison stays open for 7 days, also after a restart; an older page opens as history, and **Buy again** still works.
- **Your delivery area**: Seoudi's own list of districts in New Cairo, each with the branch that serves it. Choose yours once; Seoudi prices and stock then come from that branch. A district Seoudi lists without a branch (for example South El-Lotus, 2026-10-20) uses its default store, and the result page says so.
- **Prices from the apps**: typed lines or a screenshot upload for Breadfast and Rabbit.
- **Shops**, grouped by how shopper reaches them.

A list you are typing is kept on that phone or PC until you compare or save it, so a locked phone or a refresh does not lose it. After you clear or replace the household list, **Bring back the previous list** undoes it (also a button under `/list` in Telegram).

If `WEB_TOKEN` is empty, `shopper serve` creates an access key, saves it in `~/.shopper/web_token`, and prints it, so the page is never open to anyone on your network.

## The restock list

**Lists > Running out this week** shows what to buy before you notice it is finished. Compare the ticked items, or add them to the household list.

- **How it learns:** tick **Done: order placed** under each order. shopper then keeps the item, the pieces and the day. From the second purchase it knows how long one lasts. Comparing alone teaches nothing. Orders you ticked before this feature count too, when every order of that comparison was ticked.
- **How long one lasts** is the days between two purchases divided by the pieces of the first one. The middle value of the last 6 counts, so one holiday or one big offer does not move it. With two purchases the page says "A first guess".
- **What is ticked:** items that run out within 3 days. Items that may run out before the next list are shown under it, not ticked. The number is what you usually buy, or enough for a week.
- **Start today:** type an item and how many days one lasts. That beats what is learned; empty the box to learn again.
- **Change** under each item: **I bought it** (bought elsewhere, or you forgot Done), **Not this week**, **Never list it**, and how long one lasts.
- **Weekly notification:** Thursday 18:00 by default; change the day and time, or turn it off, under the list. It comes only when something is due and shopper is open at that time or within the next 36 hours.
- An item not bought for 3 times its usual gap, and at least 4 weeks, moves to "Not bought for a long time".
- The same item in another size is another item. The list is in the app only, not in Telegram.

## Real totals, savings and good prices

- After **Done: order placed**, type what you really paid. **Orders** shows the difference per shop. A steady difference means that shop's fees are wrong.
- **Saved** is the whole basket at the cheapest single shop, minus what you spent. A basket counts only when all its orders are placed and one shop had everything. A total you did not type counts as planned.
- The plan marks a price as **Lowest in 90 days**, **Good price** or **Usually X**. It needs prices from 3 different days for that product at that shop.

## Notifications

They work without Telegram: once a week with what runs out, when a search is ready, when a watched price drops or reaches your target, and when a shop fails to answer three times in a row. Each message is encrypted for your device, so the push service of the browser maker (Google, Apple, Microsoft or Mozilla) passes it on but cannot read it. On an iPhone, add shopper to the Home Screen first. Alerts for watches made in Telegram also go to Telegram.

## Install as a phone app

**Settings > Use shopper on your phone** guides you through these steps and shows the code to scan. By hand:


The web page installs as an app on your phone's home screen. It opens full screen, with its own icon. The PC still does the work, so it must be on and awake, and shopper must be open (or started with Windows, see below). **Settings > Keep the PC awake** helps; closing a laptop's lid still puts it to sleep, unless you change that in Windows. When the PC is off, the app shows "shopper is offline" instead of a browser error.

1. Finish the Tailscale step above, so the page has an `https://<pc>.<tailnet>.ts.net` address. An app installs only over https.
2. On the phone, open the "Full table" link from any bot reply, or `WEB_BASE_URL/?t=<WEB_TOKEN>`.
3. Android (Chrome): menu ⋮ → **Install app** (or **Add to Home screen**). iPhone (Safari): Share → **Add to Home Screen**.

On Android, shopper is then also in the share menu: share a list from WhatsApp or notes and it opens in **Check your list** (built from the standard, not yet tried on a real phone).

In the app you paste a list, see the comparison, and press **Add the best plan to my carts** (noon and Amazon). The other platforms keep their product links.

## The comparison page

- **1 shop / Up to 2 shops / Up to 3 shops** above the plan, each with its best total. Tap one to re-plan.
- The best plan shows one yellow price label with the total, a bar with each shop's share, and one **order card** per shop, largest first: each shop's lines, subtotal, fees and one action, **Add N items to cart** (noon, Amazon) or **Copy list and open the shop**, then **Done: order placed**. The plan shows "1 of 2 orders placed".
- **Filters** above the plan: shops (supermarkets, quick delivery, marketplaces, app shops), brands found, exact matches only. Applying re-plans without a search.
- Each line shows its fields as chips; tap them (**Adjust search**) to change item, brand, type, size or pack and **Search again for this item**: only that line is searched again. A line no shop had opens this form.
- **Which one do you mean?** shows one product per card (one brand, size, pack and variant) with the shops that sell it.
- **If you buy everything in one shop** is a table: total with fees, items found and exact, fees, difference from the plan, missing items, and **Use only this shop**. It shows four shops, like each item below it; **Show more shops** opens the rest. Notes fold into one line.
- If a shop in the plan has no known fees, the plan names it: its fees count as 0, so the real total can be higher.
- Each line has − / + and **Remove line** (with Undo). A change re-plans from the prices already fetched, in milliseconds, without searching the shops again. **Refresh prices** appears after 30 minutes.
- `shopper stats` reads the measures from your own use: time to check a list, quantity changes, split plans fully ordered.

Below the plan, each item shows one card per shop, cheapest first. The yellow price label marks the cheapest exact match. Close matches and replacements have a dashed border. A shop's round mark is its initials on a colour of its own, not its logo. The page follows your phone's dark mode.

## Use

Telegram:
- Send one line to compare that item now: `2 Juhayna full cream milk 1L`. Send several lines to compare a basket.
- After a split plan, the bot sends one message per order with **Add to cart**, **Open the shop** and **Done**. `/lists` shows saved lists; `/lists save Weekly` keeps a copy of the household list; `/list` has − / + per line.
- The keyboard under the text box has **Compare my list**, **My list**, **Add an item**, **My watches** and **How to use**. The "/" button lists every command.
- Under each result: **Add the plan to my carts** (shown once the plan is final; it works once per result), **Save as my list**, and **Open the full table** (when `WEB_BASE_URL` is your https Tailscale address).
- **The household list** is shared by everyone in `TELEGRAM_ALLOWED_CHAT_IDS` and by the web page. `/add <lines>` adds; under `/list`, **Remove**, **Compare the list** and **Clear the list** are buttons.
- `/watch Nescafe classic 200g @ 250` watches an item. The bot re-prices it every `WATCH_INTERVAL_HOURS` (default 6). With a target, it alerts you when the cheapest exact match reaches it; without one, when the price drops by more than 1%. Alerts carry **Open the product** and **Stop watching** buttons; `/watches` lists them with **Stop** buttons.
- Each comparison also lists **better-value packs**: the same product in another size that costs at least 5% less per litre, kg or piece. Example: a 6 × 1 L pack against single litres.
- `/push` adds the last best plan to your carts where the platform allows it (noon and Amazon today); other platforms get links.
- Arabic and free text work when `ANTHROPIC_API_KEY` is set. Claude turns `2 لبن جهينة كامل الدسم لتر` into `2 × Juhayna full cream milk 1L`. Without the key, a local parser reads one item per line.

CLI:
```
shopper basket -f list.txt --html table.html      # one item per line
shopper basket "milk 1L x2, rice 5kg" --exact --max-orders 1
shopper health                                     # data and backup check, live checks, browser session cookies
shopper backup                                     # copy the database now
shopper restore <file>                             # put a backup back
shopper watch-check                                # re-price all watches now
shopper basket -f list.txt --debug                 # show each platform's top candidates and why
shopper basket -f list.txt --push                  # also add the best plan to your noon and Amazon carts
shopper platforms
```

## Your data and backups

Everything shopper knows is in one file, `~/.shopper/shopper.sqlite3` (Windows: `%USERPROFILE%\.shopper\`): lists, choices, what it learned, watches, comparisons and price history. It is not in the repository.

- `shopper serve` copies the database once a day to `~/.shopper/backups` and keeps the last 14 days. `shopper backup` does it now.
- Those copies are on the same disk. To survive a disk failure, set `BACKUP_DIR` in `.env` to a folder that syncs, such as OneDrive. The copy holds your shopping history, so use a private folder.
- To go back: stop `shopper serve`, run `shopper restore <file>`, start it again. The current database is kept beside it as `before-restore-*`.
- Do not copy `shopper.sqlite3` by hand while shopper runs: the newest changes can still be in the `-wal` file next to it.
- `.env`, `config/platforms.toml` changes and the Shopping Chrome sign-ins are not in the backup.

## Start with Windows

Off by default. After a restart of the PC, open shopper from its icon once. Until then the phone cannot reach it, and price watches wait.

- Turn it on in **Settings > Start with Windows**. shopper then starts hidden, without a window.
- The first start after this update removes what older versions put in the Startup folder: the shopper shortcut, a shortcut to Shopping Chrome in shopper's folder, and the old scheduled task `shopper`. It touches nothing else there. If Windows refuses to delete the task, Settings shows the command to run as administrator.
- If Chrome windows still open at sign-in, Windows itself restores them: turn off **Settings > Accounts > Sign-in options > Automatically save my restartable apps** in Windows.

The log is `%USERPROFILE%\.shopper\serve.log`. If you close and reopen Shopping Chrome later, shopper attaches again by itself.

## Instashop shops

Instashop, like talabat, has many shops. To search all of them:

1. Open Instashop in Shopping Chrome and set your address.
2. Run `shopper instashop-shops --save`. It saves every shop Instashop shows you to `~/.shopper/cache/instashop_shops.json`.
3. Restart `shopper serve`. With `all_shops = true` under `[instashop]` in `config/platforms.toml` (the default), every saved shop is searched.

**Only where they can win.** An Instashop search takes many seconds for each line, so shopper asks an Instashop shop only while it can still change the plan:

- shopper keeps the last answer of every shop for 30 days. A known price counts 10% lower than it was, unless it was read in the last hour. An item never seen in that shop counts up to 25% cheaper than anywhere else, so new items are looked for.
- It searches the line that can decide first, looks at the plans for one, two and three orders again, and stops when the shop cannot be in a better one. A shop that stays in the running is searched to the end.
- An item that a shop did not have twice in a row is not asked there again for 30 days. Those are the longest waits.
- The result says how many shops were left out, and names them. **Search them now** searches them and plans again. When you change the comparison so that one of them could win, the page says so.
- The first comparison of an item asks nearly every shop. Watches always ask every shop.
- **Limit:** a price that fell by more than 10% since shopper last looked can be missed, until you press Search them now or the 30 days end.

In a simulation (168 weekly baskets; invented prices that move about 3% a week, with offers; 7 to 13 seconds for each search, an assumption), the plan was the same as with a full search in 166 cases, and at worst 1.8% dearer. From the third week the wait went from 1.4 to 0.9 minutes with one Instashop shop, from 3.9 to 2.2 with 10, and from 10.6 to 4.7 with 30. `shopper stats` shows your own times. `shopper basket ... --all` searches everything.

Run step 2 again when your address or Instashop's shops change. Without `--save` the command only prints the list. Each shop is searched as a page in Shopping Chrome, at most `BROWSER_TABS` (default 4) at a time, so many shops make a comparison slower; untick shops you never use in **Filters**, or set `all_shops = false` and list shops by hand. If a search fails, the error says so and saves the page.

## talabat shops

`shopper talabat-shops` lists every grocery shop talabat delivers from to your area, with its fee and minimum order, and prints a ready line for each. Paste lines into `shops = [...]` under `[talabat]` in `config/platforms.toml` to compare more shops. **talabat Mart and Carrefour are read in Shopping Chrome** (`in_chrome = true` on their line), because talabat answers shopper's own item requests with a bot check while its pages open normally in Chrome:
- shopper opens only the aisle of the item, for example `milk/fresh-milk`, and keeps it for a day. `src/shopper/data/talabat_aisles.txt` says which aisle holds what.
- It opens one talabat page at a time, with a pause. A first look at an item takes several pages of 20 products, so these two shops are searched only while they can still beat the plan, like Instashop.
- It reads at most 10 pages of an aisle (200 products). The notes of the plan say when an aisle was read only in part.
- At a bot check it stops for both shops and waits 6 hours. It does not click, answer or go around the check. Prices read in the last 7 days are used, with their date.
- To test it: `shopper search "Juhayna full cream milk 1L" --platforms talabat_793312,talabat_743103 --debug`. It saves the page to `~/.shopper/captures/talabat_<id>/`.

For the other talabat shops, each shop's catalogue (1,000 to 9,000 items) downloads in the background when `shopper serve` starts and again once a day, so searches stay instant. `shopper refresh talabat` forces it now. On a fresh install, run it once before your first search. It downloads one shop at a time, politely: about 10–15 minutes for eight shops. While a shop is still downloading, searches skip it and say so.

**When talabat shows a bot check** (seen from the cloud and on the home PC on 2026-12-25), shopper does not go around it:
- The download stops at once and is tried again after 6 hours. `shopper refresh talabat` tries at once and says how many prices it read.
- Prices that could not be read again keep the day they were read, for at most 7 days. When the best plan uses one, the plan says **Old prices**, with the shop and the date.
- A shop with no usable price is reported as a problem, not as "does not sell it".
- Before this version a failed download gave old prices a new date. Such prices are thrown away at the first new failure.

## How it decides

1. **Match.** An offer is an *exact* match when it contains every word you typed (accents and spelling slips allowed), its size agrees (`6*1l`, `Pack of 6`, `1.5 L` and `200gm` are all parsed), and it carries no variant word you did not ask for (chocolate, lactose free, skimmed, salt & vinegar, ...). Anything else that is close is labelled *close match*.
2. **Rank.** The plan with the fewest missing items wins first, then the plan with the fewest close matches, then the lowest total (items plus fees), then the plan with the fewest orders. A cheaper basket of the wrong sizes is not a saving.
3. **Split.** Every combination of up to `MAX_ORDERS` platforms (default 2) is checked against fees, minimum orders and free-delivery thresholds.

Every price carries the time it was fetched. Always check the total in the platform's app before you pay. shopper never checks out or pays.

## Choose once, shopper remembers

A short line like "Nescafe classic 200g" fits several products: a jar, a pouch and a sachet are all Nescafe Classic 200 g. shopper no longer picks one for you without saying so.

1. **Cards.** The comparison page groups what it found into one card per distinct product: size, pack type (jar, pouch, sachet, ...) and any variant word. Each card lists the platforms that sell it and the price per kg or L. When more than one card fits, the plan says **Not final** and the line says **choose your product**.
2. **This one.** Press it on the card you mean. The plan is recomputed at once, from the prices already fetched, with no new search. Next time you send the same line, in any spelling ("NESCAFÉ Classic 200 gm" counts as the same), that product wins on the platforms where you chose it. Other platforms are searched and matched with your choice added ("... 200g jar"), so a pouch no longer counts as your jar.
3. **Fewer, better questions.** shopper asks only when size, pack type or type really differs. "Egyptian" sugar, a shop that does not say "bag", 105 g against 106 g, or "fillet" against "fillets" are no reason to ask. The question says why it asks ("the pack type differs: jar or pouch") and which one it is ("question 1 of 2"). After an answer, the page goes to the next open question. The same line in other words ("rice 1kg", "1000 g rice") is not asked twice.
4. **Narrow it.** With three or more products, tap a brand, type, pack or size. Each button shows the lowest price of what is left. Then **Any Juhayna full cream is fine** settles the line for a whole group: the cheapest one wins, now and next time. "lowest per kg" (or L, or piece) marks the best value.
5. **Second choice.** Under your own product, **Add a second choice** names what to take where yours is missing. shopper looks for it too, marks it as a replacement, and never prefers it because it is cheaper.
6. **Old choices.** After 6 months, or when the price is 25% above the price you chose it at, the line asks "Is it still right?" with **Keep it** and **Choose again**. The choice stays in use until you change it.
7. **not this.** Press it under any price in the table. That listing never comes back for that line.
8. **change.** Press it next to "your product" to choose again.
9. **In Telegram.** When several products fit a line, the bot sends "Which one do you mean?" with one button per product (size, pack type, lowest price, shops). Tap one; the bot confirms, offers **Choose again**, and sends the updated plan once every line is chosen. Narrowing, second choices and the page below are in the app only.
10. **Words you avoid.** When you pass over a pack or variant word twice and never choose it (for example "sachet"), it stops counting as an exact match on every line that does not ask for it. Choosing it once undoes this.

**Full cream is the ordinary milk.** "milk 1L" takes full cream (also written "full fat") as an exact match. Skimmed, half cream, low fat and flavoured milk stay a close match until you ask for them.

### What shopper remembers, and how to clear it

**Settings > What shopper remembers** lists every answer: your line, the product, where you chose it, the price and date, your second choice, and what you turned down.

| Button | What it clears | What it costs you |
|---|---|---|
| Forget (one item) | The answers for that line | One question |
| Allow again | One product you turned down, or one avoided word | Nothing |
| Forget all choices | Every product, second choice, "not this" and "any of these" | A question for every item that fits several products |
| Forget all choices and everything learned | The same, plus avoided words and the trained model | The same, and matching starts as on the first day |

- **Bring it back** undoes the last one, then the one before, up to 20 steps. An answer you gave in the meantime wins over the old one.
- Before "Forget all", shopper saves a copy of the database in the backup folder (`before-clear-...`, the last 5 are kept). If the copy fails, nothing is cleared.
- Prices, orders, lists, the restock list and your other replacement rules stay. A comparison that is open keeps its plan; the next one asks.
- The page and `shopper stats` show the average number of questions per comparison, for the last 30 days and before.

## When your product is missing

Each item can have one replacement rule. shopper keeps it with the item and uses it in every later comparison, so it asks less.

| Rule | What shopper takes when a shop does not have your product |
|---|---|
| Ask me (the start value) | Shows the closest product as a close match, and you decide |
| My product only | Nothing. The item is left out when no shop has it |
| Same brand | Another type or pack of the same brand, in the same size. Never another flavour |
| Any brand | The cheapest one of the same type and size |
| Nearest size | The same product, from half to twice your size, the closest one |

- Set it under the item, on the result page or in the household list: **If it is missing**. **Settings > When your product is missing** sets the rule for every item without its own.
- **Any of these is fine**, above the product cards (also a button in Telegram), sets **Any brand** for that line, unless you narrowed first: the cheapest wins and shopper does not ask again.
- Your own product always wins. The plan uses a replacement only where the alternative is a missing item, and marks it: "Replacement, another brand".
- With any rule except **Ask me**, a product that does not fit the rule stays out. The page says that your rule left the item out.
- A rule change plans again at once, without a search. A new search asks a shop a second, wider question only when it has nothing that fits.

## Yes, no, and what shopper learns

**Right product? Yes / No.** Every line of a result asks it, until you choose the product or a rule settles the line, on the page and in Telegram (one message with a Yes and a No per line). Yes pins that product, like **This one**. No removes it, like **not this**, and shows the next best.

**The learner** (`learner.py`) turns every answer, pick and "not this" into a labelled example and updates a small logistic-regression model at once, from features such as word coverage, size agreement, variant words, brand and price against the cheapest. Each line shows its **match confidence** (high, medium, low), so you see where the search may have missed. After 20 answers, the learner also drops candidates it rates as probably wrong (below 25%) before the cheapest exact match is chosen. The examples are kept in the SQLite file, so the model can be retrained or checked later.

Why both memory and a small model: memory is exact for the lines you have answered; the model generalises what it learned to new lines. Big retailers train on millions of clicks; one household makes a few dozen answers a month, so the model stays small and starts from sensible default weights. shopper still uses each retailer's own search to find the listings.

The buttons work on comparisons of the last 7 days, also after a restart. Older pages say "Compare again".

## Adding a pending platform

Run this on the home PC:
```
shopper capture carrefour
```
Use any name from `shopper platforms`. A window opens. Search for one item, open a product, and add it to the cart, then press Enter. Every JSON response and the page HTML are saved to `~/.shopper/captures/<platform>/<time>/`. These show the platform's own search and cart API, and an adapter can then be written against real data, like `src/shopper/adapters/magento.py`. Captures can contain session tokens: check before you share one, and delete the cookies/authorization values first.

## Layout

```
src/shopper/
  adapters/        magento.py (Gourmet, Seoudi, Spinneys, HyperOne) · metro.py · oscar.py · talabat.py (any talabat shop) · talabat_pages.py (talabat Mart, Carrefour in Chrome)
                   noon.py · amazon_eg.py · quick.py (noon Minutes, Amazon Now) · instashop.py
                   appshop.py (Breadfast, Rabbit) · pending.py
  app.py           every open comparison and its order state, shared by the bot and the page
  restock.py       what you bought, how long it lasts, the weekly list · restockpage.py: its page
  shelf.py         the last answer of every shop, and which slow shops can still win
  memorypage.py    the page "What shopper remembers"
  panel.py         phone link, notifications, fees, watches, savings, program buttons
  desktop.py       the icon: starts, keeps and updates the hidden server; Windows shortcuts
  phone.py         Tailscale link and QR code · notify.py: encrypted notifications
  entry.py         the six fields of an item, read from a typed line
  catalog.py       the item tree: kinds, brands, types, sizes, packs; reads a line with it
  data/            the tree's files: kinds.txt and brands.txt (edit by hand), catalog.json (built)
  rowform.py       the item rows: one line or separate boxes, and their page script
  units.py         size and pack parsing
  matching.py      exact / close match rules
  rules.py         replacement rules: what may stand in for a missing product
  memory.py        your picks, rejects and avoided words
  learner.py       the small model trained by your answers
  optimizer.py     landed-cost basket split
  service.py       parallel search, match, optimise
  parsing.py       list parsing (local, or Claude for Arabic and free text)
  browser.py       persistent profile, login, capture
  report.py        Telegram text and the result page
  theme.py         colours, fonts and all styles · icons.py: Lucide icons (ISC licence), item and shop marks
  watcher.py       price watches and alerts
  bot.py · web.py · pwa.py (phone app) · cli.py · stats.py
  store.py         SQLite: lists, price history, backups
  saved.py         keeps open comparisons across restarts
tests/             320 tests, run on Linux and Windows at every push; Magento fixtures are real responses captured 2026-10-18
```

The item tree is rebuilt with `python scripts/build_catalog.py fetch <folder>` (about 15 minutes, public catalogues only) and then `build <folder>` (seconds).

Run the tests with `pip install -e ".[dev]" && pytest -n 4`. What is next, and why: [docs/roadmap.md](docs/roadmap.md). Rules for changing the code: [CLAUDE.md](CLAUDE.md).
