import type { Playlist } from '../api'

export interface FolderChoice {
  folder: string
  /** True while the user is typing a new folder's name into `folder`. */
  newFolder: boolean
}

const NEW_FOLDER = '/new' // can't clash: folder names never contain a slash

/** Every folder that has a playlist in it. A folder only exists while it holds one. */
export const folderNames = (playlists: Playlist[]) =>
  [...new Set(playlists.map((playlist) => playlist.folder).filter(Boolean))].sort((a, b) => a.localeCompare(b))

interface Props {
  folders: string[]
  value: FolderChoice
  onChange: (value: FolderChoice) => void
  disabled?: boolean
}

/** A folder list with "No folder" and "New folder...", which shows a box for the new name. */
export function FolderPicker({ folders, value, onChange, disabled }: Props) {
  return (
    <>
      <label>
        Folder
        <select
          value={value.newFolder ? NEW_FOLDER : value.folder}
          disabled={disabled}
          onChange={(event) => {
            const newFolder = event.target.value === NEW_FOLDER
            onChange({ newFolder, folder: newFolder ? '' : event.target.value })
          }}
        >
          {folders.map((folder) => (
            <option key={folder}>{folder}</option>
          ))}
          <option value="">No folder</option>
          <option value={NEW_FOLDER}>New folder...</option>
        </select>
      </label>
      {value.newFolder && (
        <label>
          New folder name
          <input
            value={value.folder}
            maxLength={100}
            disabled={disabled}
            autoFocus
            onChange={(event) => onChange({ newFolder: true, folder: event.target.value })}
          />
        </label>
      )}
    </>
  )
}
