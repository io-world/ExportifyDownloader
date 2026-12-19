import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { audioUrl, type Track } from './api'

interface PlayerState {
  track: Track | null
  playlistId: string
  playing: boolean
  time: number
  duration: number
  volume: number
  error: string
  hasPrevious: boolean
  hasNext: boolean
  play: (playlistId: string, tracks: Track[], key: string) => void
  toggle: () => void
  /** Stop and hide the player until another track is played. */
  close: () => void
  step: (offset: number) => void
  seek: (seconds: number) => void
  setVolume: (volume: number) => void
}

const PlayerContext = createContext<PlayerState | null>(null)

function savedVolume(): number {
  const value = Number(localStorage.getItem('volume') ?? 0.8)
  return value >= 0 && value <= 1 ? value : 0.8
}

export function PlayerProvider({ children }: { children: ReactNode }) {
  const audio = useRef<HTMLAudioElement>(null)
  const [playlistId, setPlaylistId] = useState('')
  const [queue, setQueue] = useState<Track[]>([])
  const [index, setIndex] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [time, setTime] = useState(0)
  const [duration, setDuration] = useState(0)
  const [volume, setVolumeState] = useState(savedVolume)
  const [error, setError] = useState('')

  const track = queue[index] ?? null
  const source = track ? audioUrl(playlistId, track.key) : undefined

  function start() {
    audio.current?.play().catch((reason: DOMException) => {
      // Switching tracks quickly aborts the earlier play(); that isn't a failure.
      if (reason.name !== 'AbortError') setError("This file couldn't be played.")
    })
  }

  useEffect(() => {
    if (!source) return
    setError('')
    setTime(0)
    setDuration(0)
    start()
  }, [source])

  useEffect(() => {
    if (audio.current) audio.current.volume = volume
  }, [volume])

  function toggle() {
    if (!audio.current) return
    if (audio.current.paused) start()
    else audio.current.pause()
  }

  const value: PlayerState = {
    track,
    playlistId,
    playing,
    time,
    duration,
    volume,
    error,
    hasPrevious: index > 0,
    hasNext: index < queue.length - 1,
    play: (id, tracks, key) => {
      if (id === playlistId && track?.key === key) {
        toggle()
        return
      }
      setPlaylistId(id)
      setQueue(tracks)
      setIndex(tracks.findIndex((item) => item.key === key))
    },
    toggle,
    close: () => {
      // Removing the source alone doesn't stop audio that has already loaded.
      audio.current?.pause()
      setQueue([])
      setIndex(0)
    },
    step: (offset) => {
      if (queue[index + offset]) setIndex(index + offset)
    },
    seek: (seconds) => {
      if (audio.current) audio.current.currentTime = seconds
      setTime(seconds)
    },
    setVolume: (next) => {
      localStorage.setItem('volume', String(next))
      setVolumeState(next)
    },
  }

  return (
    <PlayerContext value={value}>
      {children}
      <audio
        ref={audio}
        src={source}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onTimeUpdate={(event) => setTime(event.currentTarget.currentTime)}
        onLoadedMetadata={(event) => setDuration(event.currentTarget.duration)}
        onEnded={() => value.step(1)}
        onError={() => setError("This file couldn't be played.")}
      />
    </PlayerContext>
  )
}

export function usePlayer(): PlayerState {
  const player = useContext(PlayerContext)
  if (!player) throw new Error('usePlayer needs PlayerProvider')
  return player
}
