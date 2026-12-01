# Base Set PSA / CGC population

Static JSON for the 英文 Base **人口** view (`market-vintage.html#pop`). `market-base-psa-pop.html` only redirects there and keeps the query string. Compares English **1st Edition**, **Shadowless**, **Unlimited**, and **Base Set 2** populations for Base Set **#1–102**. Display FX is USD × 7.80. The page defaults to **PSA＋CGC combined** per grade and can split the two companies. Beckett/BGS is not collected. Half grades are always bucketed into the lower whole grade (no toggle).

| File | Role |
| --- | --- |
| `catalog.json` | Card identity + PriceCharting `pop/item` slugs. A slug is not the census when it points at a 1999-2000, variant, or empty page. |
| `overrides.json` | Locked census corrections. Re-applied after every PriceCharting scrape and after `--prices-only`. |
| `latest.json` / `latest.js` | Weekly snapshot the page reads (`window.BASE_PSA_POP` fallback), after overrides |
| `thumbs.json` | URL pointers only (pokemontcg.io `base1/{n}.png`, HTTP 200). The page fetches this file and one image after the user picks a card. |

## Refresh

Public PriceCharting POP HTML only (view-only, no login, no API key):

```
GET https://www.pricecharting.com/pop/item/{slug}
```

```bash
python3 tools/build_base_psa_pop_catalog.py --self-test
python3 tools/refresh_base_psa_pop.py --self-test
python3 tools/refresh_base_psa_pop.py --root .
python3 tools/refresh_base_psa_pop.py --root . --prints shadowless   # merge one printing into latest.json
python3 tools/refresh_base_psa_pop.py --root . --prices-only   # game-page indicative prices only
```

Parse errors **exit non-zero and do not write**. On a PriceCharting page, totals must equal the sum of grade rows. Only PSA and CGC columns are stored; Beckett columns are ignored. The page adds PSA+CGC per grade only where both companies itemize that grade. Missing or withheld CGC is omitted, not invented as zero.

## Census overrides

`overrides.json` is the durable fix for PriceCharting joins that are not the main print. The weekly job still scrapes the catalog slug, then `refresh_base_psa_pop.py` applies every entry again. `--prices-only` does the same, so a game-page fetch cannot put a variant price back on a rejected slug.

Locked entry fields:

- `psa.action = replace` — whole grades from the TCGBerg pop report dated **2026-11-29**, half grades already bucketed into the lower whole grade (8.5→8, 7.5→7, 6.5→6). This is not an official PSA pop report. One public cert (52727849) confirms Venusaur Unlimited PSA 9 = 5,793 and PSA 10 = 583; TCGBerg has PSA 9 = 5,794 and PSA 10 = 583.
- `cgc.action = replace` — official CGC for Venusaur Unlimited only (**2026-12-01**, 1999 Holo #15/102, total 8,738; grades below 6 are not itemized). Other cards use RareAlert **2026-11-27** only when that card page’s PSA 10 matches the TCGBerg PSA 10 for the same print (Squirtle Unlimited is the plain “Unlimited” row, PSA 10 off by one, and the PSA grades stay on TCGBerg). Pristine 10 is included in grade 10. CGC 0 and Perfect/Black Label are not assigned to a grade. A small unexplained gap between RareAlert’s reported total and the grade rows is left out rather than spread across grades.
- `cgc.action = withhold` — the cell stays blank. Pikachu Unlimited is the case: RareAlert’s “Unlimited” row is PSA 10 = 8, not the main census (PSA 10 = 3,106), and the PriceCharting CGC of 5,526 belonged to the variant page.
- `prices.action = omit` — no USD/HKD from that slug. HKD display is still USD × 7.80 when a correct price exists.
- `note_only` — Pikachu 1st, Pikachu Shadowless, and Professor Oak Shadowless. Numbers stay on the 2026-12-01 PriceCharting scrape. The column is tagged 需核對.

Do not delete a locked entry because a scrape returned numbers. Remove it only after the catalog slug is a verified main-print page and that page’s PSA matches an independent census. Do not point the census at a stub slug when PriceCharting has no usable main page (Venusaur #15).

Rebuild the file only with `tools/build_base_psa_pop_overrides.py` and a dated TCGBerg parse. That script is not part of the weekly workflow. A live TCGBerg fetch that disagrees with the 2026-11-29 parse must be written up; do not silently replace the saved figures.

Columns that were already the right PriceCharting product on the 2026-12-01 08:17 Asia/Shanghai scrape are not in `overrides.json` and are left as scraped. Expected-empty prints (Machamp Unlimited and Base Set 2, and the Base Set 2 cards with no catalog row) stay omitted.

Indicative prices come from the matching PriceCharting **game** page (`/game/{slug}`), not the POP table. Column IDs: `used`＝raw, `complete`＝Grade 7, `new`＝Grade 8, `graded`＝Grade 9, `manual_only`＝PSA 10. Missing cells are omitted (never invented). A failed price fetch keeps the previous `pc_prices` or leaves the print without prices. The page shows HKD at USD × 7.80.

PriceCharting currently publishes **PSA + CGC**. Half grades are already bucketed into the lower whole grade on those pages (8.5→8). The page always displays whole grades (8.5→8).

Rebuild the slug catalog from PriceCharting console listings (does not invent URIs):

```bash
python3 tools/build_base_psa_pop_catalog.py
```

GitHub Action **Update Base PSA pop** (`.github/workflows/update-base-psa-pop.yml`): weekly + manual. PR CI only runs `--self-test`.
