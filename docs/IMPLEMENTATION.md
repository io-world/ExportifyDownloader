# Implementation Guide

This document is for another engineer taking over or extending this project.
It focuses on how the downloader actually works, where state lives, what can be changed safely, and what operational behaviors matter in practice.

## Project Goal

The project downloads audio tracks for Spotify playlists exported with https://exportify.app/.

The main design choice is:

- an Exportify CSV only says which songs are in a playlist; a PostgreSQL library holds everything else

Importing a CSV can add songs, or mark them as no longer in the playlist. It never changes a song's link, status or file.

## Main Files

- `main.py`: thin root wrapper that calls the packaged launcher
- `exportify_downloader/core/library_db.py`: the library database: schema, rows, imports, paths, locks
- `exportify_downloader/core/postgres.py`: installs, starts and stops the app's own PostgreSQL server
- `exportify_downloader/core/backup.py`: backups and restore
- `exportify_downloader/core/file_scan.py`: moved-file scan and the review list
- `exportify_downloader/launcher/main.py`: packaged launcher that loads config, resolves cookies, and runs one or more playlists
- `exportify_downloader/core/downloader.py`: packaged core downloader, matcher coordinator, and metadata writer
- `exportify_downloader/scripts/reconcile.py`: command-line version of the moved-file scan
- `exportify_downloader/scripts/reconcile_metadata.py`: packaged metadata-only maintenance utility for existing local files
- `tools/library/`: command-line tools that use the library (resolver, report, download missing, find moved files, refresh tags); thin wrappers around `exportify_downloader/scripts/`
- `tools/files/`: utilities for any MP3 or folder that do not use the library (`check_tags.py`, `download_youtube_music_url.py`, `find_new_tracks.py`, `bpm_analysis.py`)
- `downloader.config.json`: default settings for the Python launcher
- `README.md`: user-facing overview and basic usage
- `docs/MAINTENANCE.md`: operational recipes and recovery steps
- `docs/METADATA_TAGGING.md`: metadata-writing behavior and troubleshooting

## Execution Model

There are two layers:

1. `main.py` is the entrypoint for normal use.
2. `exportify_downloader/core/downloader.py` performs the actual work.

### Launcher Responsibilities

The launcher exists to keep orchestration separate from core download/matching logic.

It is responsible for:

- loading defaults from `downloader.config.json`
- allowing CLI arguments to override config values
- resolving relative paths for config and cookie files
- automatically using `music youtube cookies.txt` when present and no explicit cookie option is passed
- making the daily backup
- running the chosen playlists, or all of them
- printing batch-level progress such as `[1/3] Starting: DJ Set/2_house_bass`
- forcing unbuffered Python output with `python -u` so row-by-row logs appear live

The launcher should stay thin. Business logic belongs in Python, not the orchestration layer.

### Python Downloader Responsibilities

`exportify_downloader/core/downloader.py` is the actual application.

It is responsible for:

- re-reading each row just before working on it, so edits made in the app are respected
- copying a song from another playlist when it's already downloaded there
- deciding whether a row should be skipped
- searching YouTube through the `yt_dlp` Python API
- saving chosen YouTube matches before download
- scoring candidate matches using project heuristics
- optionally downloading audio with the `yt_dlp` Python API when downloads are enabled
- locating the final saved file on disk
- writing metadata to the downloaded file via `ffmpeg`
- saving status and result fields after each row
- printing row-by-row live logs

## State Model

The tables are described in `core/library_db.py` and the README. What matters when changing code:

- `tracks` is shared. A link, status or error saved for one playlist applies to the song everywhere.
- "Downloaded" belongs to a playlist entry (`playlist_tracks.downloaded` and `file_id`), because each playlist has its own MP3.
- `load_rows()` and `load_row()` return a dict of strings with the Exportify columns plus `id`, `row_key`, `download_status`, `artwork_status`, `youtube_url`, `selected_title`, `selected_duration_s`, `duration_delta_s`, `output_file`, `attempted_at`, `error_message` and `in_playlist`. Keys starting with `_` are database ids.
- `save_row()` saves only the tracking columns, and raises `RowChanged` if the song was saved by something else since the row was read.
- `row_key` is `sp:<spotify id>`, or `fp:<hash>` without one, plus `#2`, `#3` for repeats in one playlist. Songs are matched on the part before `#`.
- Writers take turns through an advisory lock in `LibraryDB.write()`.
- Any program may start the server; `start.lock` makes simultaneous starts wait for each other.
- Jobs hold a shared `library_lock`; a restore needs the exclusive one.
- A missing or damaged database raises `LibraryProblem`. Nothing creates an empty library except the button on the restore screen.

