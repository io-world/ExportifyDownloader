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
  /** Folder and name, such as "Wandy/trap_(wandy)". */
  label: string
  folder: string
  /** Songs in the playlist now; removed ones are counted separately. */
  total: number
  removed: number
  /** When it was last added or updated from an Exportify file (ISO time), or null if never. */
  updatedAt: string | null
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

export type JobKind = 'download' | 'find' | 'retry_failed' | 'match' | 'match_ai' | 'tags'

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

export interface Backup {
  name: string
  madeAt: string
  reason: string
  size: number
}

export interface LibraryStatus {
  state: 'ok' | 'missing' | 'damaged'
  message: string
  backups: Backup[]
}

export interface ScanResult {
  reconnected: number
  stillMissing: number
  toReview: number
  /** Files that no song without an MP3 could use. */
  unknown: string[]
}

export interface ReviewFile {
  id: number
  file: string
  folder: string
  playlistId: string
  playlist: string
  title: string
  artist: string
  image: string
}

export type SettingsValues = Record<string, string | number | boolean>

/** Settings that hold a file or folder path. */
export type PathSetting = 'CookiesFile' | 'FfmpegPath'

/** The full path a file or folder setting points at, and whether it's usable. */
export interface PathInfo {
  path: string
  ok: boolean
  note: string
}

export interface SettingsResponse {
  settings: SettingsValues
  aiKeySet: boolean
}

type TrackUpdate =
  | { action: 'retry' }
  | { action: 'link'; url: string; title?: string; duration?: number | null }

/** Fired when the server says the library database can't be used. */
export const LIBRARY_PROBLEM = 'library-problem'

function errorMessage(detail: unknown): string {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail.map((item) => `${item.loc?.at(-1) ?? 'Value'}: ${item.msg}`).join('. ')
  }
  return 'Something went wrong. Please try again.'
}

export interface VersionItem {
  name: string
  about: string
  installed: string
  /** The newest version online; null when there's nothing to compare or it couldn't be checked. */
  latest: string | null
  outdated?: boolean
  /** Missing or not found. */
  problem?: boolean
  /** The Versions page can update it (yt-dlp). */
  update?: boolean
}

export interface VersionSection {
  title: string
  note?: string
  items: VersionItem[]
}

export interface Versions {
  sections: VersionSection[]
  /** False when no latest version could be looked up, such as when offline. */
  checked: boolean
  updating: boolean
}

export interface UpdateResult {
  ok: boolean
  before: string | null
  after: string | null
  output: string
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
  if (data?.library) window.dispatchEvent(new Event(LIBRARY_PROBLEM))
  if (!response.ok) throw new Error(errorMessage(data?.detail))
  return data as T
}

/** When a schedule runs. Days are 0 (Monday) to 6 (Sunday); times are "HH:MM" on this PC's clock. */
export type Timing =
  | { every: 'hours'; hours: number }
  | { every: 'day'; time: string }
  | { every: 'week'; days: number[]; time: string }

/** The parts of a schedule you choose. */
export interface ScheduleFields {
  name: string
  kind: JobKind
  /** Every playlist when the job runs, including ones added later. */
  all: boolean
  playlistIds: string[]
  timing: Timing
  paused: boolean
}

export interface Schedule extends ScheduleFields {
  id: string
  /** Local time of the next run, or null while paused. */
  nextRun: string | null
  lastRun: { at: string; queued: number; skipped: number; manual: boolean } | null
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
  movePlaylist: (id: string, folder: string) =>
    request<{ id: string; folder: string }>(`/playlists/${encodeURIComponent(id)}/move`, 'POST', { folder }),
  renameFolder: (name: string, newName: string) =>
    request<{ playlists: number }>('/folders/rename', 'POST', { name, newName }),
  exportifyFiles: () => request<ExportifyPlaylist[]>('/exportify'),
  openExportifyFolder: (playlistId?: string) => request('/exportify/open', 'POST', { playlistId: playlistId ?? null }),
  startJobs: (kind: JobKind, playlistIds: string[]) => request('/jobs', 'POST', { kind, playlistIds }),
  schedules: () => request<Schedule[]>('/schedules'),
  versions: (refresh = false) => request<Versions>(`/versions${refresh ? '?refresh=true' : ''}`),
  updateYtDlp: () => request<UpdateResult>('/versions/yt-dlp', 'POST'),
  saveSchedule: (fields: ScheduleFields, id?: string) =>
    id ? request<Schedule>(`/schedules/${id}`, 'PUT', fields) : request<Schedule>('/schedules', 'POST', fields),
  deleteSchedule: (id: string) => request(`/schedules/${id}`, 'DELETE'),
  runSchedule: (id: string) => request<{ queued: number; skipped: number }>(`/schedules/${id}/run`, 'POST'),
  cleanUp: () => request<{ logs: number; folders: number }>('/housekeeping/clean', 'POST'),
  stopJobs: () => request('/jobs/stop', 'POST'),
  library: () => request<LibraryStatus>('/library'),
  makeBackup: () => request<{ name: string }>('/library/backup', 'POST'),
  restoreBackup: (name: string) => request('/library/restore', 'POST', { name }),
  newLibrary: () => request('/library/new', 'POST'),
  scanFiles: () => request<ScanResult>('/library/scan', 'POST'),
  reviews: () => request<ReviewFile[]>('/review'),
  review: (id: number, action: 'use' | 'ignore') => request(`/review/${id}`, 'POST', { action }),
  settings: () => request<SettingsResponse>('/settings'),
  saveSettings: (settings: SettingsValues) => request<SettingsResponse>('/settings', 'PUT', settings),
  browseSetting: (setting: PathSetting, value: string) =>
    request<{ path: string | null }>('/settings/browse', 'POST', { setting, value }),
  settingPaths: (values: { CookiesFile: string; CookiesFromBrowser: string; FfmpegPath: string }) =>
    request<Record<PathSetting, PathInfo>>('/settings/paths', 'POST', values),
}

export const exportUrl = '/api/library/export'

export const exportifyFileUrl = (id: number) => `/api/exportify/${id}`

/** A copy of a file added from exportify.app. */
export interface ExportifyFile {
  id: number
  filename: string
  importedAt: string
  songs: number
  size: number
  /** Where the copy is, relative to the project, such as "playlists/_exportify/Wandy/trap_(wandy)/....csv". */
  path: string
}

export interface ExportifyPlaylist {
  playlistId: string
  name: string
  folder: string
  path: string
  files: ExportifyFile[]
}

/** Stands in for a playlist id when the player plays a file under review. */
export const REVIEW = 'review'

export const audioUrl = (playlistId: string, key: string) =>
  playlistId === REVIEW ? `/api/review/${key}/audio` : `/api/audio/${playlistId}/${encodeURIComponent(key)}`

/** Spotify serves the same cover at 300px, which is plenty for a grid. */
export const coverUrl = (url: string) => url.replace('ab67616d0000b273', 'ab67616d00001e02')

export function formatTime(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return '-:--'
  const whole = Math.floor(seconds)
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`
}
