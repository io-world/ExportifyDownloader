# Playlist Downloader (yt-dlp)

Download Spotify playlists as MP3s from YouTube Music, all from a web app on your PC. Playlists come from https://exportify.app/ as CSV files, and everything known about them is kept in a library database with automatic backups.

**Using the app?** Read [USER_GUIDE.md](USER_GUIDE.md). It's also in the app under **Guide**.

## Getting Started

1. Install Python 3.13, then create the virtual environment and install the packages:
   ```bash
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
2. Install [FFmpeg](https://www.gyan.dev/ffmpeg/builds/) and add its `bin` folder to PATH, or choose the folder later in Settings.
3. Install Node.js 22.22 or newer. It's needed once, to build the app.
4. Optional: copy `.env.example` to `.env` and add `ANTHROPIC_API_KEY` to use the **Search again with AI** button.
5. Double-click `start_app.bat`. The first start downloads the library's database server and builds the app, then opens http://127.0.0.1:8765. Close the window to stop the app, along with any download it started.

## Features

- Keeps playlists, song history and MP3 locations in a PostgreSQL database on this PC, so updating a playlist never loses song history.
- Searches **YouTube Music only**, with SpotDL-style weighted matching (length closeness plus title and artist overlap, not hard rejects).
- Downloads MP3s at 320 kbps. **Find matches** saves matches without downloading, so you can check them first.
- Copies a song already downloaded for one playlist into the next instead of downloading it again. An MP3 already in a folder is never overwritten, except by a forced redownload of that song.
- Writes tags from the Exportify file (title, artist, album, date, ISRC), plus the song's IDs and YouTube link, and embeds cover art.
- Organises playlists in folders that match the folders on disk, and keeps a copy of every Exportify file.
- Finds MP3s that were moved or renamed by reading the song ID inside them, and refreshes tags without downloading.
- Pauses and rate limits tuned for YouTube Music, and stops early when YouTube starts limiting, so it can carry on later.

## The App

- **Playlists**: everything in the library, grouped by folder. Add or update playlists by dropping Exportify CSVs or its Export All zip. You see what changed before anything is saved, and the library is backed up first. Open a playlist to search, filter and play its songs, move it to another folder, download it, retry its failed songs or refresh its tags. Each playlist has its own address, such as `/dj_set/2_house_bass`.
- **Needs attention**: unmatched and failed songs. Choose a match, paste a link, retry, or search again with or without AI. **Files to review** lists MP3s on disk that look like a song without one.
- **Downloads**: the running job, the queue, the live log and Stop. Logs are saved in `run_logs/app_*.txt`, and deleted after **Keep logs for (days)** (30 by default) by a daily cleanup, which also clears empty folders left in `playlists/_downloading`.
- **Schedules**: run a job (Download, Find matches, Retry failed songs, Search again, Refresh tags) for chosen playlists or all of them, every few hours, daily or weekly. Schedules run while the app is open; missed runs are skipped. They're saved in `schedules.json` (not in Git).
- **Exportify files**: a copy of every file you add, saved in `playlists/_exportify` in the same folders as your music.
- **Settings**: edits `downloader.config.json`, backs up and restores the library, finds moved files and exports every playlist to CSV.
- **Guide**: the user guide.

Downloads, matching and tag refreshes run one at a time, each in its own process. Songs can be changed while a download runs; if both change the same song, your change is kept. Importing, moving, scanning and restoring wait until no job is running.

## The Library

The app has its own PostgreSQL 18 server. `start_app.bat` downloads it once (390 MB, no admin rights needed). It only accepts connections from this PC, starts when the app needs it, and then stays running in the background.

Everything is in `%LOCALAPPDATA%\ExportifyDownloader`: the programs in `pgsql`, the data in `pgdata`, and the port and password in `server.json`. It sits outside OneDrive because syncing a database while it's in use can damage it. Set the `EXPORTIFY_DATA_DIR` environment variable to keep the data somewhere else.

```bash
python -m exportify_downloader.core.postgres info   # connection details for tools such as pgAdmin
python -m exportify_downloader.core.postgres stop   # stop the server; it starts again when needed
```

| Table | What it holds |
|---|---|
| `playlists` | Name, folder and MP3 folder |
| `tracks` | One row per song: YouTube link, status, last error. Shared by every playlist the song is in |
| `playlist_tracks` | Which songs are in a playlist, their Exportify columns, and which MP3 each one uses |
| `files` | MP3 locations, relative to this project |
| `imports` | An exact copy of every Exportify file |

**Backups** are saved in `backups/` (not in Git): one each day the app runs, and one before every import, move, restore and file search. They are normal `pg_dump` files, and each one is test-restored when it's made. The newest 30 daily backups and 20 others are kept. Restore one in Settings. If the database is missing or damaged, the app opens a restore screen. It never starts an empty library on its own.

## Statuses

`download_status` values, with the label the app shows in brackets:

- **downloaded** (Downloaded): the MP3 is on disk. Skipped on later downloads unless a forced redownload is on.
- **resolved** (Ready to download): a YouTube Music match was saved, but not downloaded yet.
- **unresolved** (No match found): no result was close enough. Searched again on the next download.
- **error** (Failed): something went wrong with this song, for example the video is unavailable. Skipped until you choose a match, press Try again, or press Retry failed songs. Problems with tags or cover art after a download are only logged; the song stays downloaded.
- **retry** (Will retry): YouTube was limiting requests, or the network failed. Tried again automatically on the next download.

`artwork_status` is `embedded`, `failed`, or empty when no artwork was found or tried yet.

`row_key` identifies each song in a playlist: `sp:<spotify_track_id>`, or `fp:<hash>` when the file has no Spotify ID, with `#2`, `#3` and so on for duplicates.

