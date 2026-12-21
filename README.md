# Playlist Downloader (yt-dlp)

Download Spotify playlists with yt-dlp. Playlists come from https://exportify.app/ as CSV files, and everything known about them is kept in a library database with automatic backups.

## Current Features

- Keeps playlists, song history and MP3 locations in a PostgreSQL database on this PC, so replacing a playlist never touches song history.
- Copies a song already downloaded for one playlist into the next instead of downloading it again. An MP3 already in a folder is never overwritten, except by a forced redownload of that same song.
- Searches **YouTube Music only** using yt-dlp for better relevance.
- Can run in resolve-only mode, saving YouTube Music matches without downloading audio.
- Uses SpotDL-style weighted matching (duration proximity + title/artist overlap scoring instead of hard rejects).
- Extracts audio and requests MP3 at 320 kbps during download.
- Embeds metadata into output files from the Exportify fields (title, artist, album, date, ISRC), plus row ID, row key, Spotify track ID and YouTube link.
- Automatically embeds cover artwork from a local sidecar image when one exists, or fetches the best YouTube thumbnail URL and embeds it directly when needed.
- Can reuse saved `resolved` rows and download them later without repeating YouTube Music search.
- By default, rows with tracking data are skipped unless a mode explicitly continues from `resolved` or force-redownload is used.
- Streams live row-by-row console logs so you can see what track is being checked, downloaded, skipped, or failing.
- Finds MP3s that were moved or renamed by reading the song ID inside them, and can refresh tags without downloading.
- Supports processing order by the song's number in the playlist using `--id-order` (`priority`, `ascending`, `descending`, or default playlist order).
- Configurable yt-dlp throttling profile (rate limiting, sleep intervals) tuned by default for YouTube Music compliance.

## The Library

The app has its own PostgreSQL 18 server. `start_app.bat` downloads it once (390 MB, no admin rights needed). It only accepts connections from this PC, starts when the app or downloader needs it, and then stays running in the background.

Everything is in `%LOCALAPPDATA%\ExportifyDownloader`: the programs in `pgsql`, the data in `pgdata`, and the port and password in `server.json`. It sits outside OneDrive because syncing a database while it's in use can damage it. Set the `EXPORTIFY_DATA_DIR` environment variable to keep the data somewhere else.

```bash
python -m exportify_downloader.core.postgres info   # connection details for tools such as pgAdmin
python -m exportify_downloader.core.postgres stop   # stop the server; it starts again when needed
```

| Table | What it holds |
|---|---|
| `playlists` | Name, group and MP3 folder |
| `tracks` | One row per song: YouTube link, status, last error. Shared by every playlist the song is in |
| `playlist_tracks` | Which songs are in a playlist, their Exportify columns, and which MP3 each one uses |
| `files` | MP3 locations, relative to this project |
| `imports` | An exact copy of every Exportify file |

**Backups** are saved in `backups/` (not in Git): one each day the app or downloader runs, and one before every import, restore and file search. They are normal `pg_dump` files, and each one is test-restored when it's made. The newest 30 daily backups and 20 others are kept. Restore one in Settings. If the database is missing or damaged, the app opens a restore screen. It never starts an empty library on its own.

**Coming from the older CSV version?** Close the app and run:

```bash
python -m exportify_downloader.core.postgres setup
python -m exportify_downloader.scripts.migrate_to_db --dry-run
python -m exportify_downloader.scripts.migrate_to_db
```

The first command installs PostgreSQL if needed. The second only reports. The third builds the database, checks it against every CSV row, and then moves the CSVs to `playlists/_csv_archive_<timestamp>/`. MP3s aren't changed.

## Statuses

`download_status` values:

