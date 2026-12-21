import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { api, type Playlist } from '../api'
import { CollapsibleSection } from '../components/CollapsibleSection'
import { ImportDialog } from '../components/ImportDialog'
import { downloadable, PlaylistCard } from '../components/PlaylistCard'
import { Icon } from '../components/Icon'
import { PlaylistTable } from '../components/PlaylistTable'
import { useJobs, useStartJobs } from '../jobs'
import { usePageTitle } from '../title'
import { useScrollToHash } from '../urls'
import { useView, ViewToggle } from '../view'

/** Renames a folder in the app and on disk, along with the MP3 folders of the playlists in it. */
function RenameFolderButton({ folder }: { folder: string }) {
  const queryClient = useQueryClient()
  const { busy } = useJobs()
  const rename = useMutation({
    mutationFn: (newName: string) => api.renameFolder(folder, newName),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['library'] }),
    onError: (error) => window.alert(`"${folder}" wasn't renamed. ${error.message}`),
  })

  function ask() {
    const newName = window.prompt(`New name for the folder "${folder}":`, folder)?.trim()
    if (newName && newName !== folder) rename.mutate(newName)
  }

  return (
    <button
      type="button"
      className="button"
      disabled={busy || rename.isPending}
      title={busy ? 'Wait for the download to finish first.' : undefined}
      onClick={ask}
    >
      {rename.isPending ? 'Renaming...' : 'Rename'}
    </button>
  )
}

export function PlaylistsPage() {
  const { data, error, isPending } = useQuery({ queryKey: ['library', 'playlists'], queryFn: api.playlists })
  const start = useStartJobs()
  const [view, setView] = useView()
  const [importing, setImporting] = useState(false)
  const [dropped, setDropped] = useState<File[]>([])
  const [dragging, setDragging] = useState(false)
  usePageTitle('Playlists')
  // The playlist page's "All playlists" link comes back as #playlist-<id>: open its folder and scroll to it.
  const targetId = useScrollToHash('playlist', !isPending)

  useEffect(() => {
    const hasFiles = (event: DragEvent) => event.dataTransfer?.types.includes('Files') ?? false
    function over(event: DragEvent) {
      if (!hasFiles(event)) return
      event.preventDefault()
      setDragging(true)
    }
    function leave(event: DragEvent) {
      if (event.relatedTarget === null) setDragging(false)
    }
    function drop(event: DragEvent) {
      if (!hasFiles(event)) return
      event.preventDefault()
      setDragging(false)
      setDropped([...(event.dataTransfer?.files ?? [])])
      setImporting(true)
    }
    window.addEventListener('dragover', over)
    window.addEventListener('dragleave', leave)
    window.addEventListener('drop', drop)
    return () => {
      window.removeEventListener('dragover', over)
      window.removeEventListener('dragleave', leave)
      window.removeEventListener('drop', drop)
    }
  }, [])

  if (isPending) return <p className="notice">Loading your playlists...</p>
  if (error) return <p className="notice error-text">{error.message}</p>
  const folders = new Map<string, Playlist[]>()
  for (const playlist of data) folders.set(playlist.folder, [...(folders.get(playlist.folder) ?? []), playlist])
  const pending = data.filter((playlist) => downloadable(playlist) > 0)

  function openImport() {
    setDropped([])
    setImporting(true)
  }

  function downloadAll() {
    if (window.confirm(`Download the remaining tracks from ${pending.length} playlists? This can take hours.`)) {
      start.mutate({ kind: 'download', ids: pending.map((playlist) => playlist.id) })
    }
  }

  return (
    <>
      <header className="page-header">
        <div>
          <h1>Playlists</h1>
          <p className="muted">
            {data.length} playlists, {data.reduce((sum, p) => sum + (p.counts.downloaded ?? 0), 0)} of{' '}
            {data.reduce((sum, p) => sum + p.total, 0)} tracks downloaded
          </p>
        </div>
        <div className="button-row">
          <ViewToggle view={view} onChange={setView} />
          <button type="button" className="button" onClick={openImport}>
            <Icon name="add" /> Add playlists
          </button>
          <button
            type="button"
            className="button primary"
            disabled={pending.length === 0 || start.isPending}
            onClick={downloadAll}
          >
            Download all
          </button>
        </div>
      </header>
      {dragging && !importing && (
        <div className="drop-hint">
          <p>Drop your Exportify files to add or update playlists</p>
        </div>
      )}
      {importing && <ImportDialog playlists={data} dropped={dropped} onClose={() => setImporting(false)} />}
      {data.length === 0 && (
        <p className="notice">
          No playlists yet. Export one from <a href="https://exportify.app/">exportify.app</a>, then press Add
          playlists.
        </p>
      )}
      {start.error && <p className="error-text">{start.error.message}</p>}
      {[...folders].map(([folder, playlists]) => (
        <CollapsibleSection
          key={folder}
          storageKey={`playlists/${folder}`}
          title={folder || 'Other playlists'}
          summary={playlists.length === 1 ? '1 playlist' : `${playlists.length} playlists`}
          action={folder ? <RenameFolderButton folder={folder} /> : undefined}
          open={playlists.some((playlist) => playlist.id === targetId)}
        >
          {view === 'table' ? (
            <PlaylistTable playlists={playlists} highlight={targetId} />
          ) : (
            <div className="playlist-grid">
              {playlists.map((playlist) => (
                <PlaylistCard key={playlist.id} playlist={playlist} highlight={playlist.id === targetId} />
              ))}
            </div>
          )}
        </CollapsibleSection>
      ))}
    </>
  )
}
