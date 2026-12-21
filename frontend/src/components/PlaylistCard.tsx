import { Link } from 'react-router'
import { coverUrl, type Playlist } from '../api'
import { useJobs, useStartJobs } from '../jobs'
import { usePlaylistPath } from '../urls'
import { Icon } from './Icon'

/** Tracks a download run would work on; failed tracks are skipped until you fix them. */
export const downloadable = (playlist: Playlist) =>
  playlist.total - (playlist.counts.downloaded ?? 0) - (playlist.counts.error ?? 0)

export function DownloadButton({ playlist }: { playlist: Playlist }) {
  const { active, queue } = useJobs()
  const start = useStartJobs()
  const isThis = (job: { kind: string; playlistId: string } | null) =>
    job?.kind === 'download' && job.playlistId === playlist.id
  const running = isThis(active)
  const queued = queue.some(isThis)
  const label = running ? 'Downloading...' : queued ? 'In the queue' : downloadable(playlist) ? 'Download' : 'Up to date'

  return (
    <>
      <button
        type="button"
        className="button"
        aria-label={`${label}: ${playlist.name}`}
        disabled={running || queued || start.isPending || downloadable(playlist) === 0}
        onClick={() => start.mutate({ kind: 'download', ids: [playlist.id] })}
      >
        <Icon name="download" /> {label}
      </button>
      {start.error && (
        <p className="error-text" role="alert">
          {start.error.message}
        </p>
      )}
    </>
  )
}

export function Progress({ playlist }: { playlist: Playlist }) {
  const done = playlist.counts.downloaded ?? 0
  return (
    <div className="progress">
      <progress max={playlist.total || 1} value={done} aria-label={`${playlist.name} progress`} />
      <span>
        {done} of {playlist.total} downloaded
      </span>
    </div>
  )
}

export function PlaylistCard({ playlist }: { playlist: Playlist }) {
  const pathOf = usePlaylistPath()
  const covers = playlist.covers.length >= 4 ? playlist.covers : playlist.covers.slice(0, 1)
  return (
    <article className="playlist-card">
      <Link to={pathOf(playlist.id)}>
        <div className={covers.length === 4 ? 'mosaic' : 'mosaic single'}>
          {covers.map((url) => (
            <img key={url} src={coverUrl(url)} alt="" loading="lazy" />
          ))}
        </div>
        <h3>{playlist.name}</h3>
      </Link>
      <Progress playlist={playlist} />
      <DownloadButton playlist={playlist} />
    </article>
  )
}
