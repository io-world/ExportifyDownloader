import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useLocation, useNavigate } from 'react-router'
import { api, type Playlist } from '../api'
import { useJobs } from '../jobs'
import { playlistPaths } from '../urls'
import { FolderPicker, folderNames, type FolderChoice } from './FolderPicker'

/** Moves a playlist to another folder. Its MP3s move on disk too, so the app and Explorer match. */
export function MoveToFolder({ playlist }: { playlist: Playlist }) {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const location = useLocation()
  const { busy } = useJobs()
  const { data: playlists = [] } = useQuery({ queryKey: ['library', 'playlists'], queryFn: api.playlists })
  const [choice, setChoice] = useState<FolderChoice>({ folder: playlist.folder, newFolder: false })
  const move = useMutation({
    mutationFn: (folder: string) => api.movePlaylist(playlist.id, folder),
    onSuccess: async (moved) => {
      setChoice({ folder: moved.folder, newFolder: false })
      await queryClient.invalidateQueries({ queryKey: ['library'] })
      // The address names the folder, so follow the playlist to its new one.
      const fresh = queryClient.getQueryData<Playlist[]>(['library', 'playlists'])
      const path = fresh && playlistPaths(fresh).get(playlist.id)
      // Keep the link state, so the back link still goes where it did.
      if (path) navigate(path, { replace: true, state: location.state })
    },
  })

  const target = choice.folder.trim()
  const changed = choice.newFolder ? target !== '' : target !== playlist.folder

  return (
    <form
      className="filters"
      onSubmit={(event) => {
        event.preventDefault()
        move.mutate(target)
      }}
    >
      <FolderPicker
        folders={folderNames(playlists)}
        value={choice}
        onChange={(value) => {
          move.reset()
          setChoice(value)
        }}
        disabled={move.isPending}
      />
      <div className="move-actions">
        <button type="submit" className="button" disabled={!changed || busy || move.isPending}>
          {move.isPending ? 'Moving...' : 'Move'}
        </button>
        {busy && changed && <p className="muted">Wait for the download to finish first.</p>}
        {move.isSuccess && !changed && <p className="muted">Moved to {move.data.folder || 'No folder'}.</p>}
        {move.error && (
          <p className="error-text" role="alert">
            {move.error.message}
          </p>
        )}
      </div>
    </form>
  )
}
