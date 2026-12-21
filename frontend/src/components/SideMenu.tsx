import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, NavLink } from 'react-router'
import { api } from '../api'
import { useJobs } from '../jobs'
import { useOutdatedCount } from '../pages/VersionsPage'
import { Icon, type IconName } from './Icon'

const LINKS: { to: string; label: string; icon: IconName }[] = [
  { to: '/', label: 'Playlists', icon: 'grid' },
  { to: '/attention', label: 'Needs attention', icon: 'alert' },
  { to: '/downloads', label: 'Downloads', icon: 'download' },
  { to: '/schedules', label: 'Schedules', icon: 'clock' },
  { to: '/exportify', label: 'Exportify files', icon: 'file' },
]

export function SideMenu() {
  const [open, setOpen] = useState(false)
  const { active, queue, connected } = useJobs()
  const playlists = useQuery({ queryKey: ['library', 'playlists'], queryFn: api.playlists })
  const attention = playlists.data?.reduce((sum, playlist) => sum + playlist.attention, 0) ?? 0
  const outdated = useOutdatedCount()

  return (
    <>
      <button
        type="button"
        className="menu-toggle"
        aria-expanded={open}
        aria-controls="side-menu"
        aria-label={open ? 'Close menu' : 'Open menu'}
        onClick={() => setOpen(!open)}
      >
        <Icon name={open ? 'close' : 'menu'} />
      </button>
      {open && <div className="menu-backdrop" onClick={() => setOpen(false)} />}
      <aside id="side-menu" className={open ? 'side-menu open' : 'side-menu'}>
        <p className="brand">
          <img src="/icon.svg" alt="" width="32" height="32" /> Crate
        </p>
        <nav aria-label="Main menu">
          {LINKS.map((link) => (
            <NavLink key={link.to} to={link.to} end={link.to === '/'} onClick={() => setOpen(false)}>
              <Icon name={link.icon} />
              <span>{link.label}</span>
              {link.to === '/attention' && attention > 0 && <span className="menu-count">{attention}</span>}
              {link.to === '/downloads' && active && <span className="menu-running">Running</span>}
            </NavLink>
          ))}
        </nav>
        {!connected && (
          <p className="menu-status error-text" role="status">
            Not connected. Check that the start_app window is still open.
          </p>
        )}
        {connected && active && (
          <Link
            to="/downloads#log"
            className="menu-status"
            title="Show this job's log on the Downloads page"
            onClick={() => setOpen(false)}
          >
            <strong>{active.name}</strong>
            <span>{active.current || 'Starting...'}</span>
            {queue.length > 0 && <span>{queue.length} more in the queue</span>}
          </Link>
        )}
        <nav className="menu-bottom" aria-label="Settings and help">
          <NavLink to="/settings" onClick={() => setOpen(false)}>
            <Icon name="settings" />
            <span>Settings</span>
          </NavLink>
          <NavLink to="/guide" onClick={() => setOpen(false)}>
            <Icon name="help" />
            <span>Guide</span>
          </NavLink>
          <NavLink to="/versions" onClick={() => setOpen(false)}>
            <Icon name="package" />
            <span>Versions</span>
            {outdated > 0 && (
              <span className="menu-count" title={`${outdated} out of date`}>
                {outdated}
              </span>
            )}
          </NavLink>
        </nav>
      </aside>
    </>
  )
}
