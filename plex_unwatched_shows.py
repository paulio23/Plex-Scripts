#!/usr/bin/env python3
# Written by Paul Kaloudis
"""
List TV shows on a Plex server that no user has ever watched,
sorted by how long ago they were added (oldest first).

"Watched by any user" is determined from the server-wide play history
(/status/sessions/history/all), which covers every account on the server,
plus the token owner's own viewed-episode counts as a fallback.
This requires an admin/owner token.

Usage:
    export PLEX_TOKEN=your_token_here
    python3 plex_unwatched_shows.py
    python3 plex_unwatched_shows.py --host 192.168.1.142 --port 32400 --csv out.csv

Finding your token: in the Plex web app, open any item > "..." > Get Info >
View XML, then copy the X-Plex-Token value from the URL.

Standard library only; no pip installs needed.
"""

import argparse
import csv
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

PAGE_SIZE = 500


def plex_get(base, token, path, params=None):
    params = dict(params or {})
    url = f"{base}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "X-Plex-Token": token},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.load(resp)["MediaContainer"]
    except urllib.error.HTTPError as e:
        if e.code == 401:
            sys.exit("Error: Plex rejected the token (401 Unauthorized).")
        sys.exit(f"Error: HTTP {e.code} from {url}")
    except urllib.error.URLError as e:
        sys.exit(f"Error: could not reach Plex at {base}: {e.reason}")


def paged(base, token, path, extra=None):
    """Yield the 'Metadata' items from a paged Plex endpoint."""
    start = 0
    while True:
        params = dict(extra or {})
        params["X-Plex-Container-Start"] = start
        params["X-Plex-Container-Size"] = PAGE_SIZE
        mc = plex_get(base, token, path, params)
        items = mc.get("Metadata", [])
        yield from items
        start += len(items)
        total = mc.get("totalSize", mc.get("size", 0))
        if not items or start >= total:
            break


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="192.168.1.142")
    ap.add_argument("--port", default=32400, type=int)
    ap.add_argument("--token", default=os.environ.get("PLEX_TOKEN"),
                    help="Plex token (or set PLEX_TOKEN)")
    ap.add_argument("--https", action="store_true", help="use https instead of http")
    ap.add_argument("--csv", metavar="FILE", help="also write results to a CSV file")
    args = ap.parse_args()

    if not args.token:
        sys.exit("Error: provide a Plex token via --token or the PLEX_TOKEN env var.")

    base = f"{'https' if args.https else 'http'}://{args.host}:{args.port}"

    # 1. TV libraries
    sections = plex_get(base, args.token, "/library/sections").get("Directory", [])
    tv_sections = [s for s in sections if s.get("type") == "show"]
    if not tv_sections:
        sys.exit("No TV show libraries found on this server.")

    # 2. Every show ratingKey that has ever had an episode played by any account
    print("Reading server-wide watch history...", file=sys.stderr)
    watched_keys = set()
    for entry in paged(base, args.token, "/status/sessions/history/all"):
        if entry.get("type") == "episode" and entry.get("grandparentRatingKey"):
            watched_keys.add(str(entry["grandparentRatingKey"]))

    # 3. Walk all shows, keep those with no plays anywhere
    unwatched = []
    for sec in tv_sections:
        print(f"Scanning library: {sec['title']}", file=sys.stderr)
        for show in paged(base, args.token, f"/library/sections/{sec['key']}/all",
                          {"type": 2}):
            if str(show.get("ratingKey")) in watched_keys:
                continue
            if show.get("viewedLeafCount", 0) > 0:  # token owner's own watches
                continue
            if show.get("lastViewedAt"):
                continue
            added = show.get("addedAt")
            if not added:
                continue
            unwatched.append({
                "library": sec["title"],
                "title": show.get("title", "?"),
                "year": show.get("year", ""),
                "episodes": show.get("leafCount", 0),
                "added": datetime.fromtimestamp(added),
            })

    # 4. Oldest-added first
    unwatched.sort(key=lambda s: s["added"])
    now = datetime.now()

    if not unwatched:
        print("Every show has been watched by someone.")
        return

    print(f"\n{len(unwatched)} never-watched shows (longest on server first):\n")
    print(f"{'Added':<12}{'Days':>6}  {'Eps':>5}  {'Library':<16}Title")
    print("-" * 78)
    for s in unwatched:
        days = (now - s["added"]).days
        year = f" ({s['year']})" if s["year"] else ""
        print(f"{s['added']:%Y-%m-%d}  {days:>6}  {s['episodes']:>5}  "
              f"{s['library'][:15]:<16}{s['title']}{year}")

    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["title", "year", "library", "episodes", "date_added", "days_on_server"])
            for s in unwatched:
                w.writerow([s["title"], s["year"], s["library"], s["episodes"],
                            f"{s['added']:%Y-%m-%d}", (now - s["added"]).days])
        print(f"\nWrote {args.csv}", file=sys.stderr)


if __name__ == "__main__":
    main()
