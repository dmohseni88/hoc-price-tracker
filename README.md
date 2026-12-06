# Magic Gate

My one-stop Magic: The Gathering price site, live at
<https://dmohseni88.github.io/hoc-price-tracker/>. It has three parts:

- **Overview** — every active tracker, each with its most valuable item
  featured, plus a quick-add form for new trackers.
- **Trackers** — labeled groups of cards or sealed products, priced every day.
- **Buy List** — paste any cards and compare TCGplayer, Manapool and Card Kingdom.

## Trackers

A tracker is a named group of things of one **type**:

- **Cards** — single cards, each an exact printing and finish. Scryfall
  supplies the TCGplayer market price; TCGTracking supplies the TCGplayer low
  and the Manapool price and stock.
- **Sealed** — booster boxes, bundles and other sealed products. TCGTracking
  supplies TCGplayer low + market, Manapool's public API supplies its low,
  market and stock, and Card Kingdom's sealed pricelist supplies its price.

### Adding from the site

1. **Create the tracker**: on Overview or Trackers, type a name, pick Cards or
   Sealed, and press **Create tracker**.
2. **Add things to it**: open the tracker and press **+ Add cards** / **+ Add products**.
   - Cards: paste a list (one per line, same formats as the Buy List). Each
     line shows a dropdown of printings, cheapest first; pick the one to track.
     Add `*F*` to a line, or tick **Track the foil versions**, for foils.
   - Sealed: search for the set, pick it, then press **Add** on any of its
     sealed products. The Card Kingdom listing is preselected when the names
     match exactly; otherwise choose it from the dropdown.
3. New items show **New** until they have prices. They're priced on the next
   daily run, or right away with **Fetch prices now**.

**Manage** on a tracker shows a **Remove** button on each item and
**Delete this tracker**.

### How saving works

The site is a static page, so it can't write to this repo by itself.

- **No setup (default).** When you add or remove something, the site opens a
  pre-filled GitHub issue titled `[magic-gate] ...` in a new tab. Press
  **Submit new issue** (you must be signed in to GitHub as the repo owner).
  The **Tracker Request** workflow applies the change to `trackers.json`,
  prices anything new, comments with what it did, and closes the issue,
  usually within a minute. Meanwhile the site already shows the change, with a
  "Waiting for GitHub" bar until the repo catches up. Issues opened by anyone
  else are ignored. A request too long for a link (roughly 35+ cards at once)
  is copied to your clipboard to paste into the issue instead.
- **Optional: instant saves.** Open **settings** (link in the footer) and paste
  a fine-grained token limited to this repo with **Contents: Read and write**
  (add **Actions: Read and write** for "Fetch prices now"). Changes are then
  committed straight through the GitHub API. The token is kept in that
  browser's local storage and is only ever sent to GitHub.

### How it's stored

- `trackers.json` — every tracker and its items:
  `{key, type, label, subtitle, items: [...]}`. A card item is
  `{id, name, set, cn, finish, tcgplayer_id, tcg_set_id}`; a sealed item is
  `{id, name, set_code, set_name, tcg_set_id, tcgplayer_product_id,
  tcgplayer_url, manapool_url, cardkingdom_url, image_url}`.
- `history/<tracker key>.csv` — one row per item per day.
  Cards: `date,item,name,scry,eur,tcg_low,tcg_market,manapool,manapool_qty`.
  Sealed: `date,item,name,tcg_low,tcg_market,manapool_low,manapool_market,manapool_qty,cardkingdom`.

You can also edit `trackers.json` by hand; the site and the daily job both
just read it.

## Setup

1. Repo Settings → Actions → General → Workflow permissions → set to
   **Read and write permissions** (needed so the workflow can commit the
   price-history CSVs back).
2. Repo **Settings → Pages → Source** → **Deploy from a branch**, branch
   **main**, folder **/docs**.
3. That's it — the workflow runs daily at 13:00 UTC and on-demand via the
   **Run workflow** button on the Actions tab.

## Files

- `trackers.json` — the trackers and their items (see above).
- `history/` — one price-history CSV per tracker.
- `track.py` — the daily job: prices every item in every tracker and appends
  to its history file. `python track.py <key>` runs just one tracker.
- `apply_request.py` — applies a change requested from the site (run by the
  Tracker Request workflow on the issue the site opens).
- `history.py` — appends rows to a history CSV, skipping any item already
  logged that day (see Notes).
- `trend.py` — prints latest price + 7d/30d % change + min/max per card for
  one cards tracker: `python trend.py [tracker key]` (default `hoc-foils`).
- `build_ck_index.py` — downloads Card Kingdom's full pricelist (~70 MB) and
  trims it to `ck_prices.json` (~10 MB, one entry per printing) for the Buy List.
- `docs/index.html` — the whole site, a single page.
- `.github/workflows/track-prices.yml` — the daily cron: runs `track.py` and
  rebuilds the Card Kingdom index.

To preview locally, serve the repo root (`python -m http.server`) and open
`/docs/index.html`; on localhost the page reads the files beside it instead
of GitHub.

## Buy List

The **Buy List** tab (`#/buy`) prices any cards you paste in, not just HOC.
Paste a list in the usual formats (`4 Lightning Bolt`, `4x Lightning Bolt`,
`1 Sol Ring (CMM) 400 *F*`, or just a name) and hit **Price it**
(Ctrl+Enter works too). Per card it shows:

- **TCGplayer** market price (cheapest listing underneath) and **Manapool**
  near-mint, via TCGTracking — checked on the two cheapest printings.
- **Card Kingdom** cheapest in-stock printing, plus what CK would pay you
  (buylist) for that printing.
- **Cardmarket** € from Scryfall, for reference (not in the USD totals).

Then totals for buying everything from each site, and the **cheapest mix**
(each card from whichever site is lowest). **Copy results** puts a text
summary on your clipboard. Your last pasted list is remembered in the browser.

Click **N printings ▾** under a card to open a dropdown of every printing
with its TCGplayer / Manapool / Card Kingdom / buylist / Cardmarket prices
(cheapest in each column in gold). **Use** prices that line with that
printing; **Use cheapest printing** goes back.

A set code + collector number pins that exact printing; without one (or with
"Ignore set codes" ticked) it hunts for the cheapest printing. Typos are
usually fine — Scryfall's fuzzy match fills in the card.

Card Kingdom data comes from `ck_prices.json` on the **`ck-data` branch**.
The workflow rebuilds it daily and force-pushes that branch as a single
commit, so the 10 MB file doesn't pile up in `main`'s history. Until the
workflow has run once, the Card Kingdom columns show "—".

## Notes

- Scryfall and TCGTracking prices both update roughly once a day, so running
  this more than once a day won't get you fresher data.
- Running the workflow twice in one day is safe. Each tracker skips items
  already logged for today, so nothing is written twice, and a second run
  fills in any card whose lookup failed the first time.
- `trend.py` needs a few days of history before the 7d/30d columns fill in —
  it'll show `n/a` until then. Same for the dashboard chart — it fills in
  day by day.
- No buy/sell logic baked in on purpose — it just surfaces the trend, you
  call the timing.
