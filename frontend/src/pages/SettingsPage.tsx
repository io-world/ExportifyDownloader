import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent, type ReactNode } from 'react'
import { api, type PathInfo, type PathSetting, type SettingsValues } from '../api'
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
  /** A file or folder path: shows Browse and the full path. */
  browse?: boolean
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
  { key: 'CookiesFile', label: 'Cookies file', hint: 'Path to your exported YouTube cookies.', type: 'text', browse: true },
  {
    key: 'CookiesFromBrowser',
    label: 'Use cookies from a browser',
    hint: 'Browser name such as edge or firefox. Leave empty to use the cookies file.',
    type: 'text',
  },
  {
    key: 'FfmpegPath',
    label: 'FFmpeg folder',
    hint: 'The folder with ffmpeg.exe. Leave empty to use the one Windows finds.',
    type: 'text',
    browse: true,
  },
  {
    key: 'KeepLogsDays',
    label: 'Keep logs for (days)',
    hint: 'Older download logs are deleted once a day. 0 keeps them for good.',
    type: 'number',
    min: 0,
    max: 3650,
  },
  {
    key: 'ForceRedownload',
    label: 'Redo tracks that are already downloaded',
    hint: 'Normally off. While on, every run goes through the whole playlist again.',
    type: 'checkbox',
  },
]

const FIELDS = [...MAIN, ...ADVANCED]

/** The longer explanation behind each setting's "?" button. Matches the Settings section of USER_GUIDE.md. */
const TIPS: Record<string, string> = {
  DownloadEnabled:
    'When off, a download only finds YouTube Music matches and marks songs "Ready to download", without downloading MP3s. Turn it back on to download them. Default: on.',
  Limit:
    'Stops each playlist\'s download after this many songs. Useful for trying out a new playlist. 0 means no limit. Default: 0.',
  DurationTolerance:
    'How far a YouTube result\'s length can be from the Spotify song\'s length. Lower avoids wrong versions such as extended mixes, but finds fewer matches. Raise it if many songs say "No match found". Up to 120. Default: 10.',
  IdOrder:
    'Which songs a download works on first: new songs first and retries last, first to last or last to first in the playlist, or the order in the Exportify file. Default: new tracks first, retries last.',
  LimitRate:
    'The fastest a download may go, such as 4M for 4 MB per second or 500K for 500 KB per second. A limit makes YouTube less likely to slow you down. Empty means no limit. Default: 4M.',
  SearchResults:
    'How many YouTube Music results are compared for each song. More can find hard songs, but each search takes longer. 1 to 50. Default: 6.',
  SleepInterval:
    'With the longest pause, sets the wait before each song downloads. Each wait is a random length between the two, which keeps YouTube from limiting you. Default: 10.',
  MaxSleepInterval: "The upper end of the wait before each song downloads. Can't be less than the shortest pause. Default: 35.",
  SleepRequests:
    'A short wait between each request to YouTube. Raise it if songs keep ending up as "Will retry". Default: 1.1.',
  ThrottledRate:
    'If a download slows down below this speed, it reconnects, for example 50K for 50 KB per second. Default: 50K.',
  CookiesFile:
    'The path to a YouTube cookies file exported from your browser. Cookies let YouTube treat downloads as coming from your account, which helps when it limits you or asks you to sign in. If this and "Use cookies from a browser" are both empty, the app uses "music youtube cookies.txt" in the project folder when it exists.',
  CookiesFromBrowser:
    'A browser name such as edge, firefox or chrome, to read cookies from that browser directly. Used instead of the cookies file.',
  FfmpegPath:
    'The folder containing ffmpeg.exe and ffprobe.exe, which turn downloads into MP3s. Leave empty to use the FFmpeg Windows finds on its own (on PATH).',
  KeepLogsDays:
    'How many days the app keeps the logs of its jobs (app_ and run_ files in run_logs). Once a day, and when you press Clean up now, older ones are deleted. Other files in run_logs are never touched. 0 keeps them for good. Default: 30.',
  ForceRedownload:
    "Downloads every song again, even ones you already have. Leave it off except for a one-off redo, because while it's on every download goes through the whole playlist again. Default: off.",
}

