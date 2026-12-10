#!/usr/bin/env python3
"""
Maintainer helper for the GuralTV remote catalog.

For every playlist listed in manifest.json it:
  * validates that the file exists and looks like an M3U playlist,
  * recomputes its SHA-256,
  * bumps the playlist "version" when the content changed,
then bumps the manifest "version" and "updatedAt" if anything changed.

Run it from the repository root after editing files in playlists/:

    python3 tools/update_manifest.py            # update manifest.json in place
    python3 tools/update_manifest.py --check    # exit 1 if manifest.json is stale (for CI)
"""
import argparse
import datetime
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "manifest.json"
RAW_PREFIX = "https://raw.githubusercontent.com/guralVetal/iptv-playlists/main/"


def sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate_m3u(path: pathlib.Path) -> int:
    text = path.read_text(encoding="utf-8")  # raises on invalid UTF-8
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if not lines or not lines[0].lstrip("﻿").startswith("#EXTM3U"):
        raise ValueError(f"{path.name}: missing #EXTM3U header")
    streams = [l for l in lines if not l.startswith("#")]
    bad = [l for l in streams if not l.split("://", 1)[0] in ("http", "https", "rtsp", "rtmp")]
    if bad:
        raise ValueError(f"{path.name}: unsupported stream URLs: {bad[:3]}")
    if not streams:
        raise ValueError(f"{path.name}: no streams")
    return len(streams)


def local_path(entry: dict) -> pathlib.Path:
    url = entry["url"]
    if not url.startswith(RAW_PREFIX):
        raise ValueError(f"{entry['id']}: URL must start with {RAW_PREFIX}")
    return ROOT / url[len(RAW_PREFIX):]


def epg_urls(value) -> list:
    """XMLTV guides of a manifest field: a string (comma-separated) or a list of strings."""
    items = value if isinstance(value, list) else [value] if value else []
    return [u.strip() for item in items for u in str(item).split(",") if u.strip()]


def validate_epg(where: str, entry: dict) -> None:
    """epgUrl / epgUrls must be HTTPS links to XMLTV files, not to playlists."""
    for url in epg_urls(entry.get("epgUrl")) + epg_urls(entry.get("epgUrls")):
        if not url.startswith("https://"):
            raise SystemExit(f"{where}: EPG guide must use HTTPS: {url}")
        if url.lower().split("?", 1)[0].endswith((".m3u", ".m3u8")):
            raise SystemExit(f"{where}: EPG guide points to a playlist, not to XMLTV: {url}")


def validate_epg_mapping() -> None:
    """epg-mapping.json (optional) must be readable by the app: version 1, a guide id per entry."""
    path = ROOT / "epg-mapping.json"
    if not path.exists():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("version", 1) != 1:
        raise SystemExit("epg-mapping.json: the app reads version 1 only")
    for source in data.get("sources", []):
        if not str(source.get("url", "")).startswith("https://"):
            raise SystemExit(f"epg-mapping.json: source without an HTTPS url: {source.get('url')}")
        for table in ("mappings", "names"):
            for key, entry in source.get(table, {}).items():
                guide = entry if isinstance(entry, str) else entry.get("id") if isinstance(entry, dict) else None
                if not key.strip() or not isinstance(guide, str) or not guide.strip():
                    raise SystemExit(f"epg-mapping.json: {table}[{key!r}] has no guide id")
    print("epg-mapping.json: ok")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="only verify, do not write")
    args = parser.parse_args()

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    changed = False
    validate_epg("manifest", manifest)
    validate_epg_mapping()
    for entry in manifest["playlists"]:
        validate_epg(entry["id"], entry)
        path = local_path(entry)
        count = validate_m3u(path)
        digest = sha256(path)
        if entry.get("sha256") != digest:
            changed = True
            entry["sha256"] = digest
            entry["version"] = int(entry.get("version", 0)) + 1
            print(f"{entry['id']}: changed -> version {entry['version']} ({count} streams)")
        else:
            print(f"{entry['id']}: unchanged (version {entry['version']}, {count} streams)")

    if not changed:
        print("manifest.json is up to date")
        return 0
    if args.check:
        print("manifest.json is stale: run tools/update_manifest.py", file=sys.stderr)
        return 1

    manifest["version"] = int(manifest.get("version", 0)) + 1
    manifest["updatedAt"] = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"manifest.json -> version {manifest['version']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
