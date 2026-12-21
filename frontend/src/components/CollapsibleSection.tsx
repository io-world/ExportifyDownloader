import { useEffect, useId, useState, type ReactNode } from 'react'
import { Link } from 'react-router'
import { Icon } from './Icon'

interface Props {
  /** Identifies the section so it stays open or closed between visits. */
  storageKey: string
  title: string
  summary: string
  /** Shown next to the title, outside the toggle button. */
  action?: ReactNode
  /** 3 for a section inside another one, such as a playlist inside a folder. */
  level?: 2 | 3
  /** Lets a link jump to the section, as #id. */
  id?: string
  /** Opens the section even if it was collapsed, such as when a link points into it. */
  open?: boolean
  /** Makes the title a link to this address; then only the arrow collapses and expands. */
  to?: string
  /** Link state for `to`, such as where the playlist page's back link should go. */
  linkState?: unknown
  children: ReactNode
}

export function CollapsibleSection({
  storageKey,
  title,
  summary,
  action,
  level = 2,
  id,
  open = false,
  to,
  linkState,
  children,
}: Props) {
  const Heading = level === 3 ? 'h3' : 'h2'
  const key = `collapsed:${storageKey}`
  const [collapsed, setCollapsed] = useState(() => !open && localStorage.getItem(key) === '1')
  const contentId = useId()

  useEffect(() => {
    if (!open) return
    localStorage.removeItem(key)
    setCollapsed(false)
  }, [open, key])

  function toggle() {
    if (collapsed) localStorage.removeItem(key)
    else localStorage.setItem(key, '1')
    setCollapsed(!collapsed)
  }

  return (
    <section id={id} className={level === 3 ? 'subsection' : undefined}>
      <div className="section-header">
        {to ? (
          <Heading className="section-linked">
            <button
              type="button"
              className="section-chevron"
              aria-expanded={!collapsed}
              aria-controls={contentId}
              aria-label={`${collapsed ? 'Expand' : 'Collapse'} ${title}`}
              onClick={toggle}
            >
              <Icon name="chevron" />
            </button>
            <Link to={to} state={linkState}>
              {title}
            </Link>
            <span className="section-summary">{summary}</span>
          </Heading>
        ) : (
          <Heading>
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
          </Heading>
        )}
        {action}
      </div>
      <div id={contentId} hidden={collapsed}>
        {!collapsed && children}
      </div>
    </section>
  )
}