- **resolved**: A YouTube Music match was chosen and saved, but download is disabled or not yet run.
- **downloaded**: File successfully downloaded and exists on disk. Row is complete. Skipped on subsequent runs (unless `--force-redownload` is used).
- **unresolved**: No safe candidate match found within duration tolerance. Searched again on the next run.
- **error**: Search or download failed for a reason specific to the track (for example the video is unavailable). Row is skipped on later runs and left for manual review. Tagging/artwork failures after a successful download are only logged as warnings; the row stays `downloaded`.
- **retry**: The row hit a YouTube rate limit (e.g., HTTP 429) or a network/server failure (connection refused, DNS failure, timeout, HTTP 5xx). Retried automatically on a later rerun. Older `error` rows whose message matches one of these are converted to `retry` on the next run.
- **skipped**: Runtime-only counter for rows already marked as downloaded or complete (not stored).

`artwork_status` values:

- **embedded**: Artwork was successfully embedded, either from a local sidecar image or a fetched thumbnail URL.
- **failed**: Artwork embedding was attempted and failed (see the run log).
- *(empty)*: No matching image file was found, or artwork embedding has not yet been attempted for this row.

`row_key` is an explicit identity key per row:

- `sp:<spotify_track_id>` when Track URI includes a Spotify track ID.
- `fp:<hash>` fallback when Track URI is missing.
- `#2`, `#3`, and so on for duplicate rows with the same base identity.

## Web App

Double-click `start_app.bat`. It starts a small server on this PC only and opens http://127.0.0.1:8765 in your browser. Close the window to stop it, along with any download it started.

For a step-by-step guide to every page and setting, see [USER_GUIDE.md](USER_GUIDE.md), also shown in the app under **Guide**. The app shows that file as it is, so edit it there and run `npm run build` in `frontend/` to update the app.

- **Playlists**: everything in the library, grouped by folder. Open one to search, filter and play its tracks.
- **Folders**: open a playlist and use **Folder** to move it to another folder or a new one; **Rename** on a folder renames it. Both move the MP3 folders in `playlists/` too, so the app and Explorer always match. A folder exists while it has a playlist in it. Not possible while a download runs.
- **Add playlists** (on the Playlists page): choose or drop Exportify CSVs, or its Export All zip. You see what's new and what was removed before anything is saved, and the library is backed up first. Songs no longer in a playlist keep their history and MP3, are labelled, and aren't downloaded.
- **Exportify files**: a copy of every file you add, newest first, with Download and Show in folder. The copies are saved in `playlists/_exportify`, in the same folders as your music, and follow a playlist when you move it. The library keeps the real copy, so a missing one is written again when the app starts.
- **Needs attention**: unmatched and failed tracks. Pick a match, try again, or run the resolver with or without AI. **Files to review** lists MP3s on disk that look like a song without one: play it, then use or ignore it.
- **Downloads**: current job, queue, live log and Stop. Logs are saved in `run_logs/app_*.txt`.
- **Settings**: edits `downloader.config.json`. Also backs up and restores the library, finds moved files, and exports every playlist to CSV.

Tracks can be changed while a download runs, including one started with `run.bat`. If both change the same track, your change is kept. Importing, scanning and restoring wait until the app's own jobs finish, and a restore also waits for `run.bat`.

The first start builds the front end and needs Node.js 22.22 or newer. After changing anything in `frontend/`, run `npm run build` there. For live reload, run `python -m exportify_downloader.web.app --dev --no-browser` and, in `frontend/`, `npm run dev`.

## Run

Add playlists in the app first. Then `tools\run.bat`, or this command from the project folder, downloads the playlist named by `Playlist` in `downloader.config.json`, or all of them if it's empty:

```bash
python main.py
```

## Command-Line Tools

Everything you need day to day is in the app. A few extra jobs, such as a completion report, refreshing tags, or checking the BPM of a folder, are only available from the command line. They are grouped in `tools/`:

- `tools/library/`: tools that read or change the library.
- `tools/files/`: tools for any MP3 or folder. They don't use the library.

[`tools/TOOLS.md`](tools/TOOLS.md) lists each one and says whether the app already does it.

## Config File

Defaults are loaded from `downloader.config.json`.

- Edit `downloader.config.json` to keep your preferred settings in one place.
- CLI flags always override config values.
- You can point to another config with `--config-path`.
- `Playlist` is the playlist `python main.py` and `run.bat` use. Empty means all of them. It's only set here, not in the app; moving or renaming that playlist's folder in the app keeps it pointing at the right playlist.
- `Limit` is the maximum number of rows to process in one run. `0` means no limit.
- `DownloadEnabled` controls whether rows stop after resolution or continue into audio download.
- `SleepRequests` is the yt-dlp delay between requests. The current config default is `1.1`.

