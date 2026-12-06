#!/usr/bin/env python3
"""
Daily price tracker for The Hobbit companion-Commander set (HOC) foil cards.
"""

import json
import time
import datetime
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import HTTPError, URLError

from history import logged_keys, append_rows

SCRYFALL_BASE = "https://api.scryfall.com/cards/hoc"
CARDS_FILE = Path(__file__).parent / "cards.json"
HISTORY_FILE = Path(__file__).parent / "price_history.csv"
REQUEST_DELAY = 0.15


def load_cards():
    with open(CARDS_FILE) as f:
        return json.load(f)


def fetch_card(collector_number):
    url = f"{SCRYFALL_BASE}/{collector_number}"
    req = Request(url, headers={
        "User-Agent": "HOC-Price-Tracker/1.0 (personal use)",
        "Accept": "*/*",
    })
    try:
        with urlopen(req, timeout=15) as resp:
            return json.load(resp)
    except (HTTPError, URLError) as e:
        print(f"  ! failed fetching #{collector_number}: {e}")
        return None


def main():
    cards = load_cards()
    today = datetime.date.today().isoformat()
    # Cards already logged today are skipped, so a second run the same day
    # only fills in anything that failed the first time.
    done = logged_keys(HISTORY_FILE, today, "collector_number")
    rows = []

    for card in cards:
        num = card["collector_number"]
        if str(num) in done:
            continue
        print(f"Fetching #{num:>3} {card['name']}...")
        data = fetch_card(num)
        time.sleep(REQUEST_DELAY)
        if not data:
            continue

        prices = data.get("prices", {})
        rows.append({
            "date": today,
            "collector_number": num,
            "name": data.get("name", card["name"]),
            "usd_foil": prices.get("usd_foil") or "",
            "usd": prices.get("usd") or "",
            "eur_foil": prices.get("eur_foil") or "",
            "scryfall_uri": data.get("scryfall_uri", ""),
        })

    if not rows:
        print(f"All {len(done)} cards already logged for {today}." if done
              else "No data fetched, aborting without writing.")
        return

    written = append_rows(HISTORY_FILE, rows, "collector_number")
    print(f"\nLogged {written} cards for {today} -> {HISTORY_FILE.name}")


if __name__ == "__main__":
    main()
