#!/usr/bin/env python3
"""
Daily price tracker for every tracker in trackers.json.

A tracker is a labeled group of items of one type:

  cards  : single cards (one exact printing + finish each)
             Scryfall     -> TCGplayer market price (`scry`) and Cardmarket EUR
             TCGTracking  -> TCGplayer low/market + Manapool price and stock
  sealed : sealed products (booster boxes, bundles, ...)
             TCGTracking  -> TCGplayer low/market
             Manapool     -> public sealed API (prices in CENTS)
             Card Kingdom -> sealed pricelist, or the product page as a fallback

Each tracker gets its own file, history/<tracker key>.csv, with one row per
item per day. Re-running on the same day only fills in what's missing.

Usage: python track.py            # every tracker
       python track.py hoc-foils  # just the named tracker(s)
"""

import datetime
import json
import re
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from history import append_rows, logged_keys

ROOT = Path(__file__).parent
TRACKERS_FILE = ROOT / "trackers.json"
HISTORY_DIR = ROOT / "history"

SCRYFALL_COLLECTION = "https://api.scryfall.com/cards/collection"
TT_BASE = "https://openapi.tcgtracking.com/v1"
MANAPOOL_SEALED = "https://manapool.com/api/v1/prices/sealed"
CK_SEALED = "https://api.cardkingdom.com/api/sealed_pricelist"

# A browser-like UA keeps Card Kingdom / the APIs from refusing the request.
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/125.0 Safari/537.36 HOC-Price-Tracker/1.0")

CARD_FIELDS = ["date", "item", "name", "scry", "eur", "tcg_low", "tcg_market",
               "manapool", "manapool_qty"]
SEALED_FIELDS = ["date", "item", "name", "tcg_low", "tcg_market",
                 "manapool_low", "manapool_market", "manapool_qty", "cardkingdom"]

CK_PRICE_RE = re.compile(
    r'property="product:price:amount"\s+content="\$?([\d,]+\.\d{2})"', re.I)


