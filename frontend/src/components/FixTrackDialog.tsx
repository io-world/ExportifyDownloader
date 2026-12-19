import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { api, formatTime, type Track } from '../api'
import { useJobs } from '../jobs'
import { Icon } from './Icon'
import { StatusBadge } from './StatusBadge'

export interface FixTarget {
  playlistId: string
  track: Track
}

interface Choice {
  url: string
  title?: string
  duration?: number | null
}

export function FixTrackDialog({ target, onClose }: { target: FixTarget; onClose: () => void }) {
  const { playlistId, track } = target
  const dialog = useRef<HTMLDialogElement>(null)
  const [query, setQuery] = useState(`${track.artist} ${track.title}`)
  const [link, setLink] = useState('')
  const { busy } = useJobs()
  const queryClient = useQueryClient()
  const search = useMutation({ mutationFn: api.search })
  const save = useMutation({
    mutationFn: (choice: Choice) => api.updateTrack(playlistId, track.key, { action: 'link', ...choice }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['library'] })
      onClose()
    },
  })

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  function submitSearch(event: FormEvent) {
    event.preventDefault()
    search.mutate(query)
  }

  function submitLink(event: FormEvent) {
    event.preventDefault()
    save.mutate({ url: link })
  }

  function difference(duration: number | null): string {
    if (duration === null || track.durationSeconds === null) return ''
    const delta = Math.abs(duration - track.durationSeconds)
    return delta === 0 ? 'same length' : `${delta < 60 ? `${delta}s` : formatTime(delta)} different`
  }

  return (
    <dialog
      ref={dialog}
      className="dialog"
      aria-labelledby="fix-title"
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
    >
      <header>
        <div>
          <h2 id="fix-title">{track.title}</h2>
          <p>
            {track.artist} · {formatTime(track.durationSeconds)}
          </p>
        </div>
        <button type="button" className="icon-button" aria-label="Close" onClick={onClose}>
          <Icon name="close" />
        </button>
      </header>
      <p>
        <StatusBadge status={track.status} /> {track.error}
      </p>
      {track.youtubeUrl && (
        <p>
          Current match:{' '}
          <a href={track.youtubeUrl} target="_blank" rel="noreferrer">
            {track.matchTitle || track.youtubeUrl}
          </a>
        </p>
      )}
      {busy && <p className="notice">A job is running, so searching is off until it finishes. You can still paste a link below.</p>}

      <form onSubmit={submitSearch}>
        <label htmlFor="fix-search">Search YouTube</label>
        <div className="field-row">
          <input id="fix-search" value={query} onChange={(event) => setQuery(event.target.value)} required />
          <button type="submit" className="button" disabled={busy || search.isPending}>
            {search.isPending ? 'Searching...' : 'Search'}
          </button>
        </div>
      </form>
      <div aria-live="polite">
        {search.isPending && <p className="muted">This can take up to a minute.</p>}
        {search.error && <p className="error-text">{search.error.message}</p>}
        {search.data?.length === 0 && <p>No results. Try a shorter search or paste a link below.</p>}
      </div>
      <ul className="results">
        {search.data?.map((result) => (
          <li key={result.url}>
            <div>
              <a href={result.url} target="_blank" rel="noreferrer">
                {result.title || result.url}
              </a>
              <span className="muted">
                {[result.channel, formatTime(result.duration), difference(result.duration)].filter(Boolean).join(' · ')}
              </span>
            </div>
            <button
              type="button"
              className="button"
              aria-label={`Use ${result.title}`}
              disabled={save.isPending}
              onClick={() => save.mutate(result)}
            >
              Use this
            </button>
          </li>
        ))}
      </ul>

      <form onSubmit={submitLink}>
        <label htmlFor="fix-link">Or paste a YouTube link</label>
        <div className="field-row">
          <input
            id="fix-link"
            type="url"
            placeholder="https://music.youtube.com/watch?v=..."
            value={link}
            onChange={(event) => setLink(event.target.value)}
            required
          />
          <button type="submit" className="button" disabled={save.isPending}>
            Use link
          </button>
        </div>
      </form>
      {save.error && (
        <p className="error-text" role="alert">
          {save.error.message}
        </p>
      )}
      <p className="muted">The track is saved as "Ready to download". Press Download on its playlist to get it.</p>
    </dialog>
  )
}
