import { useMutation } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { Link, useLocation } from 'react-router'
import { api, type FinishedJob, type Job, type JobKind } from '../api'
import { useJobs } from '../jobs'
import { usePageTitle } from '../title'
import { useBackState, usePlaylistPaths } from '../urls'

const RESULTS: Record<FinishedJob['result'], string> = {
  finished: 'Finished',
  stopped: 'Stopped',
  limited: 'Stopped early',
  failed: 'Failed',
}

/** What a job's count means: songs downloaded, matched or tagged. */
const doneWord = (kind: JobKind) =>
  kind === 'tags' ? 'tagged' : kind === 'find' || kind === 'match' || kind === 'match_ai' ? 'matched' : 'done'

/** A job's playlist name, as a link to the playlist. A playlist that was removed shows as plain text. */
function PlaylistName({ job }: { job: Job }) {
  const paths = usePlaylistPaths()
  const back = useBackState('Downloads', '/downloads')
  const path = paths?.get(job.playlistId)
  return path ? (
    <Link to={path} state={back}>
      {job.name}
    </Link>
  ) : (
    <>{job.name}</>
  )
}

export function DownloadsPage() {
  const { active, queue, finished, lines, stopping } = useJobs()
  const stop = useMutation({ mutationFn: api.stopJobs })
  const log = useRef<HTMLPreElement>(null)
  const follow = useRef(true)
  const location = useLocation()
  usePageTitle(active ? `Downloading… ${active.name}` : 'Downloads')

  // The running job in the side menu links to #log: scroll to the log and show its newest lines.
  // location.key changes on every click, so this runs again when already on this page.
  useEffect(() => {
    if (location.hash !== '#log') return
    follow.current = true
    if (log.current) log.current.scrollTop = log.current.scrollHeight
    document.getElementById('log')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }, [location.hash, location.key])

  useEffect(() => {
    if (log.current && follow.current) log.current.scrollTop = log.current.scrollHeight
  }, [lines])

  return (
    <>
      <header className="page-header">
        <div>
          <h1>Downloads</h1>
          <p className="muted">One playlist runs at a time. Pauses between tracks are normal.</p>
        </div>
        {active && (
          <button
            type="button"
            className="button danger"
            disabled={stopping || stop.isPending}
            onClick={() => stop.mutate()}
          >
            {stopping ? 'Stopping...' : queue.length ? 'Stop and clear queue' : 'Stop'}
          </button>
        )}
      </header>
      {stop.error && <p className="error-text">{stop.error.message}</p>}

      {active ? (
        <section className="now-running">
          <p className="muted">{active.label}</p>
          <h2>
            <PlaylistName job={active} />
          </h2>
          <p>{active.current || 'Starting...'}</p>
          <p className="muted">
            {active.done} {doneWord(active.kind)}, {active.problems} with problems
          </p>
        </section>
      ) : (
        <p className="notice">
          Nothing is running. <Link to="/">Pick a playlist</Link> and press Download.
        </p>
      )}

      {queue.length > 0 && (
        <section>
          <h2>Up next</h2>
          <ol>
            {queue.map((job) => (
              <li key={job.id}>
                <PlaylistName job={job} /> <span className="muted">({job.label})</span>
              </li>
            ))}
          </ol>
        </section>
      )}

      <section id="log" className="log-section">
        <h2>Log</h2>
        <pre
          ref={log}
          className="log"
          tabIndex={0}
          aria-label="Download log"
          onScroll={({ currentTarget: box }) => {
            follow.current = box.scrollHeight - box.scrollTop - box.clientHeight < 40
          }}
        >
          {lines.length ? lines.map((line) => line.text).join('\n') : 'The log appears here when something runs.'}
        </pre>
      </section>

      {finished.length > 0 && (
        <section>
          <h2>Finished since the app started</h2>
          <ul className="finished">
            {finished.map((job) => (
              <li key={job.id}>
                <strong>
                  <PlaylistName job={job} />
                </strong>{' '}
                ({job.label}): {RESULTS[job.result]}. {job.done} {doneWord(job.kind)},{' '}
                {job.problems > 0 ? (
                  <Link to={`/attention#playlist-${job.playlistId}`}>{job.problems} with problems</Link>
                ) : (
                  '0 with problems'
                )}
                . {job.result !== 'stopped' && job.note}
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}
