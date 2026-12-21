import { Link } from 'react-router'
import { coverUrl, type Playlist } from '../api'
import { usePlaylistPath } from '../urls'
import { DownloadButton, Progress } from './PlaylistCard'

export function PlaylistTable({ playlists }: { playlists: Playlist[] }) {
  const pathOf = usePlaylistPath()
  return (
    <div className="table-wrap">
      <table className="table playlist-table">
        <thead>
          <tr>
            <th scope="col">Playlist</th>
            <th scope="col">Progress</th>
            <th scope="col" className="col-attention">
              Needs attention
            </th>
            <th scope="col">
              <span className="visually-hidden">Download</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {playlists.map((playlist) => (
            <tr key={playlist.id}>
              <td>
                <Link to={pathOf(playlist.id)} className="cell-title">
                  {playlist.covers[0] && <img src={coverUrl(playlist.covers[0])} alt="" loading="lazy" />}
                  <strong>{playlist.name}</strong>
                </Link>
              </td>
              <td className="col-progress">
                <Progress playlist={playlist} />
              </td>
              <td className="col-attention">{playlist.attention}</td>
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
