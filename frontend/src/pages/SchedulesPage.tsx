import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Fragment, useEffect, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { api, type JobKind, type Playlist, type Schedule, type ScheduleFields, type Timing } from '../api'
import { Icon } from '../components/Icon'
import { usePageTitle } from '../title'
import { useBackState, usePlaylistPaths } from '../urls'

const JOBS: Record<JobKind, string> = {
  download: 'Download',
  find: 'Find matches',
  retry_failed: 'Retry failed songs',
  match: 'Search again',
  match_ai: 'Search again with AI',
  tags: 'Refresh tags',
}

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

const when = new Intl.DateTimeFormat(undefined, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })
const showTime = (value: string) => when.format(new Date(value))

/** A timing in words, such as "Daily at 03:00" or "Mon, Wed at 22:00". */
export function describeTiming(timing: Timing): string {
  if (timing.every === 'hours') return timing.hours === 1 ? 'Every hour' : `Every ${timing.hours} hours`
  if (timing.every === 'day') return `Daily at ${timing.time}`
  const days = timing.days.length === 7 ? 'Every day' : timing.days.map((day) => DAYS[day]).join(', ')
  return `${days} at ${timing.time}`
}

/** The schedule's playlists, each a link to its page. A playlist that was removed shows as plain text. */
function PlaylistNames({ schedule, playlists }: { schedule: Schedule; playlists: Playlist[] }) {
  const paths = usePlaylistPaths()
  const back = useBackState('Schedules')
  if (schedule.all) return <>All playlists</>
  const byId = new Map(playlists.map((playlist) => [playlist.id, playlist.name.replaceAll('_', ' ')]))
  return (
    <>
      {schedule.playlistIds.map((id, index) => {
        const name = byId.get(id)
        const path = paths?.get(id)
        return (
          <Fragment key={id}>
            {index > 0 && ', '}
            {name && path ? (
              <Link to={path} state={back}>
                {name}
              </Link>
            ) : (
              'a removed playlist'
            )}
          </Fragment>
        )
      })}
    </>
  )
}

const BLANK: ScheduleFields = {
  name: '',
  kind: 'download',
  all: true,
  playlistIds: [],
  timing: { every: 'day', time: '03:00' },
  paused: false,
}

export function SchedulesPage() {
  const schedules = useQuery({ queryKey: ['schedules'], queryFn: api.schedules, refetchInterval: 30_000 })
  const playlists = useQuery({ queryKey: ['library', 'playlists'], queryFn: api.playlists })
  const settings = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  const [editing, setEditing] = useState<Schedule | 'new' | null>(null)
  usePageTitle('Schedules')

  if (schedules.isPending || playlists.isPending) return <p className="notice">Loading schedules...</p>
  if (schedules.error) return <p className="notice error-text">{schedules.error.message}</p>

  return (
    <>
      <header className="page-header">
        <div>
          <h1>Schedules</h1>
          <p className="muted">
            Run jobs on their own, on a timetable. Schedules run while the app is open. If it's closed at the time, that
            run is skipped.
          </p>
        </div>
        <button type="button" className="button primary" onClick={() => setEditing('new')}>
          <Icon name="add" /> New schedule
        </button>
      </header>
      {schedules.data.length === 0 && (
        <p className="notice">
          No schedules yet. For example, make one that downloads all playlists every day at 03:00, so new songs you add
          in Spotify arrive overnight.
        </p>
      )}
      <div className="schedule-list">
        {schedules.data.map((schedule) => (
          <ScheduleCard
            key={schedule.id}
            schedule={schedule}
            playlists={playlists.data ?? []}
            onEdit={() => setEditing(schedule)}
          />
        ))}
      </div>
      {editing && (
        <ScheduleDialog
          schedule={editing === 'new' ? null : editing}
          playlists={playlists.data ?? []}
          aiKeySet={settings.data?.aiKeySet ?? false}
          onClose={() => setEditing(null)}
        />
      )}
    </>
  )
}

