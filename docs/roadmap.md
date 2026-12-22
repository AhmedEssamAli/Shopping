# QA review and roadmap (2026-12-22)

What was checked: all code in `src/`, the test suite, the pages at phone size with 19 test shops and 6 items, and restart, crash and Chrome-restart behaviour. Not checked: the real shops, the real Telegram bot and the home PC.

## Fixed in this review

| Area | Problem found | Now |
|---|---|---|
| Saving | A restart closed every open comparison: Done ticks, filters, choices and Buy again stopped working | Kept for 7 days; Buy again works for good |
| Saving | After a restart in the middle of a cart push, nothing recorded that the push had begun | The push is recorded before the shop is touched and is never repeated |
| Saving | Clear, "Make it my list" and "Save as my list" destroyed the list at once | "Bring back the previous list", on the page and in Telegram |
| Saving | A crash while the list was being replaced could lose it | One transaction: the old list or the new one |
| Saving | No backup of the database | One a day, 14 kept; `shopper backup`, `shopper restore` |
| Saving | A half-typed list was lost when the phone dropped the page | Kept on the phone until it is compared or saved |
| Saving | Price watches did not add to the price history | They do |
| Carts | "Add the plan to my carts", then a new quantity, then "Add to cart": the full amount went in again (5 milks became 7) | Only the difference is added, from either button |
| Carts | After one shop failed, the whole-plan button said "already added" | A second try adds only the shop that failed |
| Reliability | Restarting Shopping Chrome broke noon, Amazon and Instashop until `shopper serve` restarted | shopper attaches again by itself |
| Reliability | One failed Telegram alert lost the alerts after it | Each is sent on its own |
| Speed | 100 shops: planning three orders took 4.1 s with the whole app frozen | 0.13 s. In 25 random baskets of 40 shops the plan was the same as trying every set |
| Pages | The result page was 21,500 px on a phone (25 screens) for 6 items | 10,700 px: four shops per item, the rest fold |
| Pages | A double tap on Compare searched twice; nothing said it was working | One search; the button says "Searching the shops…" |
| Accuracy | Unknown fees counted as 0, said only in the folded notes | Said on the plan, by shop |
| Accuracy | "Better-value packs" suggested the same pack at another shop | Only another size |
| Accuracy | "feta cheese" was read as item feta, type cheese | Item: feta cheese |

## Open problems

1. **Fees decide the plan, and most are unknown.** Only noon Minutes, Amazon Now and the talabat shops have real fees. Gourmet, Seoudi, Spinneys, Metro, noon, Amazon.eg, Instashop, Breadfast and Rabbit count as 0, so the plan favours them. The largest accuracy problem.
2. **A comparison is one long web request.** With many Instashop shops it can take minutes (estimate, not measured). If the phone locks, the result arrives but the page does not show it; it is under Recent comparisons.
3. **The repository is public.** It holds no address, token or cookie (searched), but it does show the delivery district.
4. **No automatic tests on GitHub.** They run only when someone runs them.
5. **White text on the green buttons has a contrast of 3.3 to 1.** The accessibility minimum for this text size is 4.5. `#15803D`, the current hover green, gives 5.0.
6. **Price history grows without limit**, by up to about 2,000 rows a comparison (estimate). `shopper health` shows the size.

## Roadmap

Ordered by value to one household. Effort: S, M or L.

### Now: trust the number, stop waiting

| # | Idea | Why | Effort |
|---|---|---|---|
| 1 | **Fees on the home page.** One row per shop: delivery, service, minimum, free above. Or send a checkout screenshot and shopper fills the row | Open problem 1 | S |
| 2 | **Search in the background with live progress.** "14 of 19 shops answered", prices as they arrive, a Telegram message when done | Open problem 2 | M |
| 3 | **What I really paid.** Done asks for the real total. shopper then shows plan against real, corrects the fees, and adds up savings per month | Proves whether the tool saves money. Nothing measures that today | S |

### Next: make a weekly shop take one minute

| # | Idea | Why | Effort |
|---|---|---|---|
| 4 | **A new home page.** One box that takes any line, over picture tiles of what you usually buy: tap to add, tap again for two. The six fields open only when needed | Today 2 empty items fill more than a phone screen. Baymard's grocery tests found that returning shoppers rely on past purchases, and advise putting them first on the home page | M |
| 5 | **Is this a good price?** "Usual 58, lowest 49 in 90 days" beside each price, and "stock up" when it is near the low | The prices are already stored and never shown | S |
| 6 | **Smart restock.** shopper learns how often you buy each item, and once a week sends a ready list in Telegram: "Milk, eggs and rice are due. Compare?" | Removes the typing. Needs orders marked Done | M |
| 7 | **Rules for replacements.** Per item: this brand only, any brand, any size, or skip. No question at every comparison | In Baymard's tests 76% of users had some difficulty with substitutions | S |
| 8 | **Share a list from WhatsApp to shopper** (Android share menu; an iPhone Shortcut) | Lists often arrive as messages. Assumption: yours do too | S |

### Later: keep it healthy

| # | Idea | Why | Effort |
|---|---|---|---|
| 9 | **Search Instashop shops only where they can win:** the items other shops lack or price high | Keeps all shops without the long wait | M |
| 10 | **Which shops ever win?** Share of plans each shop was part of, with a hint to switch off the ones that never win | More shops cost time on every search. Measure before adding more | S |
| 11 | **Shop health on the home page**, and a Telegram message when a shop fails three times or Chrome is closed | Today a broken shop is a folded note | S |
| 12 | **Tests on every push** (GitHub Actions) and the darker green | Open problems 4 and 5 | S |
| 13 | **Cart push for noon Minutes and Amazon Now** | Both are fast shops with known fees. Needs captures from the PC | M |

### Not recommended

- **An app-store app.** The installed web page already does this. An app adds review, signing and two code bases for one household.
- **Moving to a cloud server.** The shops block it, and your signed-in prices exist only at home.
- **Automatic checkout and payment.** One wrong match becomes a wrong order.
- **More shops now.** Fees and speed limit the result, not coverage.

## Measures

| Measure | Now | Target |
|---|---|---|
| Shops in the plan with known fees | not measured | 100% |
| Real total against plan | not measured | within 2% |
| Time from opening the app to a compared weekly list | not measured | under 1 minute |
| Saving per month, after fees | not measured | known by the end of the first month |

Sources: [Baymard, grocery UX and past purchases](https://baymard.com/blog/grocery-site-ux-launch), [Baymard, substitutions](https://baymard.com/blog/grocery-substitutions). Read as search summaries; the full guidelines are paid.
