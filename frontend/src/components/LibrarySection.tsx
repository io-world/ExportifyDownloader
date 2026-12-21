import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router'
import { api, exportUrl, type Backup } from '../api'
import { useJobs } from '../jobs'

const REASONS: Record<string, string> = {
  daily: 'Daily',
  manual: 'Made by you',
  'before-import': 'Before an import',
  'before-restore': 'Before a restore',
  'before-scan': 'Before finding moved files',
  'after-move': 'After moving from CSV files',
}

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`

export function BackupList({ backups, disabled }: { backups: Backup[]; disabled?: boolean }) {
  const queryClient = useQueryClient()
  const restore = useMutation({
    mutationFn: api.restoreBackup,
    onSuccess: () => queryClient.invalidateQueries(),
  })

  function confirmRestore(backup: Backup) {
    const when = new Date(backup.madeAt).toLocaleString()
    const message = `Go back to the library from ${when}? Playlists, matches and statuses return to how they were then. Your MP3s aren't changed, and the library you have now is kept.`
    if (window.confirm(message)) restore.mutate(backup.name)
  }

  return (
    <>
      <p role="status" className={restore.error ? 'error-text' : 'success-text'}>
        {restore.error?.message ?? (restore.isSuccess ? 'Library restored.' : '')}
      </p>
      {backups.length === 0 ? (
        <p className="muted">There are no backups yet.</p>
      ) : (
        <ul className="backup-list">
          {backups.map((backup) => (
            <li key={backup.name}>
              <div>
                <strong>{new Date(backup.madeAt).toLocaleString()}</strong>
                <span className="muted">
                  {REASONS[backup.reason] ?? backup.reason} · {(backup.size / 1_000_000).toFixed(1)} MB
                </span>
              </div>
              <button
                type="button"
                className="button"
                aria-label={`Restore the backup from ${new Date(backup.madeAt).toLocaleString()}`}
                disabled={disabled || restore.isPending}
                onClick={() => confirmRestore(backup)}
              >
                Restore
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

export function LibrarySection() {
  const queryClient = useQueryClient()
  const { busy } = useJobs()
  const library = useQuery({ queryKey: ['library-status'], queryFn: api.library })
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['library-status'] })
  const backup = useMutation({ mutationFn: api.makeBackup, onSuccess: refresh })
  const clean = useMutation({ mutationFn: api.cleanUp })
  const scan = useMutation({
    mutationFn: api.scanFiles,
    onSuccess: () => {
      refresh()
      return queryClient.invalidateQueries({ queryKey: ['library'] })
    },
  })

  function run(action: { mutate: () => void }) {
    backup.reset()
    scan.reset()
    clean.reset()
    action.mutate()
  }

  const problem = backup.error ?? scan.error ?? clean.error
  const found = scan.data
  return (
    <section aria-labelledby="library-heading">
      <h2 id="library-heading">Library and backups</h2>
      <p className="muted">
        A backup is made every day you use the app, and before every import, restore or file search. They're saved in the
        project's backups folder.
      </p>
      <div className="button-row">
        <button type="button" className="button" disabled={backup.isPending} onClick={() => run(backup)}>
          {backup.isPending ? 'Backing up...' : 'Back up now'}
        </button>
        <button
          type="button"
          className="button"
          disabled={busy || scan.isPending}
          title={busy ? 'Wait for the current job to finish first' : 'Use this after moving or renaming MP3s or folders'}
          onClick={() => run(scan)}
        >
          {scan.isPending ? 'Looking for files...' : 'Find moved files'}
        </button>
        <button
          type="button"
          className="button"
          disabled={clean.isPending}
          title="Delete logs older than the days set under Advanced, and empty leftover download folders"
          onClick={() => run(clean)}
        >
          {clean.isPending ? 'Cleaning up...' : 'Clean up now'}
        </button>
        <a className="button" href={exportUrl} download>
          Export to CSV
        </a>
      </div>
      <div role="status">
        {problem && <p className="error-text">{problem.message}</p>}
        {backup.isSuccess && <p className="success-text">Backup saved.</p>}
        {clean.data && (
          <p className="success-text">
            Deleted {count(clean.data.logs, 'old log', 'old logs')} and{' '}
            {count(clean.data.folders, 'empty folder', 'empty folders')}.
          </p>
        )}
        {found && (
          <>
            <p className="success-text">
              {count(found.reconnected, 'file', 'files')} reconnected, {found.stillMissing} still missing,{' '}
              {found.toReview} to review.{' '}
              {found.toReview > 0 && <Link to="/attention">Review them</Link>}
            </p>
            {found.unknown.length > 0 && (
              <details>
                <summary>{count(found.unknown.length, 'extra file', 'extra files')} no song needs</summary>
                <ul className="file-list">
                  {found.unknown.map((path) => (
                    <li key={path}>{path}</li>
                  ))}
                </ul>
              </details>
            )}
          </>
        )}
      </div>
      <details>
        <summary>Restore a backup{library.data ? ` (${library.data.backups.length})` : ''}</summary>
        {busy && <p className="notice">A job is running. Stop it or wait for it to finish before restoring.</p>}
        {library.error && <p className="error-text">{library.error.message}</p>}
        {library.data && <BackupList backups={library.data.backups} disabled={busy} />}
      </details>
    </section>
  )
}
