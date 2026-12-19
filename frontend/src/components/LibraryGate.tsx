import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, type ReactNode } from 'react'
import { api, LIBRARY_PROBLEM } from '../api'
import { BackupList } from './LibrarySection'

/** Shows the app, or a restore screen when the library database is missing or damaged. */
export function LibraryGate({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient()
  const { data, error, isPending } = useQuery({ queryKey: ['library-status'], queryFn: api.library })
  const startNew = useMutation({ mutationFn: api.newLibrary, onSuccess: () => queryClient.invalidateQueries() })

  useEffect(() => {
    const recheck = () => queryClient.invalidateQueries({ queryKey: ['library-status'] })
    window.addEventListener(LIBRARY_PROBLEM, recheck)
    return () => window.removeEventListener(LIBRARY_PROBLEM, recheck)
  }, [queryClient])

  if (isPending) return <p className="notice">Loading...</p>
  if (error && !data) return <p className="notice error-text">{error.message}</p>
  if (data.state === 'ok') return children

  function confirmNew() {
    if (window.confirm('Start with an empty library? Only do this if you have never used the app before.')) startNew.mutate()
  }

  return (
    <section>
      <h1>{data.state === 'missing' ? "Your library wasn't found" : 'Your library is damaged'}</h1>
      <p>
        {data.backups.length > 0
          ? 'Your MP3s are fine. Restore the newest backup to get your playlists and matches back.'
          : 'Your MP3s are fine, but there are no backups to restore.'}
      </p>
      <p className="muted">
        {data.message} {data.state === 'damaged' && 'The damaged file is kept when you restore.'}
      </p>
      {data.oldCsvFiles > 0 && (
        <p className="notice">
          You have {data.oldCsvFiles} playlist CSV files from before the library database. To bring them in, close the app
          and run: <code>python -m exportify_downloader.scripts.migrate_to_db</code>
        </p>
      )}
      <BackupList backups={data.backups} />
      {data.state === 'missing' && data.backups.length === 0 && data.oldCsvFiles === 0 && (
        <button type="button" className="button" disabled={startNew.isPending} onClick={confirmNew}>
          Start a new library
        </button>
      )}
      {startNew.error && <p className="error-text">{startNew.error.message}</p>}
    </section>
  )
}
