import { useMutation, useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { api, type JobEvent, type JobKind } from './api'

interface JobsState extends Omit<JobEvent, 'reset'> {
  busy: boolean
  connected: boolean
}

const EMPTY: JobsState = {
  active: null,
  queue: [],
  finished: [],
  lines: [],
  stopping: false,
  busy: false,
  connected: true,
}
const MAX_LINES = 2000

const JobsContext = createContext<JobsState>(EMPTY)

export function JobsProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState(EMPTY)
  const queryClient = useQueryClient()
  const progress = useRef('')

  useEffect(() => {
    const source = new EventSource('/api/jobs/events')
    source.onmessage = (message) => {
      const { reset, ...event } = JSON.parse(message.data) as JobEvent
      setState((previous) => ({
        ...event,
        lines: reset ? event.lines : [...previous.lines, ...event.lines].slice(-MAX_LINES),
        busy: event.active !== null || event.queue.length > 0,
        connected: true,
      }))
      // Reload playlists only when a track or job actually finished.
      const { active } = event
      const next = `${active?.id}/${active?.done}/${active?.problems}`
      if (progress.current && progress.current !== next) {
        void queryClient.invalidateQueries({ queryKey: ['library'] })
      }
      progress.current = next
    }
    source.onerror = () => setState((previous) => ({ ...previous, connected: false }))
    return () => source.close()
  }, [queryClient])

  return <JobsContext value={state}>{children}</JobsContext>
}

export const useJobs = () => useContext(JobsContext)

export function useStartJobs() {
  return useMutation({
    mutationFn: ({ kind, ids }: { kind: JobKind; ids: string[] }) => api.startJobs(kind, ids),
  })
}