/** Browse for a file or folder on this PC, and the full path the setting points at. */
function PathField({
  setting,
  label,
  value,
  info,
  input,
  onChange,
}: {
  setting: PathSetting
  label: string
  value: string
  info: PathInfo | undefined
  input: ReactNode
  onChange: (value: string) => void
}) {
  const browse = useMutation({
    mutationFn: () => api.browseSetting(setting, value),
    onSuccess: ({ path }) => {
      if (path) onChange(path)
    },
  })
  return (
    <>
      <div className="field-row">
        {input}
        <button
          type="button"
          className="button"
          aria-label={`Browse for the ${label.toLowerCase()}`}
          disabled={browse.isPending}
          onClick={() => browse.mutate()}
        >
          {browse.isPending ? 'Choosing...' : 'Browse...'}
        </button>
      </div>
      {browse.isPending && <p className="muted">A Windows window is open to choose it. It may be behind the browser.</p>}
      {browse.error && <p className="error-text">{browse.error.message}</p>}
      {info && (info.path || info.note) && (
        <p className={info.ok ? 'full-path' : 'full-path warning-text'}>
          {info.path && (
            <>
              Full path: <code>{info.path}</code>{' '}
            </>
          )}
          {info.note}
        </p>
      )}
    </>
  )
}

/** A "?" button that shows a setting's longer explanation on hover, focus or tap. */
function Tip({ id, label, text }: { id: string; label: string; text: string }) {
  return (
    <span className="tip">
      <button type="button" className="tip-button" aria-label={`More about ${label}`} aria-describedby={id}>
        ?
      </button>
      <span role="tooltip" id={id} className="tip-text">
        {text}
      </span>
    </span>
  )
}

/** The values this project ships with. Folder and cookie settings are personal, so they're left out. */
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
  KeepLogsDays: 30,
  ForceRedownload: false,
}

export function SettingsPage() {
  const { data, error, isPending } = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  if (isPending) return <p className="notice">Loading settings...</p>
  if (error) return <p className="notice error-text">{error.message}</p>
  return (
    <>
      <SettingsForm initial={data.settings} />
      <LibrarySection />
    </>
  )
}

function SettingsForm({ initial }: { initial: SettingsValues }) {
  // Numbers stay as typed text until saving, so a field can be cleared while editing.
  const [draft, setDraft] = useState<SettingsValues>(initial)
  const [restored, setRestored] = useState(false)
  const queryClient = useQueryClient()
  const pathValues = {
    CookiesFile: String(draft.CookiesFile ?? ''),
    CookiesFromBrowser: String(draft.CookiesFromBrowser ?? ''),
    FfmpegPath: String(draft.FfmpegPath ?? ''),
  }
  const paths = useQuery({
    queryKey: ['setting-paths', pathValues],
    queryFn: () => api.settingPaths(pathValues),
    placeholderData: (previous) => previous,
  })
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
  else if (restored) message = 'Defaults filled in. Press Save settings to keep them. Folder and cookie settings were not changed.'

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
      const options = field.options ?? {}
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
      if (field.browse) {
        const setting = field.key as PathSetting
        control = (
          <PathField
            setting={setting}
            label={field.label}
            value={String(value)}
            info={paths.data?.[setting]}
            input={control}
            onChange={(path) => change(field.key, path)}
          />
        )
      }
    }
    return (
      <div key={field.key} className={field.type === 'checkbox' ? 'setting check' : 'setting'}>
        <div className="setting-label">
          <label htmlFor={id}>{field.label}</label>
          {TIPS[field.key] && <Tip id={`${id}-tip`} label={field.label} text={TIPS[field.key]} />}
        </div>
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
          <p className="muted">Changes apply to the next job you start.</p>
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
