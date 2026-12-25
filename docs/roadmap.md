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

## Built after the review (2026-12-23)

| Idea | What you get |
|---|---|
| One icon on the PC, hidden server, restart after a crash, update button | No terminal, no black window, no `git pull` |
| Shopping Chrome opens by itself | One window less to remember |
| Phone page with a QR code | No typing of addresses or keys |
| Tabs, usual items as one-tap buttons | A repeat basket in a few taps |
| Background search with live progress | Lock the phone; the result waits for you |
| Notifications and watches in the app | Telegram is optional |
| Fees typed in the app or on the result | The cheapest plan is really the cheapest |
| Real totals and monthly savings | Shows whether shopper saves you money |
| "Lowest in 90 days", "Usually X" | You see when to stock up |
| A shop that fails three times is reported | No silent gaps in the plan |
| Share menu on Android | A WhatsApp list becomes a basket |
| Replacement rules per item, and one for every item | Fewer questions at each comparison |
| New look: icons, light and dark colours, one yellow label for the winning price | The answer is the first thing you see |
| No start with Windows; a switch in Settings | The PC starts clean |
| Item tree from 59,221 real listings; one line or separate boxes, with a switch | Choices that exist; `30 eggs` is enough |
| "What shopper remembers": forget one answer or all of them, with a copy first and an undo | You can start again without losing prices, orders or lists |
| Narrowing buttons, group answers, second choice, old choices checked | In a simulation on 40 typical lines, 7 questions instead of 11 |
| Full cream counts as the ordinary milk | "milk 1L" no longer buys skimmed |
| Instashop shops searched only while they can still win | About half the waiting time with 10 shops, in a simulation; the page names the shops left out |
| talabat Mart and Carrefour, read aisle by aisle in Shopping Chrome | Two big shops back, if talabat keeps opening normally there |
| Oscar, from its own site | One more large supermarket in New Cairo |
| Old talabat prices keep their real date, and the plan says so | No price that looks newer than it is |
| Restock list: learned from orders marked Done, sent once a week | You stop writing lists. Two purchases per item teach it, or type how long one lasts |
| Tests on Linux and Windows at every push, darker green | Updates break less; text is easier to read |

## Open problems

1. **Most fees are still unknown** until you type them. The plan favours those shops.
2. **The repository is public.** It holds no address, token or cookie (searched), but it does show the delivery district.
3. **The phone needs the PC awake, with shopper open.** After a restart of the PC, open shopper once, or turn on Settings > Start with Windows.
4. **Price history grows without limit.** `shopper health` shows the size.
5. **talabat blocks shopper's own item requests**, from the cloud and at home (2026-12-25). talabat Mart and Carrefour are now read in Shopping Chrome; not yet tested on the PC. When that works, set `in_chrome = true` for more shops. When it shows a check there too, leave talabat out.

## Next, in order of value

| # | Idea | Your benefit | Effort |
|---|---|---|---|
| 1 | **Read fees and the paid total from a checkout screenshot** | No typing; right fees for every shop | S |
| 2 | **Which shops ever win?** A hint to switch off the ones that never do | Shorter searches | S |
| 3 | **Cart push for noon Minutes and Amazon Now** | Fewer taps at the two fastest shops. Needs captures from the PC | M |
| 4 | **Arabic interface** | Easier for the family. Assumption: someone wants it | M |

### Not recommended

- **An app-store app.** The installed app already opens from an icon, full screen, with notifications. A store app adds review, signing and two code bases for one household.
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
