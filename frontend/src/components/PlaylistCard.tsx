import { Link } from 'react-router'
import { coverUrl, type JobKind, type Playlist } from '../api'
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

/** Starts a job other than a plain download for one playlist, showing when it's running or queued. */
export function JobButton({
  playlist,
  kind,
  label,
  runningLabel,
  title,
  disabled = false,
}: {
  playlist: Playlist
  kind: JobKind
  label: string
  runningLabel: string
  title: string
  disabled?: boolean
}) {
  const { active, queue } = useJobs()
  const start = useStartJobs()
  const isThis = (job: { kind: string; playlistId: string } | null) => job?.kind === kind && job.playlistId === playlist.id
  const running = isThis(active)
  const queued = queue.some(isThis)
  return (
    <>
      <button
        type="button"
        className="button"
        title={title}
        disabled={disabled || running || queued || start.isPending}
        onClick={() => start.mutate({ kind, ids: [playlist.id] })}
      >
        {running ? runningLabel : queued ? 'In the queue' : label}
      </button>
      {start.error && (
        <p className="error-text" role="alert">
          {start.error.message}
        </p>
      )}
    </>
  )
}

/** Retries a playlist's failed songs straight away. Shown only when it has some. */
export function RetryFailedButton({ playlist }: { playlist: Playlist }) {
  const failed = playlist.counts.error ?? 0
  if (failed === 0) return null
  return (
    <JobButton
      playlist={playlist}
      kind="retry_failed"
      label={`Retry failed songs (${failed})`}
      runningLabel="Retrying..."
      title="Download this playlist, searching again for the songs that failed instead of skipping them"
    />
  )
}

/**
 * How far a playlist is: downloaded (green), ready to download (blue), needs attention (amber),
 * and not tried yet (grey). Pass onShowReady to make "ready to download" filter the song list.
 */
export function Progress({ playlist, onShowReady }: { playlist: Playlist; onShowReady?: () => void }) {
  const done = playlist.counts.downloaded ?? 0
  const ready = playlist.counts.resolved ?? 0
  const attention = playlist.attention
  const total = playlist.total || 1
  const width = (count: number) => `${(count / total) * 100}%`
  const parts = [
    `${done} of ${playlist.total} downloaded`,
    ready ? `${ready} ready to download` : '',
    attention ? `${attention} ${attention === 1 ? 'needs' : 'need'} attention` : '',
  ].filter(Boolean)

  return (
    <div className="progress">
      <div className="progress-bar" role="img" aria-label={`${playlist.name}: ${parts.join(', ')}`}>
        <span className="progress-done" style={{ width: width(done) }} />
        <span className="progress-ready" style={{ width: width(ready) }} />
        <span className="progress-attention" style={{ width: width(attention) }} />
      </div>
      <span className="progress-text">
        <span>{parts[0]}</span>
        {ready > 0 &&
          (onShowReady ? (
            <button type="button" className="link-button progress-ready-text" onClick={onShowReady}>
              {ready} ready to download
            </button>
          ) : (
            <span className="progress-ready-text">{ready} ready to download</span>
          ))}
        {attention > 0 && (
          <Link to={`/attention#playlist-${playlist.id}`} className="progress-attention-text">
            {attention} {attention === 1 ? 'needs' : 'need'} attention
          </Link>
        )}
      </span>
    </div>
  )
}

/** `highlight` marks the playlist that a link pointed to, such as the playlist page's back link. */
export function PlaylistCard({ playlist, highlight = false }: { playlist: Playlist; highlight?: boolean }) {
  const pathOf = usePlaylistPath()
  const covers = playlist.covers.length >= 4 ? playlist.covers : playlist.covers.slice(0, 1)
  return (
    <article id={`playlist-${playlist.id}`} className={highlight ? 'playlist-card flash' : 'playlist-card'}>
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