def fetch(url, accept="application/json", data=None, timeout=30):
    headers = {"User-Agent": UA, "Accept": accept}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = Request(url, data=data, headers=headers)
    with urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_json(url, payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    return json.loads(fetch(url, data=data))


def blank(v):
    return "" if v is None else v


# ── shared, cached lookups ────────────────────────────────────────────────
_set_pricing = {}
_product_set = {}
_manapool_sealed = None
_ck_sealed = None


def tt_set_pricing(set_id):
    """TCGTracking pricing for one TCGplayer set -> {product_id_str: entry}."""
    if set_id not in _set_pricing:
        try:
            _set_pricing[set_id] = fetch_json(f"{TT_BASE}/1/sets/{set_id}/pricing").get("prices", {})
        except (HTTPError, URLError, ValueError) as e:
            print(f"  ! TCGTracking pricing failed for set {set_id}: {e}")
            _set_pricing[set_id] = {}
    return _set_pricing[set_id]


def tt_product_set(product_id):
    """The TCGplayer set id a product belongs to (used when an item doesn't store it)."""
    if product_id not in _product_set:
        try:
            prod = fetch_json(f"{TT_BASE}/products/{product_id}").get("product") or {}
            _product_set[product_id] = prod.get("group_id")
        except (HTTPError, URLError, ValueError) as e:
            print(f"  ! TCGTracking product lookup failed for {product_id}: {e}")
            _product_set[product_id] = None
    return _product_set[product_id]


def pick_variant(tcg, foil):
    """tcg looks like {'Foil': {'low': .., 'market': ..}, 'Normal': {...}}."""
    for key, val in (tcg or {}).items():
        k = key.lower()
        if (foil and "foil" in k and "non" not in k) or (not foil and k == "normal"):
            return val or {}
    return {}


def manapool_sealed():
    """{tcgplayer_product_id: row} from Manapool's public sealed-price API."""
    global _manapool_sealed
    if _manapool_sealed is None:
        _manapool_sealed = {}
        try:
            for row in fetch_json(MANAPOOL_SEALED).get("data", []):
                if row.get("tcgplayer_product_id") is not None:
                    _manapool_sealed[int(row["tcgplayer_product_id"])] = row
        except (HTTPError, URLError, ValueError) as e:
            print(f"  ! Manapool sealed fetch failed: {e}")
    return _manapool_sealed


def ck_sealed():
    """{url slug: retail price} from Card Kingdom's sealed pricelist."""
    global _ck_sealed
    if _ck_sealed is None:
        _ck_sealed = {}
        try:
            for row in fetch_json(CK_SEALED).get("data", []):
                slug = (row.get("url") or "").rstrip("/").rsplit("/", 1)[-1]
                if slug and row.get("price_retail"):
                    _ck_sealed[slug] = row["price_retail"]
        except (HTTPError, URLError, ValueError) as e:
            print(f"  ! Card Kingdom sealed pricelist failed: {e}")
    return _ck_sealed


def cardkingdom_price(url):
    """Card Kingdom list price for a product URL, or '' if unavailable."""
    if not url:
        return ""
    slug = url.rstrip("/").rsplit("/", 1)[-1]
    if slug in ck_sealed():
        return ck_sealed()[slug]
    try:   # not in the pricelist — read it off the product page
        html = fetch(url, accept="text/html").decode("utf-8", "replace")
    except (HTTPError, URLError) as e:
        print(f"  ! Card Kingdom fetch failed ({url}): {e}")
        return ""
    m = CK_PRICE_RE.search(html)
    return m.group(1).replace(",", "") if m else ""


def cents_to_dollars(v):
    return "" if v in (None, "") else round(v / 100.0, 2)


# ── cards ─────────────────────────────────────────────────────────────────
def scryfall_cards(items):
    """Look up items on Scryfall, 75 per request -> {(set, collector_number): card}."""
    found = {}
    for i in range(0, len(items), 75):
        batch = items[i:i + 75]
        payload = {"identifiers": [{"set": it["set"], "collector_number": str(it["cn"])} for it in batch]}
        try:
            data = fetch_json(SCRYFALL_COLLECTION, payload)
        except (HTTPError, URLError, ValueError) as e:
            print(f"  ! Scryfall lookup failed: {e}")
            continue
        for card in data.get("data", []):
            found[(card["set"], card["collector_number"])] = card
        time.sleep(0.15)
    return found


def price_cards(tracker, today, todo):
    cards = scryfall_cards(todo)
    rows = []
    for it in todo:
        foil = it.get("finish", "nonfoil") != "nonfoil"
        card = cards.get((it["set"].lower(), str(it["cn"])), {})
        prices = card.get("prices", {})
        if foil:
            scry = prices.get("usd_foil") or prices.get("usd_etched")
            eur = prices.get("eur_foil")
        else:
            scry, eur = prices.get("usd"), prices.get("eur")

        product_id = it.get("tcgplayer_id") or card.get("tcgplayer_id") or card.get("tcgplayer_etched_id")
        variant, manapool, manapool_qty = {}, None, None
        if product_id:
            set_id = it.get("tcg_set_id") or tt_product_set(product_id)
            entry = tt_set_pricing(set_id).get(str(product_id), {}) if set_id else {}
            variant = pick_variant(entry.get("tcg"), foil)
            manapool = (entry.get("manapool") or {}).get("foil" if foil else "normal")
            manapool_qty = entry.get("mp_qty")

        row = {
            "date": today, "item": it["id"], "name": it["name"],
            "scry": blank(scry), "eur": blank(eur),
            "tcg_low": blank(variant.get("low")), "tcg_market": blank(variant.get("market")),
            "manapool": blank(manapool), "manapool_qty": blank(manapool_qty),
        }
        if not any(row[k] != "" for k in ("scry", "tcg_low", "tcg_market", "manapool")):
            print(f"  ! no prices found for {it['name']} ({it['id']}) — skipped, a re-run will retry")
            continue
        rows.append(row)
    return rows


# ── sealed ────────────────────────────────────────────────────────────────
def price_sealed(tracker, today, todo):
    rows = []
    for it in todo:
        pid = int(it["tcgplayer_product_id"])
        set_id = it.get("tcg_set_id") or tt_product_set(pid)
        entry = tt_set_pricing(set_id).get(str(pid), {}) if set_id else {}
        normal = pick_variant(entry.get("tcg"), False)
        mp = manapool_sealed().get(pid, {})
        rows.append({
            "date": today, "item": it["id"], "name": it["name"],
            "tcg_low": blank(normal.get("low")), "tcg_market": blank(normal.get("market")),
            "manapool_low": cents_to_dollars(mp.get("low_price")),
            "manapool_market": cents_to_dollars(mp.get("price_market")),
            "manapool_qty": blank(mp.get("available_quantity")),
            "cardkingdom": cardkingdom_price(it.get("cardkingdom_url")),
        })
    return rows


TYPES = {
    "cards": (price_cards, CARD_FIELDS),
    "sealed": (price_sealed, SEALED_FIELDS),
}


def main():
    trackers = json.loads(TRACKERS_FILE.read_text(encoding="utf-8"))
    only = set(sys.argv[1:])
    today = datetime.date.today().isoformat()
    HISTORY_DIR.mkdir(exist_ok=True)

    for tracker in trackers:
        key, items = tracker["key"], tracker.get("items", [])
        if only and key not in only:
            continue
        if tracker.get("type") not in TYPES:
            print(f"{key}: unknown type {tracker.get('type')!r}, skipped")
            continue
        price, fields = TYPES[tracker["type"]]
        path = HISTORY_DIR / f"{key}.csv"
        done = logged_keys(path, today, "item")
        todo = [it for it in items if it["id"] not in done]
        if not todo:
            print(f"{key}: {len(items)} item(s), nothing new to log for {today}")
            continue
        print(f"{key}: pricing {len(todo)} of {len(items)} item(s)...")
        try:
            rows = price(tracker, today, todo)
        except Exception as e:   # one broken tracker shouldn't stop the others
            print(f"  ! {key} failed: {e!r}")
            continue
        written = append_rows(path, rows, "item", fields)
        print(f"  logged {written} row(s) -> history/{path.name}")


if __name__ == "__main__":
    main()
