import { useId, useState, type ReactNode } from 'react'
import { Icon } from './Icon'

interface Props {
  /** Identifies the section so it stays open or closed between visits. */
  storageKey: string
  title: string
  summary: string
  /** Shown next to the title, outside the toggle button. */
  action?: ReactNode
  children: ReactNode
}

export function CollapsibleSection({ storageKey, title, summary, action, children }: Props) {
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
      <div className="section-header">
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
        {action}
      </div>
      <div id={contentId} hidden={collapsed}>
        {!collapsed && children}
      </div>
    </section>
  )
}
