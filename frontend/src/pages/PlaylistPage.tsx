import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, Navigate, useLocation, useParams } from 'react-router'
import { api, type Status, type Track } from '../api'
import { FixTrackDialog } from '../components/FixTrackDialog'
import { Icon } from '../components/Icon'
import { MoveToFolder } from '../components/MoveToFolder'
import { DownloadButton, JobButton, Progress, RetryFailedButton } from '../components/PlaylistCard'
import { STATUS_LABELS } from '../components/StatusBadge'
import { TrackCard } from '../components/TrackCard'
import { TrackTable, type SortKey } from '../components/TrackTable'
import { usePlayer } from '../player'
import { usePageTitle } from '../title'
import { findPlaylistId, usePlaylistPaths, type BackTo } from '../urls'
import { useView, ViewToggle } from '../view'

const SORTS: Record<SortKey, { label: string; compare?: (a: Track, b: Track) => number }> = {
  playlist: { label: 'Playlist order' },
  title: { label: 'Title', compare: (a, b) => a.title.localeCompare(b.title) },
  artist: { label: 'Artist', compare: (a, b) => a.artist.localeCompare(b.artist) },
  album: { label: 'Album', compare: (a, b) => a.album.localeCompare(b.album) },
  status: { label: 'Status', compare: (a, b) => STATUS_LABELS[a.status].localeCompare(STATUS_LABELS[b.status]) },
  newest: { label: 'Recently added', compare: (a, b) => b.addedAt.localeCompare(a.addedAt) },
  length: { label: 'Length', compare: (a, b) => (a.durationSeconds ?? 0) - (b.durationSeconds ?? 0) },
}

/** Opens the playlist an address such as /wandy/trap_(wandy) is for. */
export function PlaylistRoute() {
  const { folder = '', name = '' } = useParams()
  const paths = usePlaylistPaths()
  const { state } = useLocation()
  if (!paths) return <p className="notice">Loading tracks...</p>
  const id = findPlaylistId(paths, folder, name)
  if (id) return <PlaylistPage key={id} id={id} />
  // Addresses from before playlists had readable ones, such as /playlist/8.
  const oldAddress = folder.toLowerCase() === 'playlist' ? paths.get(name) : undefined
  if (oldAddress) return <Navigate to={oldAddress} replace state={state} />
  return (
    <p className="notice">
      This playlist wasn't found. It may have been moved or renamed. <Link to="/">Go to your playlists</Link>
    </p>
  )
}

export function PlaylistPage({ id }: { id: string }) {
  const { data, error, isPending } = useQuery({
    queryKey: ['library', 'playlist', id],
    queryFn: () => api.playlist(id),
  })
  const player = usePlayer()
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState<Status | 'removed' | ''>('')
  const [sort, setSort] = useState<SortKey>('playlist')
  const [reversed, setReversed] = useState(false)
  const [view, setView] = useView()
  const [fixing, setFixing] = useState<Track | null>(null)
  // Set by the link that opened this page, such as one on Needs attention or Downloads.
  const back = (useLocation().state as { back?: BackTo } | null)?.back
  usePageTitle(data?.name.replaceAll('_', ' '))

  if (isPending) return <p className="notice">Loading tracks...</p>
  if (error) return <p className="notice error-text">{error.message}</p>

  const words = search.toLowerCase().split(/\s+/).filter(Boolean)
  const visible = data.tracks.filter((track) => {
    const haystack = `${track.title} ${track.artist} ${track.album}`.toLowerCase()
    const matches = status === 'removed' ? track.removed : !status || (track.status === status && !track.removed)
    return matches && words.every((word) => haystack.includes(word))
  })
  const { compare } = SORTS[sort]
  if (compare) visible.sort((a, b) => (reversed ? compare(b, a) : compare(a, b)))
  const playable = visible.filter((track) => track.status === 'downloaded')
  // Songs Find matches would search for: never tried, no match found, or waiting for a retry.
  const unmatched = (data.counts.new ?? 0) + (data.counts.unresolved ?? 0) + (data.counts.retry ?? 0)
  const currentKey = player.playlistId === data.id ? (player.track?.key ?? null) : null
  const play = (track: Track) => player.play(data.id, playable, track.key)

  function sortBy(key: SortKey) {
    setReversed(key === sort && !reversed)
    setSort(key)
  }

  return (
    <>
      <Link to={back?.to ?? `/#playlist-${data.id}`} className="back-link">
        <Icon name="back" /> {back ? `Back to ${back.label}` : 'All playlists'}
      </Link>
      <header className="page-header">
        <div>
          <h1>{data.name}</h1>
          <Progress
            playlist={data}
            onShowReady={() => {
              setStatus('resolved')
              setSearch('')
            }}
          />
        </div>
        <div className="button-row">
          <ViewToggle view={view} onChange={setView} />
          <JobButton
            playlist={data}
            kind="find"
            label={`Find matches (${unmatched})`}
            runningLabel="Finding matches..."
            title="Search YouTube Music for these songs and save the matches, without downloading. Check them, then press Download."
            disabled={unmatched === 0}
          />
          <JobButton
            playlist={data}
            kind="tags"
            label="Refresh tags"
            runningLabel="Refreshing tags..."
            title="Rewrite the title, artist, album and cover art in this playlist's MP3s, without downloading"
            disabled={(data.counts.downloaded ?? 0) === 0}
          />
          <RetryFailedButton playlist={data} />
          <DownloadButton playlist={data} />
        </div>
      </header>
      <details className="folder-details">
        <summary>Folder: {data.folder || 'No folder'}</summary>
        <MoveToFolder key={data.id} playlist={data} />
      </details>
      <p className="muted exportify-link">
        <Link to={`/exportify#playlist-${data.id}`}>Exportify files for this playlist</Link>
      </p>
      <div className="filters">
        <label className="grow">
          Search
          <input
            type="search"
            placeholder="Title, artist or album"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </label>
        <label>
          Status
          <select value={status} onChange={(event) => setStatus(event.target.value as typeof status)}>
            <option value="">All ({data.tracks.length})</option>
            {(Object.keys(STATUS_LABELS) as Status[])
              .filter((key) => data.counts[key] || key === status)
              .map((key) => (
                <option key={key} value={key}>
                  {STATUS_LABELS[key]} ({data.counts[key] ?? 0})
                </option>
              ))}
            {(data.removed > 0 || status === 'removed') && (
              <option value="removed">No longer in playlist ({data.removed})</option>
            )}
          </select>
        </label>
        <label>
          Sort by
          <select value={sort} onChange={(event) => {
              setSort(event.target.value as SortKey)
              setReversed(false)
            }}>
            {Object.entries(SORTS).map(([key, option]) => (
              <option key={key} value={key}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      {visible.length === 0 && <p className="notice">No tracks match your search and filter.</p>}
      {view === 'table' && visible.length > 0 && (
        <TrackTable
          tracks={visible}
          currentKey={currentKey}
          playing={player.playing}
          sort={sort}
          reversed={reversed}
          onSort={sortBy}
          onPlay={play}
          onFix={setFixing}
        />
      )}
      {view === 'albums' && (
        <div className="track-grid">
          {visible.map((track) => (
            <TrackCard
              key={track.key}
              track={track}
              current={track.key === currentKey}
              playing={track.key === currentKey && player.playing}
              onPlay={() => play(track)}
              onFix={() => setFixing(track)}
            />
          ))}
        </div>
      )}
      {fixing && (
        <FixTrackDialog target={{ playlistId: data.id, track: fixing }} onClose={() => setFixing(null)} />
      )}
    </>
  )
}
