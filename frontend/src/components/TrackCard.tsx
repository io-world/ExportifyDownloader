import { coverUrl, formatTime, type Track } from '../api'
import { Icon } from './Icon'
import { StatusBadge } from './StatusBadge'

interface Props {
  track: Track
  current: boolean
  playing: boolean
  onPlay: () => void
  onFix: () => void
}

export function TrackCard({ track, current, playing, onPlay, onFix }: Props) {
  const playable = track.status === 'downloaded'
  const action = playable ? (playing ? 'Pause' : 'Play') : 'Choose a match for'
  return (
    <article className={current ? 'track-card current' : 'track-card'}>
      <button
        type="button"
        className={playable ? 'cover' : 'cover dimmed'}
        disabled={!playable && track.removed}
        onClick={playable ? onPlay : onFix}
        aria-label={`${action} ${track.title} by ${track.artist}`}
      >
        {track.image && <img src={coverUrl(track.image)} alt="" loading="lazy" />}
        <span className="cover-action">
          <Icon name={playable ? (playing ? 'pause' : 'play') : 'search'} />
        </span>
      </button>
      <h3 title={track.title}>{track.title}</h3>
      <p className="artist" title={track.artist}>
        {track.artist}
      </p>
      <p className="track-meta">
        <StatusBadge status={track.status} removed={track.removed} />
        <span>{formatTime(track.durationSeconds)}</span>
      </p>
    </article>
  )
}
