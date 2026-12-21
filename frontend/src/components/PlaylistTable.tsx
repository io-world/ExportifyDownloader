import { useState } from 'react'
import { Link } from 'react-router'
import { coverUrl, type Playlist } from '../api'
import { usePlaylistPath } from '../urls'
import { DownloadButton, Progress } from './PlaylistCard'

type SortKey = 'name' | 'progress' | 'attention' | 'updated'

const share = (playlist: Playlist) => (playlist.total ? (playlist.counts.downloaded ?? 0) / playlist.total : 1)

/** How each column sorts when first pressed; pressing it again reverses it. */
const SORTS: Record<SortKey, { label: string; compare: (a: Playlist, b: Playlist) => number }> = {
  name: { label: 'Playlist', compare: (a, b) => a.name.localeCompare(b.name) },
  progress: { label: 'Progress', compare: (a, b) => share(a) - share(b) },
  attention: { label: 'Needs attention', compare: (a, b) => b.attention - a.attention },
  // Newest first; playlists never updated from a file go last.
  updated: { label: 'Last updated', compare: (a, b) => (b.updatedAt ?? '').localeCompare(a.updatedAt ?? '') },
}

const dateOnly = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' })
const dateAndTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'full', timeStyle: 'short' })

/** `highlight` is the id of the playlist a link pointed to, such as the playlist page's back link. */
export function PlaylistTable({ playlists, highlight }: { playlists: Playlist[]; highlight?: string | null }) {
  const pathOf = usePlaylistPath()
  const [sort, setSort] = useState<SortKey>('name')
  const [reversed, setReversed] = useState(false)
  const { compare } = SORTS[sort]
  const sorted = [...playlists].sort((a, b) => (reversed ? compare(b, a) : compare(a, b)))

  function sortBy(key: SortKey) {
    setReversed(key === sort && !reversed)
    setSort(key)
  }

  const heading = (key: SortKey, className?: string) => (
    <th scope="col" className={className} aria-sort={sort === key ? (reversed ? 'descending' : 'ascending') : undefined}>
      <button type="button" onClick={() => sortBy(key)}>
        {SORTS[key].label} <span aria-hidden="true">{sort === key ? (reversed ? '▼' : '▲') : ''}</span>
      </button>
    </th>
  )

  return (
    <div className="table-wrap">
      <table className="table playlist-table">
        <thead>
          <tr>
            {heading('name')}
            {heading('progress')}
            {heading('attention', 'col-attention')}
            {heading('updated', 'col-updated')}
            <th scope="col">
              <span className="visually-hidden">Download</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((playlist) => (
            <tr
              key={playlist.id}
              id={`playlist-${playlist.id}`}
              className={playlist.id === highlight ? 'flash' : undefined}
            >
              <td>
                <Link to={pathOf(playlist.id)} className="cell-title">
                  {playlist.covers[0] && <img src={coverUrl(playlist.covers[0])} alt="" loading="lazy" />}
                  <strong>{playlist.name}</strong>
                </Link>
              </td>
              <td className="col-progress">
                <Progress playlist={playlist} />
              </td>
              <td className="col-attention">
                {playlist.attention > 0 ? (
                  <Link to={`/attention#playlist-${playlist.id}`} title="Show these songs on Needs attention">
                    {playlist.attention}
                  </Link>
                ) : (
                  0
                )}
              </td>
              <td className="col-updated">
                {playlist.updatedAt ? (
                  <time
                    dateTime={playlist.updatedAt}
                    title={`Last added or updated from an Exportify file: ${dateAndTime.format(new Date(playlist.updatedAt))}`}
                  >
                    {dateOnly.format(new Date(playlist.updatedAt))}
                  </time>
                ) : (
                  <span className="muted">—</span>
                )}
              </td>
              <td className="col-download">
                <DownloadButton playlist={playlist} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
