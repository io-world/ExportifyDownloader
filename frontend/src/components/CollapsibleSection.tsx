import { useId, useState, type ReactNode } from 'react'
import { Icon } from './Icon'

interface Props {
  /** Identifies the section so it stays open or closed between visits. */
  storageKey: string
  title: string
  summary: string
  children: ReactNode
}

export function CollapsibleSection({ storageKey, title, summary, children }: Props) {
  const key = `collapsed:${storageKey}`
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(key) === '1')
  const contentId = useId()

  function toggle() {
    if (collapsed) localStorage.removeItem(key)
    else localStorage.setItem(key, '1')
    setCollapsed(!collapsed)
  }

  return (
    <section>
      <h2>
        <button
          type="button"
          className="section-toggle"
          aria-expanded={!collapsed}
          aria-controls={contentId}
          onClick={toggle}
        >
          <Icon name="chevron" />
          {title}
          <span className="section-summary">{summary}</span>
        </button>
      </h2>
      <div id={contentId} hidden={collapsed}>
        {!collapsed && children}
      </div>
    </section>
  )
}
