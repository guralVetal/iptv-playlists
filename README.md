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
tools/update_manifest.py  maintainer helper: checksums + version bumps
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
| `epgUrl` | Optional default XMLTV guide for all playlists. |
| `playlists[].id` | Stable unique id. Never reuse an id for different content. |
| `playlists[].name` | Display name. |
| `playlists[].type` | `TV`, `RADIO` or `MIXED` (MIXED = the app classifies each entry). |
| `playlists[].url` | HTTPS URL of the playlist file. |
| `playlists[].version` | Increase to make apps download the playlist again. |
| `playlists[].enabled` | `false` (or removing the entry) removes the playlist from apps. |
| `playlists[].sha256` | Hex SHA-256 of the file; empty = not checked. |
| `playlists[].epgUrl` | Optional XMLTV guide for this playlist. |

Unknown fields are ignored by the app, so new optional fields can be added without breaking
older versions. Breaking changes require a new `schemaVersion`.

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