function ScheduleCard({ schedule, playlists, onEdit }: { schedule: Schedule; playlists: Playlist[]; onEdit: () => void }) {
  const queryClient = useQueryClient()
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['schedules'] })
  const runNow = useMutation({ mutationFn: () => api.runSchedule(schedule.id), onSuccess: refresh })
  const pause = useMutation({
    mutationFn: () => {
      const { id, nextRun, lastRun, ...fields } = schedule
      void nextRun
      void lastRun
      return api.saveSchedule({ ...fields, paused: !schedule.paused }, id)
    },
    onSuccess: refresh,
  })
  const remove = useMutation({ mutationFn: () => api.deleteSchedule(schedule.id), onSuccess: refresh })
  const problem = runNow.error ?? pause.error ?? remove.error
  const last = schedule.lastRun

  return (
    <article className={schedule.paused ? 'schedule-card paused' : 'schedule-card'}>
      <div className="schedule-main">
        <h2>
          {schedule.name} {schedule.paused && <span className="badge">Paused</span>}
        </h2>
        <p>
          <strong>{JOBS[schedule.kind]}</strong> · <PlaylistNames schedule={schedule} playlists={playlists} />
        </p>
        <p className="muted">
          {describeTiming(schedule.timing)}
          {schedule.nextRun && ` · next: ${showTime(schedule.nextRun)}`}
        </p>
        <p className="muted">
          {last
            ? `Last run: ${showTime(last.at)}${last.manual ? ' (Run now)' : ''}, ${last.queued} ${last.queued === 1 ? 'job' : 'jobs'} queued${last.skipped ? `, ${last.skipped} removed playlists skipped` : ''}`
            : 'Hasn\u2019t run yet'}
        </p>
        {runNow.isSuccess && <p className="success-text">Queued. See Downloads.</p>}
        {problem && <p className="error-text">{problem.message}</p>}
      </div>
      <div className="button-row">
        <button type="button" className="button" disabled={runNow.isPending} onClick={() => runNow.mutate()}>
          Run now
        </button>
        <button type="button" className="button" disabled={pause.isPending} onClick={() => pause.mutate()}>
          {schedule.paused ? 'Resume' : 'Pause'}
        </button>
        <button type="button" className="button" onClick={onEdit}>
          Edit
        </button>
        <button
          type="button"
          className="button quiet"
          disabled={remove.isPending}
          onClick={() => window.confirm(`Delete the schedule "${schedule.name}"?`) && remove.mutate()}
        >
          Delete
        </button>
      </div>
    </article>
  )
}