## Row Processing Flow

For each row, the downloader roughly does this:

1. Check whether the row should be skipped, or can use or copy an MP3 the library already has.
2. Validate that track, primary artist, and duration are present.
3. Reuse a saved resolution when the row is already `resolved`.
4. Otherwise, build a YouTube Music search URL: `https://music.youtube.com/search?q=<artist+track>`.
5. Use `yt_dlp` to extract candidates from YouTube Music search results.
6. Score candidates using weighted overlap: duration penalty + title/artist token overlap + version/noise keyword penalties.
7. Select the lowest-scored candidate (best match).
8. Save the chosen candidate and mark the row `resolved`.
9. If downloads are enabled, download the chosen candidate as audio with yt-dlp rate limiting applied.
10. The file is finished in `playlists/_downloading/` and then moved into the playlist folder, under a free name such as `Song (2).mp3` if the name is taken. If no file is found, the row is marked `error`.
11. Save the `downloaded` result and file location before tagging, so a tagging failure can't orphan the file.
12. Write metadata tags with `ffmpeg` (existing cover art is preserved).
13. Look for a sidecar image file (`.jpg`, `.png`, `.webp`) alongside the audio file and embed it as APIC cover art. If no sidecar exists, embed the best thumbnail URL from the same yt-dlp request that downloaded the audio (no extra YouTube request).
14. Set `artwork_status` to `embedded` or `failed`. Tagging and artwork failures are logged as warnings only.

Already-downloaded rows are skipped entirely; use `reconcile_metadata` to retag or backfill artwork for existing files.

If search or download fails, the row is marked `retry` for rate limits and network/server failures, or `error` (with a shortened `error_message`) for track-specific failures. The run stops early (exit code 75) on a rate limit or after 3 network errors in a row.

## Matching Heuristics

The matcher balances **weighted overlap** over hard rejects, inspired by spotDL.

It factors in:

- expected duration in seconds (duration mismatch penalty: 35x weight)
- a configurable duration tolerance
- normalized token overlap between track title and candidate title (title weight: 280x)
- normalized token overlap between artist name and candidate title/uploader (artist weight: 180x)
- soft penalties for noisy keywords such as `lyrics`, `nightcore`, `bass boosted`, `sped up` (penalty: 90 per keyword)
- soft penalties for version mismatches (penalty: 45 per mismatch)
- minimum thresholds to prevent absurd matches (title overlap >= 30%, artist overlap >= 20%)

The current direction is: use weighted scoring to reduce false positives while still resolving more tracks than a purely strict approach.

If you change scoring, preserve that bias unless the project goal changes.

## Download Output Model

Each playlist has its own folder and its own copy of every song. The folder is `playlists.directory` in the database, normally `playlists/<group>/<name>`. If the folder is moved, the scan updates it.

The downloader builds a stable base name from:

- first artist
- track name

Characters invalid for Windows filenames are normalized.

Two entries in one playlist with the same artist and title share a file when their lengths are within 3 seconds.

## Metadata Model

After download, metadata is written with `ffmpeg`.

Notable tag behavior:

- `title`, `artist`, `album`, `album_artist`, `date`, `disc`, `isrc` come from Exportify columns when present
- `track` is intentionally set to the song's number in its playlist (`row_id`)
- `spotify_track_id` is extracted from `Track URI`
- `row_id` is also written
- `comment` combines row and Spotify IDs

For Windows compatibility, metadata is written both:

- at container level
- at audio stream level for selected keys

## Moved-File Scan

`core/file_scan.py` compares the audio on disk with the library.

- A file is reconnected automatically only when the song is marked downloaded, its recorded location is empty, and exactly one unconnected file fits by the ID in its tags (or by name, if it has none).
- A file that fits a song without an MP3 goes to the review list. The user decides in the app.
- Leftovers such as `.tagtmp.mp3` and folders starting with `_` are skipped. No audio file is moved or changed.

## Configuration Model

The config file currently includes:

- `Playlist`
- `DurationTolerance`
- `SearchResults`
- `DownloadEnabled`
- `ForceRedownload`
- `Limit`
- `SleepRequests`
- `IdOrder`
- `CookiesFromBrowser`
- `CookiesFile`
- `FfmpegPath`

Current meaning of the most important runtime settings:

- `Limit`: maximum number of rows to process in one run; `0` means no limit
- `SleepRequests`: delay between yt-dlp requests; current config default is `1.1`
- `SearchResults`: how many YouTube candidates are inspected for matching
- `DownloadEnabled`: whether the run stops after resolution or continues into download
- `DurationTolerance`: maximum allowed duration mismatch in seconds
- `IdOrder`: row processing order by `row_id` or priority bucket
- `FfmpegPath`: optional folder containing `ffmpeg` and `ffprobe`; empty means use PATH. Downloads stop at startup with a clear error if either tool can't be found

