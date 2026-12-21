import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router'
import { api, coverUrl, type PlaylistWithTracks, type Track } from '../api'
import { FixTrackDialog, type FixTarget } from '../components/FixTrackDialog'
import { CollapsibleSection } from '../components/CollapsibleSection'
import { ReviewList } from '../components/ReviewList'
import { RetryFailedButton } from '../components/PlaylistCard'
import { StatusBadge } from '../components/StatusBadge'
import { useStartJobs } from '../jobs'
import { usePlaylistPath } from '../urls'

const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? '' : 's'}`

const REASONS: Partial<Record<Track['status'], string>> = {
  missing: 'Marked as downloaded, but the file is gone. The next download gets it again.',
  retry: 'YouTube was limiting requests or the network failed. The next download tries again.',
}

export function AttentionPage() {
  const { data, error, isPending } = useQuery({
    queryKey: ['library', 'attention'],
    queryFn: api.attention,
  })
  const settings = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  const start = useStartJobs()
  const queryClient = useQueryClient()
  const [fixing, setFixing] = useState<FixTarget | null>(null)
  const pathOf = usePlaylistPath()
  // A link such as #playlist-12 (from a playlist's "need attention") opens and scrolls to that playlist.
  const { hash } = useLocation()
  const target = /^#playlist-(.+)$/.exec(hash)?.[1]
  const targetId = target ? decodeURIComponent(target) : null
  useEffect(() => {
    if (targetId === null || !data) return
    const frame = requestAnimationFrame(() =>
      document.getElementById(`playlist-${targetId}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' }),
    )
    return () => cancelAnimationFrame(frame)
  }, [targetId, data])
  const retry = useMutation({
    mutationFn: ({ playlistId, track }: FixTarget) => api.updateTrack(playlistId, track.key, { action: 'retry' }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['library'] }),
  })

  if (isPending) return <p className="notice">Loading...</p>
  if (error) return <p className="notice error-text">{error.message}</p>

  function matchWithAi(group: PlaylistWithTracks) {
    const count = group.counts.unresolved ?? 0
    const message = `Search again with AI for ${count} unmatched songs in "${group.name}"? Songs that can't be matched for free are sent to Claude, which spends your Anthropic API credit.`
    if (window.confirm(message)) start.mutate({ kind: 'match_ai', ids: [group.id] })
  }

  const problem = start.error ?? retry.error
  // Grouped by folder, like the Playlists page.
  const folders = new Map<string, PlaylistWithTracks[]>()
  for (const group of data) folders.set(group.folder, [...(folders.get(group.folder) ?? []), group])
  return (
    <>
      <header className="page-header">
        <div>
          <h1>Needs attention</h1>
          <p className="muted">Tracks that couldn't be matched or downloaded.</p>
        </div>
      </header>
      {data.length === 0 && <p className="notice">Nothing to fix. Every track that was tried has downloaded.</p>}
      {problem && (
        <p className="error-text" role="alert">
          {problem.message}
        </p>
      )}
      <ReviewList />
      {[...folders].map(([folder, groups]) => {
        const songs = groups.reduce((sum, group) => sum + group.attention, 0)
        return (
          <CollapsibleSection
            key={folder}
            storageKey={`attention/${folder}`}
            open={groups.some((group) => group.id === targetId)}
            title={folder || 'Other playlists'}
            summary={`${plural(songs, 'song')} in ${plural(groups.length, 'playlist')}`}
          >
            {groups.map((group) => (
              <CollapsibleSection
                key={group.id}
                level={3}
                storageKey={`attention/playlist/${group.id}`}
                id={`playlist-${group.id}`}
                to={pathOf(group.id)}
                open={group.id === targetId}
                title={group.name}
                summary={plural(group.attention, 'song')}
                action={
                  <div className="button-row">
                    <Link to={pathOf(group.id)} className="button quiet">
                      Open playlist
                    </Link>
                    <RetryFailedButton playlist={group} />
                    {(group.counts.unresolved ?? 0) > 0 && (
                      <>
                        <button
                          type="button"
                          className="button"
                          disabled={start.isPending}
                          title="Search YouTube and YouTube Music more widely for the songs with no match, without downloading"
                          onClick={() => start.mutate({ kind: 'match', ids: [group.id] })}
                        >
                          Search again
                        </button>
                        <button
                          type="button"
                          className="button"
                          disabled={start.isPending || !settings.data?.aiKeySet}
                          title={
                            settings.data && !settings.data.aiKeySet
                              ? 'Add ANTHROPIC_API_KEY to the .env file first'
                              : undefined
                          }
                          onClick={() => matchWithAi(group)}
                        >
                          Search again with AI
                        </button>
                      </>
                    )}
                  </div>
                }
              >
                <div className="attention-grid">
                  {group.tracks.map((track) => (
                    <article key={track.key} className="attention-card">
                      {track.image ? <img src={coverUrl(track.image)} alt="" loading="lazy" /> : <span />}
                      <div>
                        <h3>{track.title}</h3>
                        <p className="artist">{track.artist}</p>
                        <StatusBadge status={track.status} />
                        <p className="reason" title={track.error}>
                          {REASONS[track.status] ?? track.error}
                        </p>
                        <div className="button-row">
                          <button
                            type="button"
                            className="button"
                            aria-label={`Choose a match for ${track.title}`}
                            onClick={() => setFixing({ playlistId: group.id, track })}
                          >
                            Choose match
                          </button>
                          {(track.status === 'error' || track.status === 'unresolved') && (
                            <button
                              type="button"
                              className="button quiet"
                              aria-label={`Try ${track.title} again`}
                              title="Clears the problem so the next download searches for it again"
                              disabled={retry.isPending}
                              onClick={() => retry.mutate({ playlistId: group.id, track })}
                            >
                              Try again
                            </button>
                          )}
                        </div>
                      </div>
                    </article>
                  ))}
                </div>
              </CollapsibleSection>
            ))}
          </CollapsibleSection>
        )
      })}
      {fixing && <FixTrackDialog target={fixing} onClose={() => setFixing(null)} />}
    </>
  )
}
