import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { Link, useLocation } from 'react-router'
import { api, exportifyFileUrl, type ExportifyPlaylist } from '../api'
import { CollapsibleSection } from '../components/CollapsibleSection'
import { Icon } from '../components/Icon'
import { usePageTitle } from '../title'
import { usePlaylistPath } from '../urls'

const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`

function ShowInFolder({ playlistId, label }: { playlistId?: string; label: string }) {
  const open = useMutation({ mutationFn: () => api.openExportifyFolder(playlistId) })
  return (
    <>
      <button type="button" className="button" disabled={open.isPending} onClick={() => open.mutate()}>
        {label}
      </button>
      {open.error && (
        <p className="error-text" role="alert">
          {open.error.message}
        </p>
      )}
    </>
  )
}

function PlaylistFiles({ playlist }: { playlist: ExportifyPlaylist }) {
  const pathOf = usePlaylistPath()
  return (
    <div id={`playlist-${playlist.playlistId}`} className="exportify-playlist">
      <div className="exportify-heading">
        <h3>
          <Link
            to={pathOf(playlist.playlistId)}
            state={{ back: { label: 'Exportify files', to: `/exportify#playlist-${playlist.playlistId}` } }}
          >
            {playlist.name}
          </Link>
        </h3>
        <ShowInFolder playlistId={playlist.playlistId} label="Show in folder" />
      </div>
      {playlist.files.length === 0 ? (
        <p className="muted">No files yet.</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Added</th>
                <th scope="col">File</th>
                <th scope="col">Songs</th>
                <th scope="col">
                  <span className="visually-hidden">Download</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {playlist.files.map((file, index) => (
                <tr key={file.id}>
                  <td>
                    {dateTime.format(new Date(file.importedAt))}
                    {index === 0 && <span className="latest-badge">Latest</span>}
                  </td>
                  <td title={file.path}>{file.filename}</td>
                  <td>{file.songs}</td>
                  <td>
                    <a className="button" href={exportifyFileUrl(file.id)} download={file.filename}>
                      <Icon name="download" /> Download
                    </a>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

export function ExportifyFilesPage() {
  const { data, error, isPending } = useQuery({ queryKey: ['library', 'exportify'], queryFn: api.exportifyFiles })
  const { hash } = useLocation()
  usePageTitle('Exportify files')

  useEffect(() => {
    // Coming from a playlist page: scroll to that playlist.
    if (data && hash) document.getElementById(hash.slice(1))?.scrollIntoView()
  }, [data, hash])

  if (isPending) return <p className="notice">Loading your Exportify files...</p>
  if (error) return <p className="notice error-text">{error.message}</p>

  const folders = new Map<string, ExportifyPlaylist[]>()
  for (const playlist of data) folders.set(playlist.folder, [...(folders.get(playlist.folder) ?? []), playlist])
  const total = data.reduce((sum, playlist) => sum + playlist.files.length, 0)

  return (
    <>
      <header className="page-header">
        <div>
          <h1>Exportify files</h1>
          <p className="muted">
            A copy of every file you add from exportify.app, saved in playlists\_exportify in the same folders as
            your music. The newest one is what each playlist uses now.
          </p>
        </div>
        <div className="button-row">
          <ShowInFolder label="Open the folder" />
        </div>
      </header>
      <p className="muted">
        {plural(total, 'file')} for {plural(data.length, 'playlist')}.
      </p>
      {[...folders].map(([folder, playlists]) => (
        <CollapsibleSection
          key={folder}
          storageKey={`exportify/${folder}`}
          title={folder || 'Other playlists'}
          summary={plural(playlists.reduce((sum, p) => sum + p.files.length, 0), 'file')}
        >
          {playlists.map((playlist) => (
            <PlaylistFiles key={playlist.playlistId} playlist={playlist} />
          ))}
        </CollapsibleSection>
      ))}
    </>
  )
}
