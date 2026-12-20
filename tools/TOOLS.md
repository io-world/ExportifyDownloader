# Command-Line Tools

Use the app (`start_app.bat`) for everyday work: adding playlists, downloading, fixing matches and finding moved files. The tools here are for things the app doesn't do, or for running a job from the command line.

Run them from the project folder with the project's Python, for example `.\.venv\Scripts\python.exe tools\library\playlist_download_report.py`.

| Tool | What it does | In the app? |
|---|---|---|
| `python main.py` or `tools\run.bat` | Download the playlist chosen in the settings, or all of them | Yes: **Downloads** |
| `library/ai_track_resolver.py` | Find matches for tracks the downloader couldn't match | Yes: **Needs attention** |
| `library/find_moved_files.py` | Reconnect MP3s that were moved or renamed | Yes: **Settings**, Find moved files |
| `library/playlist_download_report.py` | Completion summary per playlist and a CSV of tracks without an MP3 | No |
| `library/download_missing_tracks.py` | Download every track without an MP3, including ones that failed before | No |
| `library/refresh_tags.py` | Rewrite tags and fill in missing artwork of downloaded MP3s | No |
| `files/check_tags.py` | Show the tags of one MP3 | No |
| `files/download_youtube_music_url.py` | Download one YouTube or YouTube Music link | No |
| `files/find_new_tracks.py` | List songs in one folder that aren't in another | No |
| `files/bpm_analysis.py` | Estimate the BPM of every MP3 in a folder | No |

`library/` tools read and change the library database. `files/` tools work on any MP3 or folder and don't use the library.

## Library tools

### ai_track_resolver.py
- Second pass for rows the downloader left `unresolved`: `python tools/library/ai_track_resolver.py`.
- Picks playlists the same way the downloader does (`Playlist` in `downloader.config.json`, or all of them when it's empty); `--playlist "<name>"` (repeatable) and `--all` override.
- Per row: searches YouTube Music (songs tab) and YouTube with several query variants (top 10 each), then confirms the artist from the video's own metadata ("Provided to YouTube by … / Track · Artist").
- If no official/Topic upload confirms, it accepts an "Artist - Title" upload (e.g. a label channel) whose title names the lead artist and track, has no remix/live/sped-up words the track lacks, and whose duration is within 3 s.
- If code can't confirm a match, asks Claude (`claude-opus-5-5`, with web search) to pick one; accepted only at confidence ≥ 0.8 and if the video's duration checks out. Needs `pip install anthropic` and `ant auth login` or `ANTHROPIC_API_KEY`; `--no-ai` skips it.
- Matches are saved as `resolved` with `youtube_url`; run the downloader afterwards to download them. Rows still not found stay `unresolved` with `error_message` starting `ai_track_resolver: no match`.
- `--dry-run` prints matches without writing; `--limit N` stops after N rows. Stops cleanly on a YouTube rate limit.

### find_moved_files.py
- `python tools/library/find_moved_files.py` finds MP3s that were moved or renamed and reconnects them. Unclear ones go to "Files to review" in the app. No audio file is changed. The library is backed up first.

### playlist_download_report.py
- Summarizes statuses and completion for every playlist in the library, or the ones named with `--playlist`.
- Writes a CSV of each track without an MP3, with an `output_folder` column. The library is not changed.
- Defaults to writing `run_logs/playlist_download_report_<timestamp>.csv`; use `--csv-out` to choose another path.

### download_missing_tracks.py
- Downloads every track without an MP3, including ones that failed for good before. Same as `python main.py --all --retry-errors`.
- Use `--playlist "<name>"` (repeatable) for some playlists only.

### refresh_tags.py
- `python tools/library/refresh_tags.py "<playlist>"` rewrites tags and fills in missing artwork for downloaded MP3s. Existing embedded art is kept unless `--refresh-art` is passed.

## File tools

### check_tags.py
- Quick tag inspection for a single MP3: `python tools/files/check_tags.py <file.mp3>`.
- Prints duration, bitrate, and all ID3 frames.

### download_youtube_music_url.py
- Downloads one YouTube/YouTube Music track URL: `python tools/files/download_youtube_music_url.py <url>` (a URL is required unless `DEFAULT_URL` is set in the script).
- Uses project config defaults from `downloader.config.json`.
- Supports cookie auth (`CookiesFromBrowser` or `CookiesFile`) and output folder overrides.
- After download, embeds core audio metadata (title/artist/album/date) and artwork from the best thumbnail URL.
- Default output folder is `tools/url_downloads`.

### find_new_tracks.py
- Compares audio files in a "new" folder against an "original" folder.
- Uses fuzzy filename matching (full name and title-only variants) to detect near-duplicates.
- Reports files in the new folder that do not have a close match above threshold.
- Prints missing files and writes a CSV report to `run_logs/find_new_tracks_<timestamp>.csv` by default.

### bpm_analysis.py
- Runs BPM analysis on MP3 files in a folder: `python tools/files/bpm_analysis.py [input_folder] [output.csv]`.
- Uses multiple sources for tempo estimation: librosa, essentia, the bpm-detector CLI, and an Anthropic web-search estimate (`claude-sonnet-5-5`, if `ANTHROPIC_API_KEY` is set).
- Writes combined results to CSV (default under `run_logs/bpm_analysis_results.csv`), one row per file as it finishes.
- Rerunning with the same output CSV skips files already analyzed; pass `--fresh` to start over.
- `consensus_bpm` is the median of all readings after folding each into one octave (`--min-bpm`, default 88, gives 88-176), so half/double-time readings don't skew it. `bpm_spread` shows how much the folded readings disagree.
- Missing tools and errors are listed in the `notes` column.
