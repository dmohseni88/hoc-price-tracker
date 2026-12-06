#!/usr/bin/env python3
"""
Apply a tracker change requested from the site.

The site can't write to the repo by itself, so without a token it opens a GitHub
issue whose body carries the change as JSON:

    ```json
    {"ops": [{"op": "add_items", "key": "hoc-foils", "items": [...]}]}
    ```

The Tracker Request workflow runs this on that issue. Every op is idempotent,
so re-sending a request that was already applied changes nothing.

Ops: add_tracker {tracker}, add_items {key, items}, remove_items {key, ids},
     delete_tracker {key}, fetch {}

Reads the issue body from $ISSUE_BODY (or stdin). Writes a small result file
to $REQUEST_OUT: {"summary": [...], "track": [keys] | "all" | null}.
"""

import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).parent
TRACKERS_FILE = ROOT / "trackers.json"
HISTORY_DIR = ROOT / "history"

KEY_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")   # keys become file names
TYPES = {"cards", "sealed"}
MAX_ITEMS = 500


class BadRequest(Exception):
    pass


def parse_ops(body):
    m = re.search(r"```json\s*(.*?)```", body or "", re.S)
    if not m:
        raise BadRequest("No ```json block found in the request.")
    try:
        data = json.loads(m.group(1))
    except ValueError as e:
        raise BadRequest(f"The request isn't valid JSON: {e}")
    ops = data.get("ops") if isinstance(data, dict) else None
    if not isinstance(ops, list) or not ops:
        raise BadRequest("The request has no ops.")
    return ops


def check_key(key):
    if not isinstance(key, str) or not KEY_RE.match(key):
        raise BadRequest(f"Bad tracker key: {key!r}")
    return key


def clean_items(items):
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise BadRequest("items must be a list (500 at most).")
    out = []
    for it in items:
        if not isinstance(it, dict) or not isinstance(it.get("id"), str) or not it["id"] \
                or not isinstance(it.get("name"), str):
            raise BadRequest("Every item needs an id and a name.")
        out.append(it)
    return out


def apply_ops(trackers, ops):
    """Mutates `trackers`. Returns (summary lines, keys to price | "all" | None, history files to delete)."""
    summary, track, doomed = [], [], []
    by_key = lambda k: next((t for t in trackers if t.get("key") == k), None)

    for op in ops:
        if not isinstance(op, dict):
            raise BadRequest("Each op must be an object.")
        kind = op.get("op")

        if kind == "add_tracker":
            t = op.get("tracker")
            if not isinstance(t, dict):
                raise BadRequest("add_tracker needs a tracker.")
            key = check_key(t.get("key"))
            if t.get("type") not in TYPES:
                raise BadRequest(f"Unknown tracker type: {t.get('type')!r}")
            label = t.get("label")
            if not isinstance(label, str) or not label.strip():
                raise BadRequest("A tracker needs a name.")
            if by_key(key):
                summary.append(f"Tracker `{key}` already exists.")
                continue
            items = clean_items(t.get("items") or [])
            trackers.append({"key": key, "type": t["type"], "label": label.strip()[:120],
                             "subtitle": str(t.get("subtitle") or "")[:300], "items": items})
            summary.append(f"Created tracker **{label.strip()}**.")
            if items and track != "all":
                track.append(key)

        elif kind == "add_items":
            key = check_key(op.get("key"))
            t = by_key(key)
            if not t:
                raise BadRequest(f"No tracker called `{key}`.")
            have = {i.get("id") for i in t.setdefault("items", [])}
            new = [i for i in clean_items(op.get("items")) if i["id"] not in have]
            t["items"].extend(new)
            summary.append(f"Added {len(new)} item(s) to **{t.get('label', key)}**.")
            if new and track != "all" and key not in track:
                track.append(key)

        elif kind == "remove_items":
            key = check_key(op.get("key"))
            t = by_key(key)
            ids = op.get("ids")
            if not isinstance(ids, list):
                raise BadRequest("remove_items needs ids.")
            if t:
                before = len(t.get("items", []))
                t["items"] = [i for i in t.get("items", []) if i.get("id") not in ids]
                summary.append(f"Removed {before - len(t['items'])} item(s) from **{t.get('label', key)}**.")

        elif kind == "delete_tracker":
            key = check_key(op.get("key"))
            t = by_key(key)
            if t:
                trackers.remove(t)
                summary.append(f"Deleted tracker **{t.get('label', key)}**.")
            doomed.append(key)
            if track != "all" and key in track:
                track.remove(key)

        elif kind == "fetch":
            track = "all"
            summary.append("Fetching prices for every tracker.")

        else:
            raise BadRequest(f"Unknown op: {kind!r}")

    return summary, (track or None), doomed


def main():
    body = os.environ.get("ISSUE_BODY")
    if body is None:
        body = sys.stdin.read()
    out_path = os.environ.get("REQUEST_OUT")

    def finish(result, code):
        if out_path:
            Path(out_path).write_text(json.dumps(result), encoding="utf-8")
        print("\n".join(result["summary"]))
        sys.exit(code)

    try:
        trackers = json.loads(TRACKERS_FILE.read_text(encoding="utf-8"))
        summary, track, doomed = apply_ops(trackers, parse_ops(body))
    except BadRequest as e:
        finish({"summary": [f"Couldn't apply this request: {e}"], "track": None}, 1)

    TRACKERS_FILE.write_text(json.dumps(trackers, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    for key in doomed:
        f = HISTORY_DIR / f"{key}.csv"
        if f.exists():
            f.unlink()
    finish({"summary": summary, "track": track}, 0)


if __name__ == "__main__":
    main()
