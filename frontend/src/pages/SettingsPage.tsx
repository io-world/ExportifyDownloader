import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { api, type SettingsValues } from '../api'
import { LibrarySection } from '../components/LibrarySection'

interface FieldInfo {
  key: string
  label: string
  hint: string
  type: 'number' | 'text' | 'checkbox' | 'select'
  min?: number
  max?: number
  step?: number
  options?: Record<string, string>
}

const MAIN: FieldInfo[] = [
  {
    key: 'DownloadEnabled',
    label: 'Download the audio',
    hint: 'Turn off to only look up matches without downloading.',
    type: 'checkbox',
  },
  {
    key: 'Limit',
    label: 'Tracks per run',
    hint: 'Stop after this many tracks in each playlist. 0 means no limit.',
    type: 'number',
    min: 0,
  },
  {
    key: 'DurationTolerance',
    label: 'Allowed length difference (seconds)',
    hint: 'How far a match can be from the Spotify length. Lower is stricter.',
    type: 'number',
    min: 0,
    max: 120,
  },
  {
    key: 'IdOrder',
    label: 'Download order',
    hint: 'Which tracks to work on first.',
    type: 'select',
    options: {
      priority: 'New tracks first, retries last',
      ascending: 'First to last',
      descending: 'Last to first',
      default: 'As listed in the file',
    },
  },
  {
    key: 'LimitRate',
    label: 'Download speed limit',
    hint: 'For example 4M for 4 MB per second. Leave empty for no limit.',
    type: 'text',
  },
]

const ADVANCED: FieldInfo[] = [
  {
    key: 'SearchResults',
    label: 'Search results to check',
    hint: 'How many YouTube Music results to compare for each track.',
    type: 'number',
    min: 1,
    max: 50,
  },
  {
    key: 'SleepInterval',
    label: 'Shortest pause before a download (seconds)',
    hint: 'Pauses help avoid being limited by YouTube.',
    type: 'number',
    min: 0,
    step: 0.1,
  },
  {
    key: 'MaxSleepInterval',
    label: 'Longest pause before a download (seconds)',
    hint: 'Each pause is a random length between the two.',
    type: 'number',
    min: 0,
    step: 0.1,
  },
  {
    key: 'SleepRequests',
    label: 'Pause between requests (seconds)',
    hint: 'Increase this if YouTube keeps limiting you.',
    type: 'number',
    min: 0,
    step: 0.1,
  },
  {
    key: 'ThrottledRate',
    label: 'Slow-download threshold',
    hint: 'Reconnect when the speed drops below this, for example 50K.',
    type: 'text',
  },
  { key: 'CookiesFile', label: 'Cookies file', hint: 'Path to your exported YouTube cookies.', type: 'text' },
  {
    key: 'CookiesFromBrowser',
    label: 'Use cookies from a browser',
    hint: 'Browser name such as edge or firefox. Leave empty to use the cookies file.',
    type: 'text',
  },
  { key: 'FfmpegPath', label: 'FFmpeg folder', hint: 'Leave empty to use the installed one.', type: 'text' },
  { key: 'Playlist', label: 'Playlist for run.bat', hint: 'Not used by this app.', type: 'select' },
  {
    key: 'ForceRedownload',
    label: 'Redo tracks that are already downloaded',
    hint: 'Normally off. While on, every run goes through the whole playlist again.',
    type: 'checkbox',
  },
]

const FIELDS = [...MAIN, ...ADVANCED]

/** The values this project ships with. Playlist, folder and cookie settings are personal, so they're left out. */
const DEFAULTS: SettingsValues = {
  DownloadEnabled: true,
  Limit: 0,
  DurationTolerance: 10,
  IdOrder: 'priority',
  LimitRate: '4M',
  SearchResults: 6,
  SleepInterval: 10,
  MaxSleepInterval: 35,
  SleepRequests: 1.1,
  ThrottledRate: '50K',
  ForceRedownload: false,
}

