import { coverUrl, formatTime } from '../api'
import { usePlayer } from '../player'
import { Icon } from './Icon'

export function PlayerBar() {
  const player = usePlayer()
  const { track } = player
  if (!track) return null
  const length = player.duration || track.durationSeconds || 0

  return (
    <section className="player" aria-label="Player">
      <div className="player-track">
        {track.image && <img src={coverUrl(track.image)} alt="" />}
        <div>
          <strong>{track.title}</strong>
          <span className={player.error ? 'error-text' : undefined} role={player.error ? 'alert' : undefined}>
            {player.error || track.artist}
          </span>
        </div>
      </div>
      <div className="player-buttons">
        <button type="button" aria-label="Previous track" disabled={!player.hasPrevious} onClick={() => player.step(-1)}>
          <Icon name="previous" />
        </button>
        <button type="button" className="play" aria-label={player.playing ? 'Pause' : 'Play'} onClick={player.toggle}>
          <Icon name={player.playing ? 'pause' : 'play'} />
        </button>
        <button type="button" aria-label="Next track" disabled={!player.hasNext} onClick={() => player.step(1)}>
          <Icon name="next" />
        </button>
      </div>
      <div className="player-seek">
        <span>{formatTime(player.time)}</span>
        <input
          type="range"
          aria-label="Position in track"
          aria-valuetext={`${formatTime(player.time)} of ${formatTime(length)}`}
          min={0}
          max={length}
          step={1}
          value={Math.min(player.time, length)}
          onChange={(event) => player.seek(Number(event.target.value))}
        />
        <span>{formatTime(length)}</span>
      </div>
      <label className="player-volume">
        <Icon name="volume" />
        <input
          type="range"
          aria-label="Volume"
          min={0}
          max={1}
          step={0.05}
          value={player.volume}
          onChange={(event) => player.setVolume(Number(event.target.value))}
        />
      </label>
      <button type="button" className="player-close" aria-label="Close player" title="Close player" onClick={player.close}>
        <Icon name="close" />
      </button>
    </section>
  )
}
