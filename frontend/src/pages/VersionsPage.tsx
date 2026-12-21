import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, type VersionItem } from '../api'
import { useJobs } from '../jobs'
import { usePageTitle } from '../title'

/** How many things are out of date. The side menu shows it next to Versions. */
export function useOutdatedCount(): number {
  const { data } = useQuery({ queryKey: ['versions'], queryFn: () => api.versions(), staleTime: 60 * 60 * 1000 })
  return data?.sections.reduce((sum, section) => sum + section.items.filter((item) => item.outdated).length, 0) ?? 0
}

function State({ item }: { item: VersionItem }) {
  if (item.problem) return <span className="badge badge-error">Missing</span>
  if (item.outdated) return <span className="badge badge-retry">Out of date</span>
  if (item.latest) return <span className="badge badge-downloaded">Up to date</span>
  return null
}

export function VersionsPage() {
  usePageTitle('Versions')
  const queryClient = useQueryClient()
  const { busy } = useJobs()
  const { data, error, isPending, isFetching, refetch } = useQuery({
    queryKey: ['versions'],
    queryFn: () => api.versions(),
    staleTime: 60 * 60 * 1000,
  })
  const checkAgain = useMutation({
    mutationFn: () => api.versions(true),
    onSuccess: (fresh) => queryClient.setQueryData(['versions'], fresh),
  })
  const update = useMutation({
    mutationFn: api.updateYtDlp,
    onSettled: () => refetch(),
  })

  if (isPending) return <p className="notice">Checking versions...</p>
  if (error) return <p className="notice error-text">{error.message}</p>

  const updating = update.isPending || data.updating
  const result = update.data
  return (
    <>
      <header className="page-header">
        <div>
          <h1>Versions</h1>
          <p className="muted">What each part of the app is on, and what's out of date.</p>
        </div>
        <button
          type="button"
          className="button"
          disabled={checkAgain.isPending || isFetching}
          onClick={() => checkAgain.mutate()}
        >
          {checkAgain.isPending ? 'Checking...' : 'Check again'}
        </button>
      </header>
      {!data.checked && (
        <p className="notice">The latest versions couldn't be looked up. Check your internet connection, then Check again.</p>
      )}
      {checkAgain.error && <p className="error-text">{checkAgain.error.message}</p>}
      {data.sections.map((section) => (
        <section key={section.title}>
          <h2>{section.title}</h2>
          {section.note && <p className="muted">{section.note}</p>}
          <div className="table-wrap">
            <table className="table versions-table">
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Installed</th>
                  <th scope="col">Latest</th>
                  <th scope="col">
                    <span className="visually-hidden">State</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {section.items.map((item) => (
                  <tr key={item.name}>
                    <td>
                      <strong>{item.name}</strong>
                      {item.about && <p className="muted">{item.about}</p>}
                    </td>
                    <td>{item.installed}</td>
                    <td>{item.latest ?? '—'}</td>
                    <td>
                      <div className="button-row">
                        <State item={item} />
                        {item.update && (
                          <button
                            type="button"
                            className={item.outdated ? 'button primary' : 'button'}
                            disabled={updating || busy}
                            title={
                              busy
                                ? 'Wait for the current job to finish first'
                                : 'Installs the newest yt-dlp from GitHub, which often has YouTube fixes before a release'
                            }
                            onClick={() => update.mutate()}
                          >
                            {updating ? 'Updating...' : item.outdated ? 'Update' : 'Reinstall newest'}
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {section.items.some((item) => item.update) && (
            <>
              {updating && (
                <p className="notice">Updating yt-dlp. This takes about a minute; downloads wait until it's done.</p>
              )}
              {update.error && <p className="error-text">{update.error.message}</p>}
              {result &&
                (result.ok ? (
                  <p className="notice">
                    {result.before === result.after
                      ? `yt-dlp ${result.after} reinstalled with the newest code from GitHub.`
                      : `yt-dlp updated from ${result.before} to ${result.after}.`}
                  </p>
                ) : (
                  <div className="notice">
                    <p className="error-text">yt-dlp didn't update. The last lines from the installer:</p>
                    <pre className="log">{result.output}</pre>
                  </div>
                ))}
            </>
          )}
        </section>
      ))}
    </>
  )
}
