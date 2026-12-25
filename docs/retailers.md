# Shops: what is covered, what is missing, how to add it

Surveyed on 2026-10-20 for New Cairo / 5th Settlement. Probes ran from a cloud server, at most three requests per site. A block from the cloud does not prove that the site blocks your home PC. "Unknown" means not verified.

## Covered now

| Shop | How shopper reads it | Status |
|---|---|---|
| Gourmet Egypt, Seoudi Market, Spinneys Egypt | Public Magento catalogue | Live |
| **Metro Markets (own site)** | Its search page (`/search?key=`) | **New, live.** Its Store Locator lists Fifth Settlement. Your delivery address and fee are not verified |
| **Oscar Grand Stores (own site)** | The site's search box (`POST /search`), checked 2026-12-25 | **New, live.** Its certificate works again. No login. New Cairo is a delivery region; fee and minimum order not verified. Not in talabat's list for this area |
| **HyperOne** | Public Magento catalogue (`mcprod.hyperone.com.eg/graphql`) | **New, off by default.** No New Cairo branch found. Check the app, then set `enabled = true` in `config/platforms.toml` |
| talabat Mart, Carrefour (talabat) | Their talabat pages in Shopping Chrome, one aisle at a time | Built 2026-12-25; not yet tested on the home PC |
| Other talabat shops: Spinneys, Metro, Lulu, Zaher Dairy, The Grove, Zidan | talabat's data routes, catalogue saved daily | No prices since talabat shows a bot check (2026-12-25) |
| Amazon.eg | Shopping Chrome on the home PC | Live, with cart push |
| noon | Shopping Chrome | Live search; cart push presses the product page button |
| Instashop: Mahmoud ElFar (Mivida) | Shopping Chrome, results popup | Live search |
| Mahmoud ElFar, other sources (2026-12-25) | talabat lists the Mivida branch 773426 for this area: fee 0, minimum EGP 200 | Not added: talabat shows a bot check. The home PC gets the check too (2026-12-25). Add it, with `in_chrome = true`, when talabat Mart works in Shopping Chrome. Its own site (mahmoudelfar.com) tells AI crawlers to stay out, so it is not used |
| **noon Minutes** (minutes.noon.com) | Shopping Chrome; search URL, then the page's search box | Live search, tested on the home PC 2026-10-20. Fees from a real checkout |
| **Amazon Now** (amazon.eg tez browse, `qcbrand=sAuWWBROaG`) | Shopping Chrome; its search page | Live search, tested on the home PC 2026-10-20. Fees from a real checkout |

## Missing, and the next step for each

| Shop | What is known | Route | Next step | Owner |
|---|---|---|---|---|
| Carrefour Egypt (own site) | Sends an empty page to scripts (bot protection) | Shopping Chrome, like noon | Low priority: Carrefour already comes through talabat. Add only if its own prices differ | Claude, on request |
| Kheir Zaman, Zahran | On talabat in some branches | talabat, already built | Run `shopper talabat-shops` on the home PC. If any of them deliver to you, paste its line into `shops = [...]` | You |
| More Instashop shops | Instashop lists many local supermarkets | Instashop, already built | Run `shopper instashop-shops --save` on the home PC with your address set; every shop it finds is then searched | You |
| Breadfast, Rabbit | Websites are marketing only; Breadfast's shop API returned 404 | **Added as app shops**: you type the app's price (`/price`, or the home page); used for 30 days | Automatic reading would need an Android emulator on the PC driving the app, which is heavy and against the apps' terms; not planned | You |
| Lulu (own site) | Cloudflare block from the cloud | Shopping Chrome | Low priority: Lulu already comes through talabat | — |
| Jumia, 2B, B.TECH (non-grocery) | Jumia and 2B show a Cloudflare challenge; B.TECH pages carry product data | Shopping Chrome (Jumia, 2B); page data (B.TECH) | Add if you want electronics compared. B.TECH is the quickest | Claude, on request |
| myLAHLOOB | Rehab only | App only | — | — |
| BIM, Fathalla, El Mahallawy, Ragab Sons | No online delivery found | None | — | — |
| Yaoota (price comparison site) | Its site fails at the connection stage | None | Possibly closed; not confirmed | — |
| Keeta, GoodsMart | Keeta is not in Egypt; GoodsMart has no news since 2021 | None | — | — |

Sources and full probe results: [retailers-research-2026-10-20.md](retailers-research-2026-10-20.md).
