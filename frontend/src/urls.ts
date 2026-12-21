import { useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'
import { useLocation } from 'react-router'
import { api, type Playlist } from './api'

/** The first part of the address for a playlist that isn't in a folder. Folder names can't start with "_". */
export const NO_FOLDER = '_'

/**
 * A name as one part of an address: lowercase, accents dropped, spaces and any character other than
 * letters, digits, "-", "_", "." and "( )" turned into "_", with repeats collapsed.
 */
export function slug(text: string, fallback: string): string {
  const value = text
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9\-_.()]+/g, '_')
    .replace(/_+/g, '_')
    .replace(/^_+|_+$/g, '')
  // "." and ".." on their own mean "this folder" and "the folder above" in an address.
  return value && value !== '.' && value !== '..' ? value : fallback
}

/** The address of every playlist, unique even when two names only differ in punctuation. */
export function playlistPaths(playlists: Pick<Playlist, 'id' | 'folder' | 'name'>[]): Map<string, string> {
  const paths = new Map<string, string>()
  const taken = new Set<string>()
  // The oldest playlist keeps the plain address, so addresses don't change when one is added.
  const oldestFirst = [...playlists].sort((a, b) => Number(a.id) - Number(b.id))
  for (const playlist of oldestFirst) {
    const folder = playlist.folder ? slug(playlist.folder, 'folder') : NO_FOLDER
    const name = slug(playlist.name, 'playlist')
    let path = `/${folder}/${name}`
    if (taken.has(path)) path = `/${folder}/${name}-${playlist.id}`
    taken.add(path)
    paths.set(playlist.id, path)
  }
  return paths
}

/** Which playlist an address is for, in any case. Null when none is. */
export function findPlaylistId(paths: Map<string, string>, folder: string, name: string): string | null {
  const wanted = `/${folder}/${name}`.toLowerCase()
  for (const [id, path] of paths) if (path === wanted) return id
  return null
}

export function usePlaylistPaths(): Map<string, string> | undefined {
  const { data } = useQuery({ queryKey: ['library', 'playlists'], queryFn: api.playlists })
  return data ? playlistPaths(data) : undefined
}

/** Builds the address of a playlist from its id. */
export function usePlaylistPath(): (id: string) => string {
  const paths = usePlaylistPaths()
  return (id) => paths?.get(id) ?? `/playlist/${id}`
}

/** Where a playlist page's back link goes: the page the playlist was opened from. */
export interface BackTo {
  label: string
  to: string
}

/** Link state that makes the playlist page's back link say "Back to <label>". `to` defaults to this page. */
export function useBackState(label: string, to?: string): { back: BackTo } {
  const { pathname, hash } = useLocation()
  return { back: { label, to: to ?? pathname + hash } }
}

/**
 * For an address ending in #<prefix>-<id>: returns the id and, once `ready`, scrolls to the element
 * with that id. Runs again on every click of such a link, even when already on the page.
 */
export function useScrollToHash(prefix: string, ready: boolean): string | null {
  const { hash, key } = useLocation()
  const match = new RegExp(`^#${prefix}-(.+)$`).exec(hash)
  const id = match ? decodeURIComponent(match[1]) : null
  useEffect(() => {
    if (id === null || !ready) return
    const frame = requestAnimationFrame(() =>
      document.getElementById(`${prefix}-${id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' }),
    )
    return () => cancelAnimationFrame(frame)
  }, [prefix, id, ready, key])
  return id
}
