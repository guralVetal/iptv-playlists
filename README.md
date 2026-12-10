# GuralTV — remote playlist catalog

Standard playlists for the [GuralTV](https://github.com/guralVetal) Android app. The app reads
`manifest.json` from this repository over HTTPS (raw.githubusercontent.com), downloads the
playlists whose `version` changed, verifies their SHA-256 and replaces its local copy atomically.
Users get catalog updates without reinstalling the app.

```
manifest.json          catalog description (read by the app)
playlists/tv.m3u       TV channels
playlists/radio.m3u    radio stations
playlists/additional.m3u  extra TV + radio (mixed)
tools/update_manifest.py  maintainer helper: checksums + version bumps (+ EPG link checks)
tools/check_epg.py        maintainer helper: which channels the TV guides cover (by tvg-id)
tools/build_epg_mapping.py  maintainer helper: proposes epg-mapping.json (channel -> guide channel)
epg-mapping.json          reviewed pairs "catalog channel -> guide channel" for the TV guide
```

## Updating a playlist

1. Edit a file in `playlists/` (UTF-8, must start with `#EXTM3U`).
2. Run `python3 tools/update_manifest.py`. It validates every playlist, recomputes `sha256`,
   bumps the `version` of each changed playlist and the manifest `version`/`updatedAt`.
3. Commit and push. Apps pick the change up on next launch, on the periodic background check,
   or when the user taps **Update Playlists**.

CI (`.github/workflows/validate.yml`) fails if `manifest.json` is out of date.

## manifest.json (schema 1)

| Field | Meaning |
|---|---|
| `schemaVersion` | Format version. Apps refuse manifests newer than they support. |
| `version` | Catalog revision (informational). |
| `updatedAt` | ISO-8601 time of the last change. |
| `epgUrl` | Optional XMLTV guide for all playlists (tried after each playlist's own). |
| `epgUrls` | More catalog-wide guides, in order (newer apps; older ones read only `epgUrl`). |
| `playlists[].id` | Stable unique id. Never reuse an id for different content. |
| `playlists[].name` | Display name. |
| `playlists[].type` | `TV`, `RADIO` or `MIXED` (MIXED = the app classifies each entry). |
| `playlists[].url` | HTTPS URL of the playlist file. |
| `playlists[].version` | Increase to make apps download the playlist again. |
| `playlists[].enabled` | `false` (or removing the entry) removes the playlist from apps. |
| `playlists[].sha256` | Hex SHA-256 of the file; empty = not checked. |
| `playlists[].epgUrl` | Optional XMLTV guide for this playlist (HTTPS, an XMLTV file — not a playlist). |
| `playlists[].epgUrls` | More guides for this playlist when one does not cover all its channels (newer apps). |

Unknown fields are ignored by the app, so new optional fields can be added without breaking
older versions. Breaking changes require a new `schemaVersion`.

## TV guide (EPG)

The app shows a channel's programmes only when the guide has a channel whose id is **exactly**
the channel's `tvg-id` (case-insensitive). Names are never used: two channels can share a name
("Наука" / "Наука 2.0"), and a wrong match shows another channel's programmes.

Guides of a playlist are tried in order: its `epgUrl`, its `epgUrls`, then the catalog-wide
`epgUrl` and `epgUrls`. Each channel takes its programmes from the first guide that has its
tvg-id, so a second guide only fills the gaps of the first. Playlist headers may list guides too
(`#EXTM3U url-tvg="a.xml.gz,b.xml.gz"`).

Changing a guide: edit `epgUrl`/`epgUrls` **and raise that playlist's `version`** (the file stays
the same). Apps then refresh only the playlist's details, without parsing it again; without the
version bump they keep the old guide.

Checking coverage (downloads the guides, ~30 MB):

```
python3 tools/check_epg.py                       # the manifest's guides
python3 tools/check_epg.py --missing full-avto   # + the tvg-ids no guide covers
python3 tools/check_epg.py --guide https://example.com/epg.xml.gz   # try a candidate guide
```

Current guides (checked 2026-12-10): only `https://iptvx.one/EPG` (free tier, no registration;
updated 2–4 times a day, about 3 days ahead; ~21 MB gzip, Cloudflare, answers `ETag` /
`Last-Modified` requests with 304). It is set only on the playlists it has channels for; an app
downloads a guide once however many playlists name it.

| Playlist | Channels with a guide (exact tvg-id) |
|---|---|
| 55 | 1 of 42 (TLC) |
| full-avto | 14 of 357 |
| ukraine-avto-org-ua | 20 of 221 |
| default-tv, default-additional | none: no public guide has their ids (iptv-epg.org has only Avers, not worth 5 MB) |

Most `tvg-id` values of these playlists come from the providers they were collected from and
exist in no public guide. Instead of changing them (the app keys favourites and history by
`tvg-id`), the catalog pairs channels with guide channels in `epg-mapping.json`.

### epg-mapping.json

```json
{ "version": 1,
  "sources": [ { "url": "https://iptvx.one/EPG",
                 "mappings": { "tet": { "id": "tet-ua", "method": "normalized_id", "confidence": 0.9 } },
                 "names":    { "STB HD": { "id": "stb-ua", "method": "normalized_name", "confidence": 0.75 } },
                 "review":   [ { "channel": "НТК", "reason": "only a foreign version: ntk-kz" } ] } ] }
```

- `mappings` is keyed by the channel's `tvg-id`, `names` by the name of a channel without one
  (compared ignoring case, spaces and punctuation). The value is the guide's channel id, or an
  object with `id`, `method` and `confidence`.
- `method`: `exact` (the tvg-id is a guide id), `normalized_id` (equal without HD, UA and other
  region tags, case and punctuation), `normalized_name` (a channel name equals one of the guide
  channel's names that way), `manual` (checked by a person; never overwritten by the tool).
- HD is picture quality and is ignored. UA marks a Ukrainian channel: the Ukrainian version of a
  channel wins, and a UA channel never takes a foreign one (RU, KZ, PL, EU…). Channels whose
  only match is a foreign version, or that fit several channels, go to `review`; the app
  ignores `review`.
- The app downloads the file next to `manifest.json` with the guide, keeps the last copy for when
  it cannot be reached, and uses only these pairs: it never matches names by itself. A pair
  wins over an exact tvg-id match for the same channel.

Rebuild after changing playlists or guides, review the diff, then commit:

```
python3 tools/build_epg_mapping.py           # writes epg-mapping.json (~21 MB download)
python3 tools/build_epg_mapping.py --check   # only the counts
```

To correct a pair, write the right `id` and set `method` to `manual`: the tool keeps manual
pairs as they are on every run.

Coverage with epg-mapping.json (2026-12-10): 780 channels of `55`, `full-avto` and
`ukraine-avto-org-ua` (24 exact, 113 by tvg-id, 643 by name); 52 left for review.

## Radio sound quality (`stream-hq`)

A station that broadcasts in two qualities lists the standard stream as its URL and the better
one in the `stream-hq` attribute:

```
#EXTINF:-1 tvg-name="Хіт FM" radio="true" stream-hq="https://online.hitfm.ua/HitFM_HD",Хіт FM
https://online.hitfm.ua/HitFM
```

The app plays the high-quality stream on Wi-Fi and the standard one on mobile data (the user can
force either in Settings → Radio). Other players ignore the attribute and play the standard
stream. Check both URLs before adding them (`curl -sI` shows `icy-br`); the app falls back to
the standard stream if the HQ one is refused.

## Content policy

Only list streams that are published by their rights holders for free public access (the
broadcaster's own site/CDN). Do not add restreams of paid or geo-restricted channels, and never
add DRM-protected content. Channels are matched to favorites by `tvg-id`; keep it stable.

Current TV entries come from the community [iptv-org](https://github.com/iptv-org/iptv) index,
filtered to streams hosted by the broadcasters; radio entries are official station streams listed
in the [Radio Browser](https://www.radio-browser.info/) directory. Streams can go offline at any
time — the app handles unavailable channels individually.
