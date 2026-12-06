#!/usr/bin/env python3
"""
Daily price tracker for sealed MTG booster boxes.

Three sources per box, all joined by the TCGplayer product id:
  - TCGplayer   : TCGTracking API  /v1/1/sets/{set_id}/pricing  -> tcg.Normal.{low, market}
  - Manapool    : public API       /api/v1/prices/sealed        -> matched on tcgplayer_product_id
                  (Manapool returns prices in CENTS; we convert to dollars)
  - Card Kingdom: no API -> scrape the product page's
                  <meta property="product:price:amount" content="$X,XXX.XX">

Config lives in boxes.json. Appends one row per box per day to box_price_history.csv.
"""

import json
import re
import datetime
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import HTTPError, URLError

from history import append_rows

TCG_BASE = "https://openapi.tcgtracking.com/v1/1/sets"
MANAPOOL_SEALED = "https://manapool.com/api/v1/prices/sealed"
BOXES_FILE = Path(__file__).parent / "boxes.json"
HISTORY_FILE = Path(__file__).parent / "box_price_history.csv"

# A browser-like UA keeps Card Kingdom / the APIs from refusing the request.
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/125.0 Safari/537.36 HOC-Price-Tracker/1.0")

FIELDNAMES = ["date", "box_key", "name", "tcg_low", "tcg_market",
              "manapool_low", "manapool_market", "manapool_qty", "cardkingdom"]

CK_PRICE_RE = re.compile(
    r'property="product:price:amount"\s+content="\$?([\d,]+\.\d{2})"', re.I)


def fetch(url, accept="application/json", timeout=25):
    req = Request(url, headers={"User-Agent": UA, "Accept": accept})
    with urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_json(url):
    return json.loads(fetch(url))


def load_boxes():
    with open(BOXES_FILE) as f:
        return json.load(f)


def pick_normal(tcg_dict):
    """tcg_dict looks like {'Normal': {'low': .., 'market': ..}}. Pick the non-foil entry."""
    if not tcg_dict:
        return {}
    for key, val in tcg_dict.items():
        if key.lower() == "normal":
            return val or {}
    return next(iter(tcg_dict.values()), {}) or {}


def get_tcg_pricing(set_id, cache):
    """Fetch (and cache) the pricing map for a TCGTracking set id -> {product_id_str: entry}."""
    if set_id not in cache:
        try:
            data = fetch_json(f"{TCG_BASE}/{set_id}/pricing")
            cache[set_id] = data.get("prices", {})
        except (HTTPError, URLError, ValueError) as e:
            print(f"  ! TCGTracking pricing failed for set {set_id}: {e}")
            cache[set_id] = {}
    return cache[set_id]


def get_manapool_index():
    """Return {tcgplayer_product_id(int): sealed_price_row} from Manapool's public API."""
    try:
        data = fetch_json(MANAPOOL_SEALED)
    except (HTTPError, URLError, ValueError) as e:
        print(f"  ! Manapool sealed fetch failed: {e}")
        return {}
    idx = {}
    for row in data.get("data", []):
        pid = row.get("tcgplayer_product_id")
        if pid is not None:
            idx[int(pid)] = row
    return idx


def scrape_cardkingdom(url):
    """Return the Card Kingdom list price as a string of dollars, or '' if unavailable."""
    if not url:
        return ""
    try:
        html = fetch(url, accept="text/html").decode("utf-8", "replace")
    except (HTTPError, URLError) as e:
        print(f"  ! Card Kingdom fetch failed ({url}): {e}")
        return ""
    m = CK_PRICE_RE.search(html)
    return m.group(1).replace(",", "") if m else ""


def cents_to_dollars(v):
    return "" if v in (None, "") else round(v / 100.0, 2)


def main():
    boxes = load_boxes()
    today = datetime.date.today().isoformat()
    tcg_cache = {}
    manapool = get_manapool_index()
    rows = []

    for box in boxes:
        pid = int(box["tcgplayer_product_id"])
        print(f"Pricing {box['name']} (tcgplayer {pid})...")

        # TCGplayer (via TCGTracking)
        prices = get_tcg_pricing(box["tcg_set_id"], tcg_cache)
        entry = prices.get(str(pid), {})
        normal = pick_normal(entry.get("tcg", {}))
        tcg_low = normal.get("low", "")
        tcg_market = normal.get("market", "")

        # Manapool
        mp = manapool.get(pid, {})
        mp_low = cents_to_dollars(mp.get("low_price"))
        mp_market = cents_to_dollars(mp.get("price_market"))
        mp_qty = mp.get("available_quantity", "")

        # Card Kingdom
        ck = scrape_cardkingdom(box.get("cardkingdom_url"))

        rows.append({
            "date": today,
            "box_key": box["key"],
            "name": box["name"],
            "tcg_low": tcg_low,
            "tcg_market": tcg_market,
            "manapool_low": mp_low,
            "manapool_market": mp_market,
            "manapool_qty": mp_qty,
            "cardkingdom": ck,
        })
        print(f"    tcg_low={tcg_low} tcg_market={tcg_market} "
              f"mp_low={mp_low} mp_market={mp_market} ck={ck or '-'}")

    if not rows:
        print("No boxes configured; nothing written.")
        return

    # skips boxes already logged today, so re-running the same day adds nothing twice
    written = append_rows(HISTORY_FILE, rows, "box_key", FIELDNAMES)
    print(f"\nLogged {written} box(es) for {today} -> {HISTORY_FILE.name}"
          + (f" ({len(rows) - written} already logged)" if written < len(rows) else ""))


if __name__ == "__main__":
    main()
