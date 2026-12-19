# Maintenance Guide

Operational commands and recovery steps for this downloader project.

Playlists are exported from https://exportify.app/ and added in the web app. See "The Library" in the README for where data and backups are kept.

## 0) Config Defaults

Use `downloader.config.json` for default values (tolerance, search results, sleep delay, cookies, etc.).

- CLI arguments override config values.
- Use `--config-path` to load a different config file.
- `Limit` controls how many rows are processed in one run. `0` means all rows.
- `DownloadEnabled` controls whether a run resolves only or resolves and downloads.
- Current shipped defaults include `Limit: 0`, `DownloadEnabled: true`, `SleepRequests: 1.1`, and `IdOrder: priority`.

Example:

```bash
python main.py --config-path ./downloader.config.json
```

## 1) Normal Run

```bash
python main.py --playlist "3_dnb_dance_floor"
```

Live console feedback now shows each row as it moves through `checking`, `resolved`, `using saved resolution`, `downloading`, `downloaded`, `skip`, `unresolved`, or `error`.

Resolve-only pass without downloading audio:

```bash
python main.py --playlist "3_dnb_dance_floor" --resolve-only
```

Equivalent config-driven flow:

```json
"DownloadEnabled": false
```

## 2) Retry Problem Rows

Retry unresolved and error rows with cookies:

```bash
python main.py --playlist "3_dnb_dance_floor" --cookies-from-browser edge
```

Rows marked with `download_status=retry` do not need any cleanup. Rerun later and the downloader will automatically attempt those rows again.

Force retry of all downloaded rows:

```bash
python main.py --playlist "3_dnb_dance_floor" --force-redownload
```

## 3) Full Retag-Only Pass

If audio files exist and you only want metadata updates:

```bash
python -m exportify_downloader.scripts.reconcile_metadata "3_dnb_dance_floor"
```

## 4) Find Moved Files

After moving or renaming MP3s or folders, use **Find moved files** in Settings, or:

```powershell
.\.venv\Scripts\python.exe -m exportify_downloader.scripts.reconcile
```

It reads the song ID inside each MP3. A file is reconnected only when its recorded location is empty and exactly one file fits. Other likely matches go to **Files to review** in the app.

Report what's missing, then download it, including tracks that failed before:

```powershell
.\.venv\Scripts\python.exe .\tools\playlist_download_report.py
.\.venv\Scripts\python.exe .\tools\download_missing_tracks.py
```

## 5) Health Checks

Python syntax check:

```powershell
.\.venv\Scripts\python.exe -m py_compile .\main.py .\exportify_downloader\launcher\main.py .\exportify_downloader\core\downloader.py .\exportify_downloader\scripts\reconcile.py .\exportify_downloader\scripts\reconcile_metadata.py
```

Inspect tag values:

```powershell
ffprobe -v error -show_entries format_tags=title,artist,album,track,row_id,spotify_track_id,comment -of default=noprint_wrappers=1:nokey=0 ".\playlists\3_dnb_dance_floor\<file>.m4a"
```

## 6) Common Issues

- HTTP 403 on YouTube: pass `--cookies-from-browser`.
- Repeated `This content isn't available, try again later` errors: stop the run and retry later or increase `--sleep-requests`.
- Blank title in Windows: ensure file was retagged and refresh Explorer cache.
- Tracks shown as "File missing": see "Find Moved Files" above.
- Library missing or damaged: open the app and restore a backup. Close every downloader window first. A damaged database is kept, either as `damaged_<time>` on the server or as `pgdata_damaged_<time>` in the data folder.
- "The library database won't start": see `%LOCALAPPDATA%\ExportifyDownloader\server.log`.
