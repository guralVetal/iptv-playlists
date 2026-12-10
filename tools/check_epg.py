#!/usr/bin/env python3
"""Checks the TV guides (XMLTV) of manifest.json against the playlists' tvg-id values.

For every playlist with TV channels it lists which guides cover which tvg-ids, by EXACT
match (case-insensitive), the way the app matches them. Names are never used: a guide's
channel is the right one only when the playlist's tvg-id is that channel's id.

    python3 tools/check_epg.py                       # guides from manifest.json
    python3 tools/check_epg.py --guide URL [...]     # try other guides against all playlists
    python3 tools/check_epg.py --missing 55          # list the tvg-ids of playlist 55 with no guide

Exits with 1 if a guide in the manifest cannot be downloaded, is not XMLTV, or has no
programme for the next 24 hours. Needs only the Python standard library.
"""
import argparse
import datetime
import gzip
import html
import json
import pathlib
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "manifest.json"
sys.dont_write_bytecode = True  # no __pycache__ in the repository
sys.path.insert(0, str(ROOT / "tools"))
from update_manifest import epg_urls, local_path  # noqa: E402

TVG_ID = re.compile(r'tvg-id="([^"]*)"')


def playlist_ids(path: pathlib.Path) -> set:
    """Lower-cased tvg-ids of the TV channels (radio entries have no guide)."""
    ids = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("#EXTINF") and 'radio="true"' not in line:
            m = TVG_ID.search(line)
            if m and m.group(1).strip():
                ids.add(html.unescape(m.group(1)).strip().lower())
    return ids


def parse_time(value: str) -> datetime.datetime:
    digits = value.strip()[:14].ljust(14, "0")
    rest = value.strip()[14:].strip()
    t = datetime.datetime.strptime(digits, "%Y%m%d%H%M%S")
    offset = datetime.timedelta()
    if len(rest) >= 5 and rest[0] in "+-":
        offset = datetime.timedelta(hours=int(rest[1:3]), minutes=int(rest[3:5])) * (1 if rest[0] == "+" else -1)
    return (t - offset).replace(tzinfo=datetime.timezone.utc)


def load_guide(url: str) -> dict:
    """Channel ids of a guide and, per channel, whether it has programmes in the next 24 hours."""
    request = urllib.request.Request(url, headers={"User-Agent": "GuralTV-catalog-check/1.0"})
    with urllib.request.urlopen(request, timeout=180) as response:
        data = response.read()
    download = len(data)
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    now = datetime.datetime.now(datetime.timezone.utc)
    soon = now + datetime.timedelta(hours=24)
    channels, current = set(), set()
    try:
        for _, el in ET.iterparse(__import__("io").BytesIO(data), events=("end",)):
            if el.tag == "channel":
                channels.add((el.get("id") or "").strip().lower())
                el.clear()
            elif el.tag == "programme":
                cid = (el.get("channel") or "").strip().lower()
                try:
                    start, stop = parse_time(el.get("start", "")), parse_time(el.get("stop") or el.get("start", ""))
                    if stop > now and start < soon:
                        current.add(cid)
                except ValueError:
                    pass
                el.clear()
    except ET.ParseError as e:
        raise ValueError(f"not an XMLTV file ({e})")
    return {"channels": channels | current, "current": current, "download": download, "bytes": len(data)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--guide", action="append", help="check this guide instead of the manifest's (repeatable)")
    ap.add_argument("--missing", metavar="PLAYLIST_ID", help="list this playlist's tvg-ids that no guide covers")
    args = ap.parse_args()

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    catalog = epg_urls(manifest.get("epgUrl")) + epg_urls(manifest.get("epgUrls"))
    playlists = []
    for entry in manifest["playlists"]:
        ids = playlist_ids(local_path(entry))
        if ids:
            own = epg_urls(entry.get("epgUrl")) + epg_urls(entry.get("epgUrls"))
            guides = args.guide or list(dict.fromkeys(own + catalog))
            playlists.append((entry["id"], ids, guides))

    failed = False
    loaded = {}
    for url in dict.fromkeys(u for _, _, g in playlists for u in g):
        try:
            loaded[url] = load_guide(url)
            g = loaded[url]
            print(f"guide {url}: {len(g['channels'])} channels, {len(g['current'])} with programmes in the next 24 h, download {g['download'] // 1024} KB ({g['bytes'] // 1024} KB unpacked)")
            if not g["current"]:
                print("  ERROR: no programme for the next 24 hours", file=sys.stderr)
                failed = True
        except Exception as e:  # noqa: BLE001 - report every kind of failure
            print(f"guide {url}: ERROR {e}", file=sys.stderr)
            failed = True

    print()
    print(f"{'playlist':24} {'tvg-ids':>7} {'covered':>8}   by guide")
    total_ids, total_covered = set(), set()
    for pid, ids, guides in playlists:
        covered = set()
        per_guide = []
        for url in guides:
            g = loaded.get(url)
            if g is None:
                continue
            hit = ids & g["channels"]
            new = hit - covered  # what this guide adds after the ones before it
            covered |= hit
            per_guide.append(f"{url.split('//', 1)[-1][:40]}: +{len(new)}")
        total_ids |= ids
        total_covered |= covered
        print(f"{pid:24} {len(ids):7} {len(covered):8}   " + ("; ".join(per_guide) or "no guide"))
        if args.missing == pid:
            print("  no guide for: " + ", ".join(sorted(ids - covered)))
    print(f"{'ALL':24} {len(total_ids):7} {len(total_covered):8}")
    return 1 if failed and not args.guide else 0


if __name__ == "__main__":
    sys.exit(main())
