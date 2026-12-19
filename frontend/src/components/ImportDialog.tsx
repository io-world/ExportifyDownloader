import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { api, type ImportPreview, type ImportSong, type Playlist } from '../api'
import { useJobs, useStartJobs } from '../jobs'
import { Icon } from './Icon'

interface Entry {
  preview: ImportPreview
  ticked: boolean
  name: string
  folder: string
  newFolder: boolean
}

interface Props {
  playlists: Playlist[]
  /** Files dropped on the page. A new array means new files to read. */
  dropped: File[]
  onClose: () => void
}

const NEW_FOLDER = '/new' // can't clash: folder names never contain a slash

function startsTicked(preview: ImportPreview): boolean {
  if (preview.kind === 'update') return !preview.mostRemoved
  return preview.kind === 'new' && !preview.fromZip
}

const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`

function SongList({ title, songs }: { title: string; songs: ImportSong[] }) {
  if (songs.length === 0) return null
  return (
    <>
      <h4>
        {title} ({songs.length})
      </h4>
      <ul>
        {songs.map((song, index) => (
          <li key={index}>
            {song.title} <span className="muted">{song.artist}</span>
          </li>
        ))}
      </ul>
    </>
  )
}

export function ImportDialog({ playlists, dropped, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const readDrop = useRef<File[] | null>(null)
  const [entries, setEntries] = useState<Entry[]>([])
  const [reading, setReading] = useState(0)
  const [errors, setErrors] = useState<string[]>([])
  const { busy } = useJobs()
  const queryClient = useQueryClient()
  const start = useStartJobs()
  const folders = [...new Set(playlists.map((playlist) => playlist.folder).filter(Boolean))]

  const compare = useMutation({
    mutationFn: ({ id, playlistId }: { id: string; playlistId: string | null }) => api.compareImport(id, playlistId),
    onSuccess: (preview) =>
      update(preview.id, { preview, ticked: preview.kind === 'new' || (preview.kind === 'update' && !preview.mostRemoved) }),
  })
  const apply = useMutation({
    mutationFn: api.applyImport,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['library'] }),
  })

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  useEffect(() => {
    if (readDrop.current === dropped) return
    readDrop.current = dropped
    void addFiles(dropped)
  })

  async function addFiles(files: File[]) {
    if (files.length === 0) return
    if (apply.isSuccess) {
      apply.reset()
      setEntries([])
    }
    setErrors([])
    setReading((count) => count + files.length)
    for (const file of files) {
      try {
        const previews = await api.readImport(file)
        setEntries((current) => [
          ...current,
          ...previews.map((preview) => ({
            preview,
            ticked: startsTicked(preview),
            name: preview.suggestedName ?? '',
            folder: folders[0] ?? '',
            newFolder: false,
          })),
        ])
      } catch (error) {
        setErrors((current) => [...current, `${file.name}: ${(error as Error).message}`])
      }
      setReading((count) => count - 1)
    }
  }

  function update(id: string, change: Partial<Entry>) {
    setEntries((current) => current.map((entry) => (entry.preview.id === id ? { ...entry, ...change } : entry)))
  }

  const ticked = entries.filter((entry) => entry.ticked)
  const results = apply.data
  const toDownload = (results ?? []).flatMap((result) => (result.ok && result.added > 0 ? [result.playlistId] : []))

  function renderDetails(entry: Entry) {
    const { preview } = entry
    if (preview.kind === 'problem') return <p className="error-text">{preview.problem}</p>
    const isNew = preview.kind === 'new'
    return (
      <>
        <p>
          {isNew && `New playlist with ${plural(preview.total, 'song')}`}
          {preview.kind === 'same' && <span className="muted">No changes</span>}
          {preview.kind === 'update' && `${preview.added.length} new, ${preview.removed.length} no longer in playlist`}
        </p>
        {preview.mostRemoved && (
          <p className="warning-text">
            Most songs in this playlist aren't in the file. Check that it's the right playlist before ticking it.
          </p>
        )}
        <div className="import-fields">
          <label>
            Playlist
            <select
              value={preview.playlistId ?? ''}
              disabled={compare.isPending}
              onChange={(event) => compare.mutate({ id: preview.id, playlistId: event.target.value || null })}
            >
              <option value="">Add as a new playlist</option>
              {playlists.map((playlist) => (
                <option key={playlist.id} value={playlist.id}>
                  {playlist.folder ? `${playlist.folder}: ${playlist.name}` : playlist.name}
                </option>
              ))}
            </select>
          </label>
          {isNew && (
            <>
              <label>
                Name
                <input
                  value={entry.name}
                  maxLength={100}
                  onChange={(event) => update(preview.id, { name: event.target.value })}
                />
              </label>
              <label>
                Folder
                <select
                  value={entry.newFolder ? NEW_FOLDER : entry.folder}
                  onChange={(event) => {
                    const newFolder = event.target.value === NEW_FOLDER
                    update(preview.id, { newFolder, folder: newFolder ? '' : event.target.value })
                  }}
                >
                  {folders.map((folder) => (
                    <option key={folder}>{folder}</option>
                  ))}
                  <option value="">No folder</option>
                  <option value={NEW_FOLDER}>New folder...</option>
                </select>
              </label>
              {entry.newFolder && (
                <label>
                  New folder name
                  <input
                    value={entry.folder}
                    maxLength={100}
                    onChange={(event) => update(preview.id, { folder: event.target.value })}
                  />
                </label>
              )}
            </>
          )}
        </div>
        {preview.kind === 'update' && (
          <details>
            <summary>Show songs</summary>
            <SongList title="New" songs={preview.added} />
            <SongList title="No longer in playlist" songs={preview.removed} />
          </details>
        )}
      </>
    )
  }

  const unnamed = ticked.some(
    ({ preview, name, folder, newFolder }) => preview.kind === 'new' && (!name.trim() || (newFolder && !folder.trim())),
  )

  return (
    <dialog
      ref={dialog}
      className="dialog import-dialog"
      aria-labelledby="import-title"
      onCancel={(event) => {
        // The file picker also fires "cancel", which bubbles up to here.
        if (event.target !== dialog.current) return
        event.preventDefault()
        onClose()
      }}
    >
      <header>
        <h2 id="import-title">{results ? 'Playlists saved' : 'Add or update playlists'}</h2>
        <button type="button" className="icon-button" aria-label="Close" onClick={onClose}>
          <Icon name="close" />
        </button>
      </header>

      {results ? (
        <>
          <ul className="import-list">
            {results.map((result) => (
              <li key={result.id}>
                <strong>{result.name}</strong>
                {result.ok ? (
                  <p>
                    {result.isNew
                      ? `Added with ${plural(result.added, 'song')}`
                      : `${result.added} new, ${result.removed} no longer in playlist`}
                  </p>
                ) : (
                  <p className="error-text">Not changed. {result.error}</p>
                )}
              </li>
            ))}
          </ul>
          {start.error && <p className="error-text">{start.error.message}</p>}
          <div className="button-row">
            {toDownload.length > 0 && (
              <button
                type="button"
                className="button primary"
                disabled={start.isPending}
                onClick={() => start.mutate({ kind: 'download', ids: toDownload }, { onSuccess: onClose })}
              >
                Download new songs
              </button>
            )}
            <button type="button" className="button" onClick={onClose}>
              Done
            </button>
          </div>
        </>
      ) : (
        <>
          <p>
            Export from{' '}
            <a href="https://exportify.app/" target="_blank" rel="noreferrer">
              exportify.app
            </a>
            , then choose the CSV files or the Export All zip here. You can also drop them on this window.
          </p>
          <input
            type="file"
            className="file-picker"
            aria-label="Choose Exportify files"
            accept=".csv,.zip"
            multiple
            onChange={(event) => {
              void addFiles([...(event.target.files ?? [])])
              event.target.value = ''
            }}
          />
          <div aria-live="polite">
            {reading > 0 && <p className="muted">Reading files...</p>}
            {errors.map((error) => (
              <p key={error} className="error-text">
                {error}
              </p>
            ))}
            {compare.error && <p className="error-text">{compare.error.message}</p>}
          </div>
          {entries.length > 0 && (
            <ul className="import-list">
              {entries.map((entry) => (
                <li key={entry.preview.id}>
                  <label className="import-tick">
                    <input
                      type="checkbox"
                      checked={entry.ticked}
                      disabled={entry.preview.kind === 'problem' || entry.preview.kind === 'same'}
                      onChange={(event) => update(entry.preview.id, { ticked: event.target.checked })}
                    />
                    <strong>{entry.preview.file}</strong>
                  </label>
                  {renderDetails(entry)}
                </li>
              ))}
            </ul>
          )}
          {busy && <p className="notice">You can save these once the current job finishes or is stopped.</p>}
          {apply.error && (
            <p className="error-text" role="alert">
              {apply.error.message}
            </p>
          )}
          {entries.length > 0 && (
            <div className="button-row">
              <button
                type="button"
                className="button primary"
                disabled={ticked.length === 0 || unnamed || busy || reading > 0 || compare.isPending || apply.isPending}
                onClick={() =>
                  apply.mutate(
                    ticked.map(({ preview, name, folder }) => ({
                      id: preview.id,
                      playlistId: preview.playlistId ?? null,
                      name,
                      folder,
                    })),
                  )
                }
              >
                {apply.isPending ? 'Saving...' : `Save ${plural(ticked.length, 'playlist')}`}
              </button>
              <button type="button" className="button" onClick={onClose}>
                Cancel
              </button>
            </div>
          )}
        </>
      )}
    </dialog>
  )
}