function ScheduleDialog({
  schedule,
  playlists,
  aiKeySet,
  onClose,
}: {
  schedule: Schedule | null
  playlists: Playlist[]
  aiKeySet: boolean
  onClose: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const queryClient = useQueryClient()
  const [fields, setFields] = useState<ScheduleFields>(() => {
    if (!schedule) return BLANK
    const { id, nextRun, lastRun, ...rest } = schedule
    void id
    void nextRun
    void lastRun
    return rest
  })
  // Each kind of timing keeps its own values, so switching back and forth doesn't lose them.
  const [hours, setHours] = useState(fields.timing.every === 'hours' ? fields.timing.hours : 6)
  const [time, setTime] = useState(fields.timing.every === 'hours' ? '03:00' : fields.timing.time)
  const [days, setDays] = useState<number[]>(fields.timing.every === 'week' ? fields.timing.days : [6])
  const save = useMutation({
    mutationFn: (values: ScheduleFields) => api.saveSchedule(values, schedule?.id),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['schedules'] })
      onClose()
    },
  })

  useEffect(() => {
    const element = dialog.current
    element?.showModal()
    return () => element?.close()
  }, [])

  const change = (part: Partial<ScheduleFields>) => setFields((current) => ({ ...current, ...part }))
  const every = fields.timing.every

  function timing(): Timing {
    if (every === 'hours') return { every, hours }
    if (every === 'day') return { every, time }
    return { every, days, time }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    const name = fields.name.trim() || `${JOBS[fields.kind]}: ${describeTiming(timing()).toLowerCase()}`
    save.mutate({ ...fields, name, timing: timing() })
  }

  function togglePlaylist(id: string, on: boolean) {
    change({ playlistIds: on ? [...fields.playlistIds, id] : fields.playlistIds.filter((value) => value !== id) })
  }

  const folders = new Map<string, Playlist[]>()
  for (const playlist of playlists) folders.set(playlist.folder, [...(folders.get(playlist.folder) ?? []), playlist])

  return (
    <dialog
      ref={dialog}
      className="dialog schedule-dialog"
      aria-labelledby="schedule-title"
      onCancel={(event) => {
        event.preventDefault()
        onClose()
      }}
    >
      <header>
        <h2 id="schedule-title">{schedule ? 'Edit schedule' : 'New schedule'}</h2>
        <button type="button" className="icon-button" aria-label="Close" onClick={onClose}>
          <Icon name="close" />
        </button>
      </header>
      <form onSubmit={submit} className="schedule-form">
        <label>
          Name
          <input
            value={fields.name}
            maxLength={80}
            placeholder="For example: Nightly download"
            onChange={(event) => change({ name: event.target.value })}
          />
        </label>
        <label>
          Job
          <select value={fields.kind} onChange={(event) => change({ kind: event.target.value as JobKind })}>
            {Object.entries(JOBS).map(([kind, label]) => (
              <option key={kind} value={kind} disabled={kind === 'match_ai' && !aiKeySet}>
                {label}
                {kind === 'match_ai' && !aiKeySet ? ' (add ANTHROPIC_API_KEY to .env first)' : ''}
              </option>
            ))}
          </select>
        </label>
        {fields.kind === 'find' && (
          <p className="muted">Saves YouTube Music matches without downloading. Pair it with a Download schedule later.</p>
        )}
        {fields.kind === 'match' && <p className="muted">A wider search for songs that came back No match found.</p>}
        {fields.kind === 'match_ai' && (
          <p className="warning-text">Each run sends songs that can't be matched for free to Claude, which spends your Anthropic API credit.</p>
        )}

        <fieldset>
          <legend>Playlists</legend>
          <label className="check-row">
            <input type="checkbox" checked={fields.all} onChange={(event) => change({ all: event.target.checked })} />
            All playlists, including ones you add later
          </label>
          {!fields.all && (
            <div className="playlist-checklist">
              {[...folders].map(([folder, items]) => (
                <div key={folder}>
                  <p className="muted">{folder || 'Other playlists'}</p>
                  {items.map((playlist) => (
                    <label key={playlist.id} className="check-row">
                      <input
                        type="checkbox"
                        checked={fields.playlistIds.includes(playlist.id)}
                        onChange={(event) => togglePlaylist(playlist.id, event.target.checked)}
                      />
                      {playlist.name.replaceAll('_', ' ')}
                    </label>
                  ))}
                </div>
              ))}
            </div>
          )}
        </fieldset>

        <fieldset>
          <legend>When</legend>
          <div className="timing-choice" role="radiogroup" aria-label="How often">
            {(
              [
                ['hours', 'Every few hours'],
                ['day', 'Daily'],
                ['week', 'Weekly'],
              ] as const
            ).map(([value, label]) => (
              <label key={value} className="check-row">
                <input
                  type="radio"
                  name="every"
                  checked={every === value}
                  onChange={() =>
                    change({ timing: value === 'hours' ? { every: value, hours } : value === 'day' ? { every: value, time } : { every: value, days, time } })
                  }
                />
                {label}
              </label>
            ))}
          </div>
          {every === 'hours' ? (
            <label>
              Every how many hours
              <input type="number" min={1} max={168} required value={hours} onChange={(event) => setHours(Number(event.target.value))} />
            </label>
          ) : (
            <>
              {every === 'week' && (
                <div className="day-toggles" role="group" aria-label="Days of the week">
                  {DAYS.map((label, day) => (
                    <button
                      key={label}
                      type="button"
                      className="day-toggle"
                      aria-pressed={days.includes(day)}
                      onClick={() => setDays(days.includes(day) ? days.filter((d) => d !== day) : [...days, day].sort())}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              )}
              <label>
                At
                <input type="time" required value={time} onChange={(event) => setTime(event.target.value)} />
              </label>
            </>
          )}
          <p className="muted">Runs: {describeTiming(timing())}, on this PC's clock.</p>
        </fieldset>

        {save.error && (
          <p className="error-text" role="alert">
            {save.error.message}
          </p>
        )}
        <div className="button-row">
          <button
            type="submit"
            className="button primary"
            disabled={save.isPending || (!fields.all && fields.playlistIds.length === 0) || (every === 'week' && days.length === 0)}
          >
            {save.isPending ? 'Saving...' : 'Save schedule'}
          </button>
          <button type="button" className="button" onClick={onClose}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  )
}
