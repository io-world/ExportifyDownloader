export type Status = 'downloaded' | 'missing' | 'resolved' | 'unresolved' | 'error' | 'retry' | 'new'

export interface Track {
  key: string
  title: string
  artist: string
  album: string
  image: string
  durationSeconds: number | null
  addedAt: string
  status: Status
  /** Taken out of the playlist on Spotify since an earlier export. */
  removed: boolean
  youtubeUrl: string
  matchTitle: string
  error: string
}

export interface Playlist {
  id: string
  name: string
  folder: string
  /** Songs in the playlist now; removed ones are counted separately. */
  total: number
  removed: number
  counts: Partial<Record<Status, number>>
  attention: number
  covers: string[]
}

export interface PlaylistWithTracks extends Playlist {
  tracks: Track[]
}

export interface SearchResult {
  title: string
  channel: string
  duration: number | null
  url: string
}

export type JobKind = 'download' | 'match' | 'match_ai'

export interface Job {
  id: number
  kind: JobKind
  label: string
  playlistId: string
  name: string
  current: string
  done: number
  problems: number
}

export interface FinishedJob extends Job {
  result: 'finished' | 'stopped' | 'limited' | 'failed'
  note: string
}

export interface LogLine {
  n: number
  text: string
}

export interface JobEvent {
  active: Job | null
  queue: Job[]
  finished: FinishedJob[]
  lines: LogLine[]
  stopping: boolean
  reset: boolean
}

export interface ImportSong {
  title: string
  artist: string
}

export type ImportPreview = { id: string; file: string } & (
  | { kind: 'problem'; problem: string; suggestedName?: undefined; playlistId?: undefined; mostRemoved?: undefined; fromZip?: undefined }
  | {
      kind: 'new' | 'update' | 'same'
      fromZip: boolean
      total: number
      suggestedName: string
      playlistId: string | null
      added: ImportSong[]
      removed: ImportSong[]
      mostRemoved: boolean
    }
)

export interface ImportItem {
  id: string
  playlistId: string | null
  name: string
  folder: string
}

export type ImportResult = { id: string; name: string } & (
  | { ok: false; error: string }
  | { ok: true; playlistId: string; isNew: boolean; added: number; removed: number }
)

export type SettingsValues = Record<string, string | number | boolean>

export interface SettingsResponse {
  settings: SettingsValues
  aiKeySet: boolean
}

type TrackUpdate =
  | { action: 'retry' }
  | { action: 'link'; url: string; title?: string; duration?: number | null }

function errorMessage(detail: unknown): string {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail.map((item) => `${item.loc?.at(-1) ?? 'Value'}: ${item.msg}`).join('. ')
  }
  return 'Something went wrong. Please try again.'
}

async function request<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const isFile = body instanceof File
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body === undefined || isFile ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined || isFile ? body : JSON.stringify(body),
    })
  } catch {
    throw new Error("Can't reach the app. Check that the start_app window is still open.")
  }
  const data = await response.json().catch(() => null)
  if (!response.ok) throw new Error(errorMessage(data?.detail))
  return data as T
}

const trackPath = (playlistId: string, key: string) => `${playlistId}/tracks/${encodeURIComponent(key)}`

export const api = {
  playlists: () => request<Playlist[]>('/playlists'),
  playlist: (id: string) => request<PlaylistWithTracks>(`/playlists/${encodeURIComponent(id)}`),
  attention: () => request<PlaylistWithTracks[]>('/attention'),
  search: (query: string) => request<SearchResult[]>(`/search?q=${encodeURIComponent(query)}`),
  updateTrack: (playlistId: string, key: string, update: TrackUpdate) =>
    request<Track>(`/playlists/${trackPath(playlistId, key)}`, 'PATCH', update),
  readImport: (file: File) =>
    request<ImportPreview[]>(`/import/files?name=${encodeURIComponent(file.name)}`, 'POST', file),
  compareImport: (id: string, playlistId: string | null) =>
    request<ImportPreview>('/import/compare', 'POST', { id, playlistId }),
  applyImport: (items: ImportItem[]) => request<ImportResult[]>('/import/apply', 'POST', { items }),
  startJobs: (kind: JobKind, playlistIds: string[]) => request('/jobs', 'POST', { kind, playlistIds }),
  stopJobs: () => request('/jobs/stop', 'POST'),
  settings: () => request<SettingsResponse>('/settings'),
  saveSettings: (settings: SettingsValues) => request<SettingsResponse>('/settings', 'PUT', settings),
}

export const audioUrl = (playlistId: string, key: string) => `/api/audio/${playlistId}/${encodeURIComponent(key)}`

/** Spotify serves the same cover at 300px, which is plenty for a grid. */
export const coverUrl = (url: string) => url.replace('ab67616d0000b273', 'ab67616d00001e02')

export function formatTime(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return '-:--'
  const whole = Math.floor(seconds)
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`
}
