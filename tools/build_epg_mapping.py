#!/usr/bin/env python3
"""Builds epg-mapping.json: which guide channel each catalog TV channel takes its programmes from.

The app does not guess: it uses only the pairs written in epg-mapping.json, keyed by the
channel's tvg-id ("mappings") or, for a channel without one, by its name ("names"). This tool
proposes the pairs; a person reviews them. Rules:

- exact            the tvg-id is a guide channel id                          confidence 1.0
- normalized_id    the same after dropping HD (picture quality), UA and
                   other region tags, case and punctuation                   confidence 0.9
- normalized_name  the channel name matches one of the guide channel's
                   names the same way                                        confidence 0.75
- manual           written by a person; kept as is on every run              confidence 1.0

UA marks a Ukrainian channel: among several versions of a channel the Ukrainian one wins, and a
UA channel never takes a foreign version. A channel with no region tag whose only match is a
foreign version (EU, PL, KZ, RU...) goes to "review" instead, as do names that fit several
different channels. "review" is for people; the app ignores it.

    python3 tools/build_epg_mapping.py            # rebuild from the guides in manifest.json
    python3 tools/build_epg_mapping.py --check    # only print the counts

Only the Python standard library is needed. The guide is downloaded once (~21 MB).
"""
import argparse
import collections
import datetime
import gzip
import html
import io
import json
import pathlib
import re
import sys
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "manifest.json"
OUTPUT = ROOT / "epg-mapping.json"
sys.dont_write_bytecode = True  # no __pycache__ in the repository
sys.path.insert(0, str(ROOT / "tools"))
from update_manifest import epg_urls, local_path  # noqa: E402

CONFIDENCE = {"exact": 1.0, "normalized_id": 0.9, "normalized_name": 0.75, "manual": 1.0}
REGIONS = {"ua", "ru", "kz", "by", "eu", "uk", "md", "am", "ge", "az", "uz", "kg", "lv", "lt", "ee", "il", "us", "de", "pl", "tr"}
DROP = {"hd"} | REGIONS  # picture quality and region are not part of a channel's name
EXTINF_NAME = re.compile(r',(?=[^"]*$)')


def tokens(text: str) -> list:
    text = html.unescape(text or "").lower().replace("ё", "е")
    return [t for t in re.split(r"[^0-9a-zа-яіїєґ+]+", text) if t]


def norm(text: str) -> str:
    return "".join(t for t in tokens(text) if t not in DROP)


def regions(*texts) -> set:
    found = set()
    for text in texts:
        found |= {t for t in tokens(text) if t in REGIONS}
        low = (text or "").lower()
        if re.search(r"україн|украин|ukrain", low):
            found.add("ua")
        if re.search(r"росси|росія|russia|снг", low):
            found.add("ru")
        if re.search(r"казахстан|kazakh", low):
            found.add("kz")
    return found


def app_name_key(name: str) -> str:
    """The app's key for a channel without tvg-id (StableKey.normalizeName): NFKC, lower case, letters and digits."""
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", name).lower())


