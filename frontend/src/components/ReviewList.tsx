import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, coverUrl, REVIEW, type ReviewFile, type Track } from '../api'
import { usePlayer } from '../player'

/** The player works with tracks, so a file under review is played as one. */
const asTrack = (file: ReviewFile): Track => ({
  key: String(file.id),
  title: file.file,
  artist: `Could be for ${file.playlist}`,
  album: '',
  image: file.image,
  durationSeconds: null,
  addedAt: '',
  status: 'downloaded',
  removed: false,
  youtubeUrl: '',
  matchTitle: '',
  error: '',
})

export function ReviewList() {
  const { data } = useQuery({ queryKey: ['library', 'review'], queryFn: api.reviews })
  const player = usePlayer()
  const queryClient = useQueryClient()
  const decide = useMutation({
    mutationFn: ({ id, action }: { id: number; action: 'use' | 'ignore' }) => api.review(id, action),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['library'] }),
  })
  if (!data?.length) return null
  const tracks = data.map(asTrack)

  return (
    <section aria-labelledby="review-heading">
      <div className="section-header">
        <h2 id="review-heading">
          Files to review <span className="muted">({data.length})</span>
        </h2>
      </div>
      <p className="muted">
        These files are in your folders, but the songs they seem to be aren't marked as downloaded. Listen, then decide.
      </p>
      {decide.error && (
        <p className="error-text" role="alert">
          {decide.error.message}
        </p>
      )}
      <div className="attention-grid">
        {data.map((file) => {
          const playing = player.playing && player.playlistId === REVIEW && player.track?.key === String(file.id)
          return (
            <article key={file.id} className="attention-card">
              {file.image ? <img src={coverUrl(file.image)} alt="" loading="lazy" /> : <span />}
              <div>
                <h3>{file.title}</h3>
                <p className="artist">
                  {file.artist} · {file.playlist}
                </p>
                <p className="reason" title={`${file.folder}/${file.file}`}>
                  {file.folder}/{file.file}
                </p>
                <div className="button-row">
                  <button
                    type="button"
                    className="button"
                    aria-label={`${playing ? 'Pause' : 'Play'} ${file.file}`}
                    onClick={() => player.play(REVIEW, tracks, String(file.id))}
                  >
                    {playing ? 'Pause' : 'Play'}
                  </button>
                  <button
                    type="button"
                    className="button"
                    aria-label={`Use ${file.file} for ${file.title}`}
                    disabled={decide.isPending}
                    onClick={() => decide.mutate({ id: file.id, action: 'use' })}
                  >
                    Use this file
                  </button>
                  <button
                    type="button"
                    className="button quiet"
                    aria-label={`Ignore ${file.file}`}
                    title="Leaves the file where it is and stops asking about it"
                    disabled={decide.isPending}
                    onClick={() => decide.mutate({ id: file.id, action: 'ignore' })}
                  >
                    Ignore
                  </button>
                </div>
              </div>
            </article>
          )
        })}
      </div>
    </section>
  )
}
