import { coverUrl, formatTime, type Track } from '../api'
import { Icon } from './Icon'
import { StatusBadge } from './StatusBadge'

export type SortKey = 'playlist' | 'title' | 'artist' | 'album' | 'status' | 'newest' | 'length'

const COLUMNS: { key: SortKey; label: string }[] = [
  { key: 'title', label: 'Title' },
  { key: 'artist', label: 'Artist' },
  { key: 'album', label: 'Album' },
  { key: 'status', label: 'Status' },
  { key: 'newest', label: 'Added' },
  { key: 'length', label: 'Length' },
]

interface Props {
  tracks: Track[]
  currentKey: string | null
  playing: boolean
  sort: SortKey
  reversed: boolean
  onSort: (key: SortKey) => void
  onPlay: (track: Track) => void
  onFix: (track: Track) => void
}

function addedDate(value: string): string {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString()
}

export function TrackTable({ tracks, currentKey, playing, sort, reversed, onSort, onPlay, onFix }: Props) {
  return (
    <div className="table-wrap">
      <table className="table track-table">
        <thead>
          <tr>
            <th scope="col">
              <span className="visually-hidden">Play or choose a match</span>
            </th>
            {COLUMNS.map(({ key, label }) => {
              // "Added" starts with the newest first, so its directions are the other way round.
              const ascending = reversed === (key === 'newest')
              const active = sort === key
              return (
                <th
                  key={key}
                  scope="col"
                  className={`col-${key}`}
                  aria-sort={active ? (ascending ? 'ascending' : 'descending') : undefined}
                >
                  <button type="button" onClick={() => onSort(key)}>
                    {label} <span aria-hidden="true">{active ? (ascending ? '▲' : '▼') : ''}</span>
                  </button>
                </th>
              )
            })}
          </tr>
        </thead>
        <tbody>
          {tracks.map((track) => {
            const current = track.key === currentKey
            const playable = track.status === 'downloaded'
            const pausing = current && playing
            const action = playable ? (pausing ? 'Pause' : 'Play') : 'Choose a match for'
            return (
              <tr key={track.key} className={current ? 'current' : undefined}>
                <td>
                  <button
                    type="button"
                    className="row-action"
                    aria-label={`${action} ${track.title} by ${track.artist}`}
                    title={playable ? action : 'Choose a match'}
                    disabled={!playable && track.removed}
                    onClick={() => (playable ? onPlay(track) : onFix(track))}
                  >
                    <Icon name={playable ? (pausing ? 'pause' : 'play') : 'search'} />
                  </button>
                </td>
                <td className="col-title">
                  <div className="cell-title">
                    {track.image && <img src={coverUrl(track.image)} alt="" loading="lazy" />}
                    <strong>{track.title}</strong>
                  </div>
                </td>
                <td className="col-artist">{track.artist}</td>
                <td className="col-album">{track.album}</td>
                <td className="col-status">
                  <StatusBadge status={track.status} removed={track.removed} />
                </td>
                <td className="col-newest">{addedDate(track.addedAt)}</td>
                <td className="col-length">{formatTime(track.durationSeconds)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