def load_guide(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": "GuralTV-catalog-tools/1.0"})
    with urllib.request.urlopen(request, timeout=300) as response:
        data = response.read()
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    names, programmes = {}, collections.Counter()
    for _, el in ET.iterparse(io.BytesIO(data), events=("end",)):
        if el.tag == "channel":
            names[el.get("id", "").strip()] = [(d.text or "").strip() for d in el.findall("display-name")]
            el.clear()
        elif el.tag == "programme":
            programmes[el.get("channel", "").strip().lower()] += 1
            el.clear()
    return names, programmes


def catalog_channels(manifest: dict, guide_url: str):
    """(playlist id, name, tvg-id) of the TV channels whose playlists use the guide; films are skipped."""
    catalog = epg_urls(manifest.get("epgUrl")) + epg_urls(manifest.get("epgUrls"))
    for entry in manifest["playlists"]:
        guides = epg_urls(entry.get("epgUrl")) + epg_urls(entry.get("epgUrls")) + catalog
        if entry.get("type") != "TV" or guide_url not in guides:
            continue
        for line in local_path(entry).read_text(encoding="utf-8").splitlines():
            if not line.startswith("#EXTINF") or 'radio="true"' in line:
                continue
            name = EXTINF_NAME.split(line.strip(), maxsplit=1)[-1].strip()
            group = (re.search(r'group-title="([^"]*)"', line) or [None, ""])[1]
            if "|" in name or group == "KINO ZAL":  # films: "Title|year|genre"
                continue
            tvg = html.unescape((re.search(r'tvg-id="([^"]*)"', line) or [None, ""])[1]).strip()
            yield entry["id"], name, tvg


def build_source(url: str, manifest: dict, previous: dict) -> dict:
    names, programmes = load_guide(url)
    live = {cid for cid in names if programmes[cid.lower()]}
    exact = {cid.lower(): cid for cid in live}
    by_id, by_name = collections.defaultdict(set), collections.defaultdict(set)
    for cid in live:
        by_id[norm(cid)].add(cid)
        for n in names[cid]:
            by_name[norm(n)].add(cid)
    region_of = {cid: regions(cid, *names[cid]) for cid in names}

    def choose(candidates, ours):
        c = set(candidates)
        if "ua" in ours:
            c = {x for x in c if not (region_of[x] - {"ua"})}  # a UA channel never takes a foreign version
            if not c:
                return None, "only a foreign version"
        ukrainian = {x for x in c if "ua" in region_of[x]}
        if ukrainian:
            c = ukrainian  # the Ukrainian version wins
        elif len(c) > 1:
            plain = {x for x in c if not region_of[x]}
            c = plain or c
        if len(c) == 1 or len({norm(x) for x in c}) == 1:  # one channel, maybe in two qualities
            pick = max(c, key=lambda x: programmes[x.lower()])
            foreign = region_of[pick] - {"ua"} - ours
            if foreign:
                return None, "only a foreign version: " + pick
            return pick, ""
        return None, "several channels: " + ", ".join(sorted(c))

    manual_ids = {k: v for k, v in previous.get("mappings", {}).items() if isinstance(v, dict) and v.get("method") == "manual"}
    manual_names = {k: v for k, v in previous.get("names", {}).items() if isinstance(v, dict) and v.get("method") == "manual"}
    mappings, by_channel_name, review = {}, {}, []
    seen = set()
    for playlist, name, tvg in catalog_channels(manifest, url):
        key = tvg.lower() if tvg else "name:" + app_name_key(name)
        if key in seen or key == "name:":
            continue
        seen.add(key)
        if (tvg and tvg.lower() in {k.lower() for k in manual_ids}) or (not tvg and name in manual_names):
            continue
        ours = regions(name, tvg)
        pick, method, why = None, None, ""
        if tvg and tvg.lower() in exact:
            pick, method = exact[tvg.lower()], "exact"
        else:
            for method, candidates in (("normalized_id", by_id.get(norm(tvg), set()) if tvg else set()),
                                       ("normalized_name", by_name.get(norm(name), set()) | by_id.get(norm(name), set()))):
                if candidates:
                    pick, why = choose(candidates, ours)
                    if pick:
                        break
        if pick and method != "exact" and "ua" in ours and "ua" not in region_of[pick]:
            # A Ukrainian channel paired with an unmarked one while the guide also has
            # "<the same name> Ukraine": which one the stream shows needs a person.
            twins = {x for suffix in ("ukraine", "ukraina", "україна", "украина")
                     for x in by_name.get(norm(name) + suffix, set()) | by_id.get(norm(name) + suffix, set())
                     if "ua" in region_of[x] and x != pick}
            if twins:
                why = f"Ukrainian version unclear: {pick} or {', '.join(sorted(twins))}"
                pick = None
        if not pick:
            if why:
                review.append({"playlist": playlist, "channel": name, "tvgId": tvg or None, "reason": why})
            continue
        item = {"id": pick, "method": method, "confidence": CONFIDENCE[method], "guideNames": names[pick][:3]}
        if tvg:
            mappings[tvg] = item
        else:
            by_channel_name[name] = item

    mappings.update(manual_ids)
    by_channel_name.update(manual_names)
    return {
        "url": url,
        "mappings": dict(sorted(mappings.items(), key=lambda kv: kv[0].lower())),
        "names": dict(sorted(by_channel_name.items(), key=lambda kv: kv[0].lower())),
        "review": sorted(review, key=lambda r: (r["reason"], r["channel"].lower())),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="print the counts, do not write")
    args = ap.parse_args()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    previous = json.loads(OUTPUT.read_text(encoding="utf-8")) if OUTPUT.exists() else {}
    old = {s["url"]: s for s in previous.get("sources", [])}
    urls = list(dict.fromkeys(u for e in manifest["playlists"] for u in epg_urls(e.get("epgUrl")) + epg_urls(e.get("epgUrls"))))
    urls += [u for u in epg_urls(manifest.get("epgUrl")) + epg_urls(manifest.get("epgUrls")) if u not in urls]
    sources = [build_source(url, manifest, old.get(url, {})) for url in urls]

    for s in sources:
        methods = collections.Counter(v["method"] for v in list(s["mappings"].values()) + list(s["names"].values()))
        print(f"{s['url']}: {len(s['mappings'])} by tvg-id + {len(s['names'])} by name = "
              f"{len(s['mappings']) + len(s['names'])} channels {dict(methods)}; {len(s['review'])} for review")
    if args.check:
        return 0
    result = {
        "version": 1,
        "generatedAt": datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "about": "Catalog channel -> guide channel pairs, built by tools/build_epg_mapping.py and reviewed by people. "
                 "Keys: tvg-id (mappings) or channel name (names). The app uses only these pairs; review is ignored.",
        "sources": sources,
    }
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{OUTPUT.name} written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
