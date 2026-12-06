"""
Shared helpers for the daily price-history CSVs.

Every tracker appends one row per item per day. These helpers make that safe
to re-run: a (date, item) pair that's already in the file is never written twice,
and a re-run fills in any item that failed earlier the same day.
"""

import csv


def logged_keys(path, date, key_field):
    """Return the set of `key_field` values already logged in `path` for `date`."""
    if not path.exists():
        return set()
    with open(path, newline="", encoding="utf-8") as f:
        return {str(r[key_field]) for r in csv.DictReader(f) if r.get("date") == date}


def append_rows(path, rows, key_field, fieldnames=None):
    """Append `rows` to `path`, skipping any (date, key) already there. Returns rows written."""
    done = {}
    new = []
    for r in rows:
        date = r["date"]
        if date not in done:
            done[date] = logged_keys(path, date, key_field)
        if str(r[key_field]) in done[date]:
            continue
        done[date].add(str(r[key_field]))
        new.append(r)
    if not new:
        return 0

    file_exists = path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames or list(new[0].keys()))
        if not file_exists:
            writer.writeheader()
        writer.writerows(new)
    return len(new)