## Settings File

`downloader.config.json` holds the settings the Settings page edits. The values in Git are the defaults: `Limit 0`, `DurationTolerance 10`, `SearchResults 6`, `SleepRequests 1.1`, `LimitRate 4M`, `ThrottledRate 50K`, `SleepInterval 10`, `MaxSleepInterval 35`, `IdOrder priority`, `KeepLogsDays 30` (used when missing from the file). The user guide explains each one.

`music youtube cookies.txt` in the project folder is used automatically when no other cookie source is set.

## Tags and Artwork

- Tags are written with ffmpeg, at both container and stream level for Windows. `track` is the song's number in its playlist. Extra tags: `row_id`, `row_key`, `spotify_track_id`, `youtube_url` and a combined `comment`.
- Cover art comes from an image next to the MP3 (`.jpg`, `.png`, `.webp`) when there is one, or else from the best YouTube thumbnail. It's best effort and never stops a download.
- **Refresh tags** on a playlist rewrites the tags and fills in missing cover art for its MP3s, without downloading.

## Project Files

- `start_app.bat`: starts the app, installing what it needs on the first run.
- `frontend/`: the React app. After changing anything here, run `npm run build` in this folder.
- `exportify_downloader/web/`: the app's local server, its jobs and import logic.
- `exportify_downloader/core/`: the downloader, library database, PostgreSQL server, backups, file scan, matcher, tags and yt-dlp logic.
- `exportify_downloader/launcher/`: settings loading, and the download runner the app's jobs start.
- `exportify_downloader/scripts/`: the matching (`ai_track_resolver.py`) and Refresh tags (`refresh_tags.py`) jobs.
- `USER_GUIDE.md`: the user guide, also shown in the app.
- `downloader.config.json`: the settings.

For live reload while working on the front end, run `python -m exportify_downloader.web.app --dev --no-browser` and, in `frontend/`, `npm run dev`.

## Troubleshooting

- **YouTube returns HTTP 403, or asks you to sign in:** set a cookie source in Settings → Advanced.
- **Many songs say Will retry:** YouTube is limiting you. A download stops early when this happens, or after 3 network errors in a row, so the rest isn't flooded with the same error. Wait, then download again; those songs are tried again on their own. If it keeps happening, raise **Pause between requests** (for example 1.5 to 3) in Settings → Advanced.
- **Titles look blank in Windows Explorer:** use Refresh tags on the playlist, then refresh Explorer.
- **Songs say File missing after you moved or renamed files:** use **Find moved files** in Settings.
