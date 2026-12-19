import type { Status } from '../api'

export const STATUS_LABELS: Record<Status, string> = {
  downloaded: 'Downloaded',
  resolved: 'Ready to download',
  new: 'Not downloaded',
  unresolved: 'No match found',
  retry: 'Will retry',
  error: 'Failed',
  missing: 'File missing',
}

export function StatusBadge({ status, removed = false }: { status: Status; removed?: boolean }) {
  if (removed) return <span className="badge badge-removed">No longer in playlist</span>
  return <span className={`badge badge-${status}`}>{STATUS_LABELS[status] ?? status}</span>
}
