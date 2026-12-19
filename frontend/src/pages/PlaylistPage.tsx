import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { api, type Status, type Track } from '../api'
import { FixTrackDialog } from '../components/FixTrackDialog'
import { Icon } from '../components/Icon'
import { DownloadButton, Progress } from '../components/PlaylistCard'
import { STATUS_LABELS } from '../components/StatusBadge'
import { TrackCard } from '../components/TrackCard'
import { TrackTable, type SortKey } from '../components/TrackTable'
import { usePlayer } from '../player'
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

export function PlaylistPage() {
  const { id = '' } = useParams()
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
  const currentKey = player.playlistId === data.id ? (player.track?.key ?? null) : null
  const play = (track: Track) => player.play(data.id, playable, track.key)

  function sortBy(key: SortKey) {
    setReversed(key === sort && !reversed)
    setSort(key)
  }

  return (
    <>
      <Link to="/" className="back-link">
        <Icon name="back" /> All playlists
      </Link>
      <header className="page-header">
        <div>
          <h1>{data.name}</h1>
          <Progress playlist={data} />
        </div>
        <div className="button-row">
          <ViewToggle view={view} onChange={setView} />
          <DownloadButton playlist={data} />
        </div>
      </header>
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
