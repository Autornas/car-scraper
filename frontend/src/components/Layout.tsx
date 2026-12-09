// Every page's frame: the top bar (name, navigation, menu button) and the
// page below it. Admin pages only appear in the navigation for admins; the
// server refuses viewers on them anyway. On phones the navigation becomes a
// bar along the bottom of the screen.
import { Suspense, useEffect } from 'react'
import { NavLink, Outlet } from 'react-router-dom'
import { useMe } from '../api/queries'
import { applyTheme, rememberPrefs } from '../theme'
import { CarIcon, ChartIcon, ListIcon, PanelIcon, StarIcon, TagIcon } from './icons'
import UserMenu from './UserMenu'

const PAGES = [
  { to: '/', label: 'Deals', icon: <CarIcon />, admin: false, end: true },
  { to: '/market', label: 'Market', icon: <ChartIcon />, admin: false, end: false },
  { to: '/admin', label: 'Control', icon: <PanelIcon />, admin: true, end: true },
  { to: '/admin/labels', label: 'Labelling', icon: <TagIcon />, admin: true, end: false },
  { to: '/admin/watchlist', label: 'Watchlist', icon: <StarIcon />, admin: true, end: false },
  { to: '/admin/models', label: 'Models', icon: <ListIcon />, admin: true, end: false },
]

export default function Layout() {
  const me = useMe()

  // the account's settings win over this browser's copy
  useEffect(() => {
    if (!me.data) return
    applyTheme(me.data.prefs.theme)
    rememberPrefs(me.data.prefs)
  }, [me.data])

  if (me.isPending) return <div className="splash" aria-busy="true">Loading…</div>
  if (me.isError) {
    return (
      <div className="splash">
        <h1>Can't open the site</h1>
        <p>{me.error.message}</p>
        <button type="button" onClick={() => me.refetch()}>Try again</button>
      </div>
    )
  }

  const isAdmin = me.data.role === 'admin'
  return (
    <div className="app">
      <header className="topbar">
        <NavLink to="/" className="brand"><CarIcon />Car deals</NavLink>
        <nav className="nav" aria-label="Pages">
          {PAGES.filter((p) => isAdmin || !p.admin).map((p) => (
            <NavLink key={p.to} to={p.to} end={p.end}>
              {p.icon}<span>{p.label}</span>
            </NavLink>
          ))}
        </nav>
        <UserMenu me={me.data} />
      </header>
      <main className="page">
        <Suspense fallback={<p className="muted">Loading…</p>}>
          <Outlet context={me.data} />
        </Suspense>
      </main>
    </div>
  )
}