export function SettingsPage() {
  const { data, error, isPending } = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  const playlists = useQuery({ queryKey: ['library', 'playlists'], queryFn: api.playlists })
  if (isPending || playlists.isPending) return <p className="notice">Loading settings...</p>
  if (error) return <p className="notice error-text">{error.message}</p>
  return (
    <>
      <SettingsForm initial={data.settings} playlists={(playlists.data ?? []).map((playlist) => playlist.label)} />
      <LibrarySection />
    </>
  )
}

function SettingsForm({ initial, playlists }: { initial: SettingsValues; playlists: string[] }) {
  // Numbers stay as typed text until saving, so a field can be cleared while editing.
  const [draft, setDraft] = useState<SettingsValues>(initial)
  const [restored, setRestored] = useState(false)
  const queryClient = useQueryClient()
  const save = useMutation({
    mutationFn: () => {
      const values = { ...draft }
      for (const field of FIELDS) if (field.type === 'number') values[field.key] = Number(values[field.key])
      return api.saveSettings(values)
    },
    onSuccess: (response) => {
      queryClient.setQueryData(['settings'], response)
      setDraft(response.settings)
      setRestored(false)
    },
  })

  function change(key: string, value: string | boolean) {
    save.reset()
    setRestored(false)
    setDraft((previous) => ({ ...previous, [key]: value }))
  }

  function restoreDefaults() {
    save.reset()
    setDraft((previous) => ({ ...previous, ...DEFAULTS }))
    setRestored(true)
  }

  const atDefaults = Object.entries(DEFAULTS).every(([key, value]) => String(draft[key]) === String(value))
  let message = ''
  if (save.error) message = save.error.message
  else if (save.isSuccess) message = 'Settings saved.'
  else if (restored) message = 'Defaults filled in. Press Save settings to keep them. Playlist, folder and cookie settings were not changed.'

  function submit(event: FormEvent) {
    event.preventDefault()
    save.mutate()
  }

  const renderField = (field: FieldInfo) => {
    const id = `setting-${field.key}`
    const shared = { id, 'aria-describedby': `${id}-hint` }
    const value = draft[field.key]
    let control
    if (field.type === 'checkbox') {
      control = (
        <input
          {...shared}
          type="checkbox"
          checked={Boolean(value)}
          onChange={(event) => change(field.key, event.target.checked)}
        />
      )
    } else if (field.type === 'select') {
      let options = field.options ?? {}
      if (field.key === 'Playlist') {
        const names = value && !playlists.includes(String(value)) ? [String(value), ...playlists] : playlists
        options = { '': 'All playlists', ...Object.fromEntries(names.map((name) => [name, name.replaceAll('_', ' ')])) }
      }
      control = (
        <select {...shared} value={String(value)} onChange={(event) => change(field.key, event.target.value)}>
          {Object.entries(options).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      )
    } else {
      control = (
        <input
          {...shared}
          type={field.type}
          min={field.min}
          max={field.max}
          step={field.step}
          required={field.type === 'number'}
          value={String(value)}
          onChange={(event) => change(field.key, event.target.value)}
        />
      )
    }
    return (
      <div key={field.key} className={field.type === 'checkbox' ? 'setting check' : 'setting'}>
        <label htmlFor={id}>{field.label}</label>
        {control}
        <p id={`${id}-hint`} className="muted">
          {field.hint}
        </p>
      </div>
    )
  }

  return (
    <form onSubmit={submit}>
      <header className="page-header">
        <div>
          <h1>Settings</h1>
          <p className="muted">Changes apply to the next job you start, and to run.bat.</p>
        </div>
        <div className="button-row">
          <button
            type="button"
            className="button"
            disabled={atDefaults || save.isPending}
            title={atDefaults ? 'Already using the defaults' : undefined}
            onClick={restoreDefaults}
          >
            Restore defaults
          </button>
          <button type="submit" className="button primary" disabled={save.isPending}>
            {save.isPending ? 'Saving...' : 'Save settings'}
          </button>
        </div>
      </header>
      <p role="status" className={save.error ? 'error-text' : 'success-text'}>
        {message}
      </p>
      <div className="settings-grid">{MAIN.map(renderField)}</div>
      <details>
        <summary>Advanced</summary>
        <div className="settings-grid">{ADVANCED.map(renderField)}</div>
      </details>
    </form>
  )
}
