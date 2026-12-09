// The round button in the top bar: Profile, Settings and Help, plus links to
// the old pages while the new app grows. Ported from web/usermenu.py.
import { useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from 'react'
import { useSavePrefs } from '../api/queries'
import type { Me } from '../api/client'
import type { Theme } from '../theme'
import Dialog from './Dialog'
import { ExternalIcon, GearIcon, HelpIcon, LogoutIcon, UserIcon } from './icons'

const SIGN_IN: Record<Me['auth'], { name: string; note: string }> = {
  local: { name: 'This PC only', note: 'The site only answers on this PC, so there is nothing to sign out of.' },
  tailscale: { name: 'Tailscale', note: 'To sign out, log out of Tailscale on this device.' },
  cloudflare: { name: 'Cloudflare Access', note: '' },
}
const ROLE_TEXT = {
  admin: 'Runs the scrapers, edits the watchlist and the model list, and labels cars.',
  viewer: 'Browses the deals and prices. Scraping and settings are run by an admin.',
}
const THEMES: { value: Theme; label: string }[] = [
  { value: 'auto', label: 'Auto' }, { value: 'light', label: 'Light' }, { value: 'dark', label: 'Dark' },
]

type Open = 'menu' | 'profile' | 'settings' | 'help' | null

function displayName(me: Me) {
  return me.auth === 'local' ? 'You, on this PC' : me.email
}

function initial(me: Me) {
  const ch = [...me.email].find((c) => /[\p{L}\p{N}]/u.test(c))
  return me.auth === 'local' || !ch ? null : ch.toUpperCase()
}

function telegramState(me: Me) {
  if (!me.alerts) return null
  if (!me.alerts.telegram) return 'Not set up (add a bot token to data/secrets.toml).'
  if (me.alerts.deals) return 'On: a message for each new deal that fits the watchlist.'
  return 'Set up, but deal alerts are off in config.toml ([alerts] deals).'
}

export default function UserMenu({ me }: { me: Me }) {
  const [open, setOpen] = useState<Open>(null)
  const wrap = useRef<HTMLDivElement>(null)
  const button = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const isAdmin = me.role === 'admin'
  const menuOpen = open === 'menu'

  // close on a click outside or Escape; first item takes focus on opening
  useEffect(() => {
    if (!menuOpen) return
    menu.current?.querySelector<HTMLElement>('[role=menuitem]')?.focus()
    const onClick = (e: MouseEvent) => {
      if (!wrap.current?.contains(e.target as Node)) setOpen(null)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { setOpen(null); button.current?.focus() }
    }
    document.addEventListener('click', onClick)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('click', onClick)
      document.removeEventListener('keydown', onKey)
    }
  }, [menuOpen])

  // arrow keys move between the menu's items
  function onMenuKey(e: ReactKeyboardEvent) {
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') return
    const items = [...(menu.current?.querySelectorAll<HTMLElement>('[role=menuitem]') ?? [])]
    const i = items.indexOf(document.activeElement as HTMLElement)
    items[(i + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length]?.focus()
    e.preventDefault()
  }

  const signIn = SIGN_IN[me.auth]
  const telegram = telegramState(me)

  return (
    <div className="usermenu" ref={wrap}>
      <button ref={button} type="button" className="usermenu-btn" aria-haspopup="menu"
        aria-expanded={menuOpen} aria-controls="usermenu-pop" title="Menu: profile, settings, help"
        onClick={() => setOpen(menuOpen ? null : 'menu')}>
        {initial(me) ?? <UserIcon />}
      </button>

      {menuOpen && (
        <div className="usermenu-pop" id="usermenu-pop" role="menu" ref={menu} onKeyDown={onMenuKey}>
          <div className="usermenu-who">
            <b>{displayName(me)}</b>
            <span className="pill">{isAdmin ? 'Admin' : 'Viewer'}</span>
          </div>
          <button type="button" role="menuitem" onClick={() => setOpen('profile')}><UserIcon />Profile</button>
          <button type="button" role="menuitem" onClick={() => setOpen('settings')}><GearIcon />Settings</button>
          <div className="sep" role="separator" />
          {isAdmin && <a role="menuitem" href="/admin"><ExternalIcon />Old control page</a>}
          <a role="menuitem" href={isAdmin ? '/report' : '/'}><ExternalIcon />Old deals report</a>
          <div className="sep" role="separator" />
          <button type="button" role="menuitem" onClick={() => setOpen('help')}><HelpIcon />Help</button>
          {me.auth === 'cloudflare' && (
            <a role="menuitem" href="/cdn-cgi/access/logout"><LogoutIcon />Sign out</a>
          )}
        </div>
      )}

      <Dialog open={open === 'profile'} onClose={() => setOpen(null)} title="Profile">
        <div className="field"><div className="k">Signed in as</div><b className="wrap">{displayName(me)}</b></div>
        <div className="field">
          <div className="k">Role</div><div>{isAdmin ? 'Admin' : 'Viewer'}</div>
          <div className="d">{ROLE_TEXT[me.role]}</div>
        </div>
        <div className="field">
          <div className="k">Signed in with</div><div>{signIn.name}</div>
          {signIn.note && <div className="d">{signIn.note}</div>}
        </div>
        {telegram && <div className="field"><div className="k">Telegram alerts</div><div>{telegram}</div></div>}
      </Dialog>

      <Dialog open={open === 'settings'} onClose={() => setOpen(null)} title="Settings">
        <Settings me={me} />
      </Dialog>

      <Dialog open={open === 'help'} onClose={() => setOpen(null)} title="Help">
        <Help />
      </Dialog>
    </div>
  )
}

function Settings({ me }: { me: Me }) {
  const save = useSavePrefs()
  // while saving, show the choice just made rather than the old one
  const theme = save.isPending && save.variables.theme ? save.variables.theme : me.prefs.theme
  const status = save.isPending ? 'Saving…' : save.isError ? `Could not save: ${save.error.message}`
    : save.isSuccess ? 'Saved.' : ''
  return (
    <>
      <div className="field">
        <div className="k" id="theme-label">Theme</div>
        <div className="segmented" role="radiogroup" aria-labelledby="theme-label">
          {THEMES.map((t) => (
            <label key={t.value}>
              <input type="radio" name="theme" value={t.value}
                checked={theme === t.value}
                onChange={() => save.mutate({ theme: t.value })} />
              {t.label}
            </label>
          ))}
        </div>
        <div className="d">Auto follows your device.</div>
      </div>
      <p className="d">Saved to your account, so it follows you to other devices.</p>
      <div className={`status ${save.isError ? 'bad' : save.isSuccess ? 'ok' : ''}`} role="status">{status}</div>
    </>
  )
}

function Help() {
  return (
    <>
      <p className="d">
        Every car is compared with similar cars in the database (same model, age, mileage,
        engine). The <b>typical range</b> is what 8 in 10 of those ask; a car under its low end is
        a candidate.
      </p>
      <dl className="verdicts">
        <dt>deal</dt><dd>Under the low end of its range, the ad was read and nothing wrong was found.</dd>
        <dt>maybe</dt><dd>Looks like a deal, but too few similar cars to be sure.</dd>
        <dt>unchecked</dt><dd>Under the low end, but the ad hasn't been read yet.</dd>
        <dt>damaged</dt><dd>The seller declared damage or a defect.</dd>
        <dt>problem</dt><dd>The ad mentions a problem: not running, no TA, export, parts, a US or UK import.</dd>
        <dt>not a real price</dt><dd>Far too cheap to be an asking price: a deposit, a lease payment, a typo.</dd>
      </dl>
      <p className="d">The same car posted on both sites is shown once, with a link to the other listing.</p>
    </>
  )
}