CLI arguments override config values.

`DownloadEnabled` is the main workflow switch:

- `true`: resolve candidates and continue into download
- `false`: save matches and stop before download

## Logging Model

There are two levels of logs.

### Launcher-Level Logs

The launcher prints:

- which playlist started
- active settings for the run
- whether the playlist completed or failed at process level
- batch summary counts when running several playlists

### Row-Level Logs

The Python script prints live logs such as:

- `[12] checking: Artist - Track`
- `[12] resolved: Artist - Track <- Candidate Title`
- `[12] using saved resolution: Artist - Track <- Candidate Title`
- `[12] downloading: Artist - Track <- Candidate Title`
- `[12] downloaded: Artist - Track`
- `[12] skip: already downloaded`
- `[12] unresolved: Artist - Track`
- `[12] error: Artist - Track :: shortened message`

This live feedback is important operationally. If you refactor logging, keep it immediate and readable.

## Known Operational Realities

These are not theoretical edge cases. They happen in normal use.

- YouTube rate limiting is common; the config includes a tuned throttling profile (`--limit-rate 4M --throttled-rate 50K --sleep-interval 10 --max-sleep-interval 35`) designed for YouTube Music compliance.
- `This content isn't available, try again later` can repeat across many rows during a bad session.
- cookies materially improve success rates for age-restricted or protected videos.
- metadata may appear missing in Windows Explorer until tags are rewritten and the cache refreshes.
- path mismatches can happen between similar output folders and are recoverable with the moved-file scan.
- id ordering can help you process rows in playlist order (via `--id-order ascending/descending`) or prioritize untouched rows ahead of `retry` rows (via `--id-order priority`).

Practical operator rules:

- if repeated rate-limit errors appear across multiple rows, stop the run and retry later; use `--id-order priority` to resume with untouched rows first or `--id-order ascending` to continue in playlist order.
- the YouTube Music-only search strategy means your candidate pool is narrower but higher quality than generic YouTube.

## Safe Change Areas

These are usually safe to change with low arc (tuning profile, track order, limits)
- launcher log formatting in `exportify_downloader/launcher/main.py`
- Python log wording in `exportify_downloader/core/downloader.py`
- scoring weights and token overlap thresholds in the matcher
- matching rules in `exportify_downloader/core/file_scan.py`
- yt-dlp command flags and rate-limit tuning parameters
- scoring weights and keyword lists in the matcher
- documentation files

## Risky Change Areas

These need more care because they affect persistence or operational correctness:

- changing the database schema (raise `SCHEMA_VERSION` and add an upgrade step)
- saving a row without its revision check, which is what protects edits made in the app
- changing skip logic for `download_status=downloaded`
- changing filename normalization in `stable_base_name()`
- changing how file paths are stored (relative to the project)
- changing metadata-writing semantics, especially `track`, `row_id`, and `spotify_track_id`
- moving business rules from `exportify_downloader/core/downloader.py` into `exportify_downloader/launcher/main.py`

If you touch any of those, validate on a copy of the project with `EXPORTIFY_DATA_DIR` pointing at a separate folder, so it gets its own server.

## Recommended Workflow For Another Engineer

When implementing new behavior, use this order:

1. update Python logic first
2. keep `main.py` as a thin launcher wrapper
3. run a one-row test with `--limit 1`
4. check the track in the app
5. inspect the saved audio file if the change affects download or tags
6. only then try a broader batch run

Good validation commands:

```bash
python -m py_compile main.py exportify_downloader/launcher/main.py exportify_downloader/core/downloader.py exportify_downloader/scripts/reconcile.py
python main.py --playlist "3_dnb_dance_floor" --limit 1
python -m exportify_downloader.scripts.reconcile
```

## Extension Ideas

Reasonable future improvements:

- better structured error classification instead of plain strings
- a dry-run mode that shows candidate choices without downloading
- a second matching fallback strategy for unresolved rows
- more precise process exit codes when rows fail but the script completes

## Handoff Summary

If you only remember five things about this codebase, remember these:

1. the library database is the source of truth; Exportify CSVs are only input
2. `main.py` is the wrapper entrypoint, `exportify_downloader/launcher/main.py` is orchestration, and `exportify_downloader/core/downloader.py` is business logic
3. a song's link and status are shared by all playlists; its MP3 belongs to one playlist
4. YouTube rate limiting is the main operational constraint
5. the moved-file scan is the repair tool when the library and the disk drift apart
