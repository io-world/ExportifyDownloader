import { useState } from 'react'
import { Icon } from './components/Icon'

export type View = 'albums' | 'table'

/** The album/table choice, shared by every page and remembered between visits. */
export function useView(): [View, (view: View) => void] {
  const [view, setView] = useState<View>(() => (localStorage.getItem('view') === 'table' ? 'table' : 'albums'))
  return [
    view,
    (next) => {
      localStorage.setItem('view', next)
      setView(next)
    },
  ]
}

export function ViewToggle({ view, onChange }: { view: View; onChange: (view: View) => void }) {
  return (
    <div className="view-toggle" role="group" aria-label="View">
      <button type="button" aria-pressed={view === 'albums'} onClick={() => onChange('albums')}>
        <Icon name="grid" /> Albums
      </button>
      <button type="button" aria-pressed={view === 'table'} onClick={() => onChange('table')}>
        <Icon name="table" /> Table
      </button>
    </div>
  )
}
