# Using the App

This guide covers everything you can do in the app, from adding a playlist to downloading its songs. Everything happens in the app.

## Starting and stopping

1. Double-click `start_app.bat` in the project folder.
2. Your browser opens at http://127.0.0.1:8765. The app only works on this PC; nobody else on your network can open it.
3. To stop the app, close the black `start_app.bat` window. A download that's running stops too, and the next download continues where it left off.

The first start takes a few minutes, because it sets up the library database. After that it starts in seconds.

The menu on the left has the pages **Playlists**, **Needs attention**, **Downloads**, **Schedules**, **Exportify files** and **Settings**. At the bottom are this **Guide** and **Versions**.

## Adding a playlist

Playlists come from Spotify through [exportify.app](https://exportify.app/), a free site that saves a Spotify playlist as a CSV file.

1. On exportify.app, sign in with Spotify and press **Export** next to a playlist. Or press **Export All** to get every playlist in one zip file.
2. In the app, open **Playlists** and press **Add playlists**. Choose the CSV files or the zip. You can also drag them onto the app window.
3. For each file, the app shows what it found before anything is saved:
   - **New playlist with N songs**: give it a **Name** and choose a **Folder** for it (see [Folders](#folders)).
   - **N new, N no longer in playlist**: the file matches a playlist you already have, and the app shows what changed. Press **Show songs** to see which songs.
   - **No changes**: the file matches a playlist you have, with nothing new.

   The app guesses which of your playlists a file belongs to. If it's wrong, pick the right one under **Playlist**, or choose **Add as a new playlist**.
4. Tick the files you want and press **Save**. The library is backed up first.
5. Press **Download new songs** to start downloading straight away, **Find matches first** to look up the new songs on YouTube Music without downloading so you can check them (see [Checking matches before downloading](#checking-matches-before-downloading)), or **Done** to do it later.

**Updating a playlist** works the same way: export it again from exportify.app and add the new file. New songs are added. Songs you removed in Spotify are labelled **No longer in playlist**; they keep their MP3 and history but aren't downloaded again.

If most of a playlist's songs are missing from a file, the app warns you and doesn't tick it. That usually means the file is for a different playlist.

Files from an **Export All** zip start unticked when they're new, so you only add the playlists you want.

## Browsing playlists

**Playlists** shows everything in your library, grouped by folder, with how many songs each has downloaded. Press a folder's name to fold it away.

Each playlist's bar shows where its songs are: **green** downloaded, **blue** ready to download (matched, waiting for **Download**), **amber** needs attention, and grey not tried yet. Under it, "N ready to download" and "N need attention" say how many. On a playlist's page, click "ready to download" to list those songs, or "need attention" to open **Needs attention** at that playlist.

The link at the top of a playlist's page takes you back to where you opened it from, such as **Back to Needs attention** or **Back to Downloads**. Opened from the Playlists page, it says **All playlists** and returns you to that playlist in the list.

- **Albums / Table** switches between cover pictures and a list. The app remembers your choice on every page. The table also shows when each playlist was **Last updated** from an Exportify file; press a column heading to sort by it, and again to reverse.
- **Download** on a playlist downloads its remaining songs. When there's nothing left to download it says **Up to date**.
- **Download all** queues every playlist that has songs left. This can take hours.

Open a playlist to see its songs. Its address is its folder and name in lowercase, with spaces and most punctuation turned into `_`, for example http://127.0.0.1:8765/dj_set/2_house_bass. A playlist with no folder is under `/_/`, such as `/_/my_playlist`. You can bookmark these. Moving a playlist or renaming its folder changes its address, so update the bookmark then.

- **Search** finds songs by title, artist or album.
- **Status** shows only songs in one state, for example **Failed**.
- **Sort by** changes the order. In the table view you can also press a column heading; press it again to reverse the order.
- **Play** (on downloaded songs) plays the MP3 in the player at the bottom of the page. It has previous, next, a position bar and volume, and plays through the songs you can currently see.
- **Search icon** (on songs that aren't downloaded) opens **Choose match**, see [Fixing a song](#fixing-a-song).
- **Find matches (N)** searches YouTube Music for the playlist's songs that have no match yet and saves the matches, without downloading. They become **Ready to download**. See below.
- **Refresh tags** rewrites the title, artist, album and cover art in the playlist's MP3s from the library, without downloading anything. Use it if tags look wrong or blank, or covers are missing. It runs on the Downloads page like a download.
- **Retry failed songs (N)** appears when the playlist has failed songs, see [Fixing a song](#fixing-a-song).

### Checking matches before downloading

For a big new playlist, you may want to see what will be downloaded before spending hours on it:

1. Press **Find matches** on the playlist. It runs on the Downloads page and downloads nothing.
2. Set **Status** to **Ready to download**. Click a song's search icon: **Choose match** shows its current match with a YouTube link to listen to, and you can pick a different result or paste a link.
3. Press **Download**. It uses the saved matches without searching again.

### What the statuses mean

| Status | Meaning |
|---|---|
| Downloaded | The MP3 is in the playlist's folder. |
| Ready to download | A YouTube Music match was chosen but not downloaded yet. The next download gets it. |
| Not downloaded | Nothing has been tried yet. |
| No match found | No YouTube Music result was close enough. The next download searches again, or you can choose a match yourself. |
| Will retry | YouTube was limiting requests, or the network failed. The next download tries again. |
| Failed | Something went wrong with this song, for example the video is unavailable. It's skipped until you fix it or press **Retry failed songs**. |
| File missing | The song was downloaded, but its MP3 is gone. The next download gets it again. |
| No longer in playlist | You removed the song in Spotify. Its MP3 is kept, but it isn't downloaded. |

## Folders

Folders group your playlists, both in the app and on disk. Each playlist's MP3s are in `playlists\<folder>\<playlist>`.

- **Choose a folder when adding a playlist.** Pick an existing one, **No folder**, or **New folder...** to type a new name.
- **Move a playlist:** open it, press **Folder: ...** under its name, pick a folder and press **Move**. Its MP3 folder moves too.
- **Rename a folder:** press **Rename** next to the folder's name on the Playlists page. The folder on disk is renamed too.

A folder exists as long as it has a playlist in it, so there's no separate "create" or "delete". Moving and renaming aren't possible while a download runs. If Windows refuses because a file is open (for example in a music player, or while OneDrive is syncing), close it and try again. Nothing is changed when that happens.

Folder names can't start with `_`, because folders like that are kept for the app's own use.

## Downloading

Press **Download** on a playlist, or **Download all**. The **Downloads** page shows:

- the playlist being worked on, and the song it's on now
- **Up next**: other playlists waiting their turn. One playlist downloads at a time.
- **Finished since the app started**, with how many songs were done and how many had problems
- the **Log**, line by line.

Click a playlist's name on this page to open it, or "N with problems" on a finished one to see those songs on **Needs attention**. While something downloads, clicking it at the bottom of the menu on the left opens this page at the **Log**.

Pauses between songs are normal. They keep YouTube from limiting you (see [Settings](#settings)).

**Stop** ends the current download, and **Stop and clear queue** also empties the queue. Songs finished so far are kept, and the next download continues from there.

Each download is also saved as a text file in `run_logs\app_*.txt`.

## Schedules

**Schedules** runs jobs on their own, on a timetable. For example: download all playlists every day at 03:00, so songs you add in Spotify arrive overnight, or retry failed songs once a week.

Press **New schedule** and choose:

- **Job**: Download, Find matches, Retry failed songs, Search again, Search again with AI, or Refresh tags. Search again with AI spends your Anthropic API credit on every run, and needs `ANTHROPIC_API_KEY` in the `.env` file. A **Find matches** schedule paired with a later **Download** schedule searches at one time and downloads at another.
- **Playlists**: **All playlists**, which includes playlists you add later, or tick the ones you want.
- **When**:
  - **every few hours** (1 to 168)
  - **daily** at a time
  - **weekly** on the days you pick, at a time.

  Times are on this PC's clock.

Each schedule shows when it runs next and when it last ran. **Run now** starts it straight away without changing its timetable, **Pause** stops it until you press **Resume**, and **Edit** and **Delete** do what they say.

A scheduled job joins the queue on the Downloads page like any other, labelled "(scheduled)". If the same job for the same playlist is already waiting, it isn't added twice.

**Schedules only run while the app is open.** If the app is closed (or the PC is off) when a schedule is due, that run is skipped, and the schedule runs at its next time. The schedules themselves are saved in `schedules.json` in the project folder.

## Fixing a song

**Needs attention** lists every song that couldn't be matched or downloaded, grouped by folder and then by playlist, like the Playlists page. Click a folder's name, or the arrow next to a playlist, to collapse or expand it; the app remembers which ones you collapsed. Click a playlist's name (or **Open playlist**) to go to that playlist's page.

- **Search again** searches YouTube and YouTube Music more widely for every song in that playlist that came back **No match found**, without downloading.
- **Search again with AI** does the same, and sends the songs it still can't match to Claude. This uses your Anthropic API credit, and only works once `ANTHROPIC_API_KEY` is in the project's `.env` file.
- **Choose match** opens a window for one song:
  - **Search YouTube** shows results with their length and how far it is from the Spotify length. Press **Use this** on the right one. Searching is off while a download runs.
  - **Or paste a YouTube link** if you've found the song yourself.

  The song becomes **Ready to download**. Press **Download** on its playlist to get it.
- **Try again** clears a **Failed** or **No match found** song, so the next download searches for it again.
- **Retry failed songs (N)**, next to a playlist's name (and on its page), downloads the playlist like **Download** does, but also searches again for its failed songs instead of skipping them. Songs that fail again stay **Failed**; choose a match for those.

### Files to review

If you ran **Find moved files** (in Settings) and it found MP3s that look like a song you don't have yet, they're listed at the top of **Needs attention**. Press **Play** to listen, then:

- **Use this file**: the song is marked as downloaded with that file.
- **Ignore**: the file stays where it is, and the app stops asking about it.

## Exportify files

Every file you add is also saved in `playlists\_exportify`, in the same folders as your music, with the date you added it in the file name. The **Exportify files** page lists them by folder and playlist, newest first, marked **Latest**.

- **Download** saves a copy of that file with its original name.
- **Show in folder** opens that playlist's folder in Explorer. **Open the folder** at the top opens `playlists\_exportify`.

These copies move with a playlist when you move it. The library keeps its own copy of every file too, so if you delete one here, it's written again the next time the app starts.

On a playlist's page, **Exportify files for this playlist** takes you to its files.

## Settings

Changes apply to the next download you start. Press **Save settings** to keep them. **Restore defaults** fills in the values the app comes with (shown below), except the cookie and FFmpeg settings; press **Save settings** afterwards to keep them.

The settings are stored in `downloader.config.json` in the project folder.

### Main settings

| Setting | Default | What it does |
|---|---|---|
| **Tracks per run** | 0 | Stops each playlist's download after this many songs. Useful for trying out a new playlist. 0 means no limit. |
| **Allowed length difference (seconds)** | 10 | How far a YouTube result's length can be from the Spotify song's length. Lower avoids wrong versions such as extended mixes, but finds fewer matches. Raise it if many songs say **No match found**. Up to 120. |
| **Download order** | New tracks first, retries last | Which songs a download works on first: **New tracks first, retries last**; **First to last** or **Last to first** in the playlist; or **As listed in the file**. |
| **Download speed limit** | 4M | The fastest a download may go, such as `4M` for 4 MB per second or `500K` for 500 KB per second. Leave empty for no limit. A limit makes YouTube less likely to slow you down. |

### Advanced

Press **Advanced** to see these. The defaults work for most people.

**Cookies file** and **FFmpeg folder** have a **Browse...** button that opens a Windows window to choose the file or folder. Under each, the app shows the full path it will use, or a warning if the file or folder doesn't exist.

| Setting | Default | What it does |
|---|---|---|
| **Search results to check** | 6 | How many YouTube Music results are compared for each song. More can find hard songs, but each search takes longer. 1 to 50. |
| **Shortest pause before a download (seconds)** | 10 | Together with the next setting, the pause before each song downloads. Each pause is a random length between the two. |
| **Longest pause before a download (seconds)** | 35 | Can't be less than the shortest pause. |
| **Pause between requests (seconds)** | 1.1 | A short pause between each request to YouTube. Raise it if songs keep ending up as **Will retry**. |
| **Slow-download threshold** | 50K | If a download slows down below this speed, it reconnects. For example `50K` for 50 KB per second. |
| **Cookies file** | empty | The path to a YouTube cookies file exported from your browser. Cookies let YouTube treat downloads as coming from your account, which helps when it limits you or asks you to sign in. If this and the next setting are both empty, the app uses `music youtube cookies.txt` in the project folder when it exists. |
| **Use cookies from a browser** | empty | A browser name such as `edge`, `firefox` or `chrome`, to read the cookies from that browser directly instead of a file. Used instead of the cookies file. |
| **FFmpeg folder** | empty | The folder containing `ffmpeg.exe` and `ffprobe.exe`, which turn downloads into MP3s. Leave empty to use the FFmpeg Windows finds on its own (on PATH). |
| **Keep logs for (days)** | 30 | How many days the app keeps the logs of its jobs (`app_` and `run_` files in `run_logs`). Once a day, older ones are deleted. Other files in `run_logs` are never touched. 0 keeps them for good. |
| **Redo tracks that are already downloaded** | Off | Downloads every song again, even ones you already have. Leave it off except for a one-off redo, because while it's on every download goes through the whole playlist again. |

### Library and backups

Below the settings:

- **Clean up now** deletes logs older than **Keep logs for (days)**, and the empty folders downloads sometimes leave in `playlists\_downloading`. The app also does this once a day on its own. Folders are only cleaned while nothing is downloading.
- **Back up now** saves a copy of the library: playlists, matches and statuses. A backup is also made every day you use the app, and before every import, restore and file search. They're kept in the project's `backups` folder.
- **Find moved files** is for after you move or rename MP3s or folders yourself, in Explorer. The app finds them again by the song ID saved inside each MP3, and reports how many it reconnected, how many are still missing, and how many to review (see [Files to review](#files-to-review)).
- **Export to CSV** downloads a zip with one CSV per playlist: the Exportify columns plus each song's status and YouTube link.
- **Restore a backup** lists the backups. **Restore** takes the library back to how it was then. Your MP3s aren't changed, and the library you have now is backed up first, so you can go back again.

Finding moved files and restoring aren't possible while a download runs.

## Versions

**Versions**, at the bottom of the menu, lists what each part of the app is on: yt-dlp and the other downloading tools, FFmpeg, Python, the database and the app's own packages. Next to each is the newest version online, marked **Up to date** or **Out of date**. The number next to **Versions** in the menu says how many are out of date. The newest versions are looked up a few times a day; press **Check again** to look now.

- **Update** (next to yt-dlp) installs the newest yt-dlp from GitHub. Do this when downloads suddenly start failing: YouTube changes often, and yt-dlp fixes it quickly. It takes about a minute, and is off while something downloads; downloads you start meanwhile wait until it's done. When yt-dlp is up to date, the button says **Reinstall newest**, which still gets fixes made since the last release.
- Other packages show when they're out of date but aren't updated from here, because a new version could break the app.

## If something goes wrong

- **"Your library wasn't found" or "Your library is damaged"** when the app opens: your MP3s are fine. Press **Restore** on the newest backup.
- **Many songs say Will retry**: YouTube is limiting you. Wait a while, then download again. If it keeps happening, raise **Pause between requests** and the pauses before a download, or add cookies.
- **Downloads suddenly fail for every song**: open **Versions** and press **Update** next to yt-dlp, then **Retry failed songs**.
- **Many songs say No match found**: raise **Allowed length difference** a little, or try **Search again** on **Needs attention**.
- **A move or rename was refused**: close any program using the MP3s, or wait for OneDrive to finish syncing, and try again.