Example:

```bash
python main.py --config-path ./downloader.config.json
```

Common options:

```bash
python main.py --all --duration-tolerance 12 --search-results 8
python main.py --playlist "3_dnb_dance_floor" --resolve-only
python main.py --playlist "DJ Set/3_dnb_dance_floor" --playlist "trap (wandy)" --limit 5
python main.py --all --retry-errors
python main.py --playlist "3_dnb_dance_floor" --force-redownload
python main.py --all --cookies-from-browser edge
python main.py --all --cookies-file "./music youtube cookies.txt"
```

Default config currently ships with:

- `Limit: 0`
- `DownloadEnabled: true`
- `SleepRequests: 1.1`
- `LimitRate: 4M`
- `ThrottledRate: 50K`
- `SleepInterval: 10`
- `MaxSleepInterval: 35`
- `IdOrder: priority` (untouched rows first, retry rows last)

## Metadata Behavior

- Title, artist, album, track, and other tags are written back to audio files using ffmpeg. ffmpeg and ffprobe must be on PATH, or set `FfmpegPath` in `downloader.config.json` to their folder; the downloader checks for them at startup.
- Cover artwork is embedded from sidecar image files (`.jpg`, `.png`, `.webp`) when they already exist next to the audio file. If no sidecar is present, the downloader fetches the best thumbnail URL from YouTube metadata and embeds it directly with ffmpeg. Embedding is best-effort and non-blocking.
- Metadata `track` is set to the song's number in its playlist.
- Additional tags include `row_id`, `row_key`, `spotify_track_id`, `youtube_url`, and combined `comment`.
- For Windows compatibility, tags are written at both container and stream metadata levels.
- `tools/library/refresh_tags.py` can backfill artwork for existing files using local sidecar thumbnails or by refetching the best thumbnail URL from each row's `youtube_url`.

## Project Files

- `main.py`: Root launcher wrapper.
- `tools/library/`: Command-line tools that use the library: report, download missing, find moved files, refresh tags, AI resolver. See `tools/TOOLS.md`.
- `tools/files/`: Utilities for any MP3 or folder: check tags, download one URL, find new tracks, BPM analysis.
- `exportify_downloader/scripts/migrate_to_db.py`: One-time move from the old CSV files.
- `exportify_downloader/launcher/`: Packaged launcher config, runner, and main orchestration.
- `exportify_downloader/core/`: Packaged downloader, library database, PostgreSQL server, backups, file scan, matcher, metadata, yt-dlp, and utility logic.
- `exportify_downloader/scripts/`: Packaged maintenance script implementations.
- `exportify_downloader/web/`: Local server for the web app.
- `frontend/`: React front end.
- `start_app.bat`: Starts the web app.
- `downloader.config.json`: Default tuning values used by the Python launcher.
- `music youtube cookies.txt`: Optional cookies file used automatically when present.

## Troubleshooting Notes

- If YouTube returns HTTP 403, run with `--cookies-from-browser edge` (or your browser).
- If you see rate-limit behavior, increase `--sleep-requests` (for example 1.5 to 3.0).
- If you see repeated `try again later` or session rate-limit errors, the downloader now marks the row with `download_status=retry`, then stops early so the rest of the run is not flooded with the same transient error. It also stops after 3 network errors in a row.
- A run that stops early exits with code 75; when running several playlists the launcher then stops instead of starting the next playlist.
- Rerun later and those `retry` rows will be attempted again automatically on their own.
- If some titles appear blank in Windows Explorer, retag files and refresh Explorer metadata cache.
- If tracks show as "File missing" after you moved or renamed files, use **Find moved files** in Settings.

See also:

- `docs/METADATA_TAGGING.md`
- `docs/MAINTENANCE.md`

Additional engineering notes live in `docs/IMPLEMENTATION.md`.
