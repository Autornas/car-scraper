// The colour theme: "auto" follows the device, "light"/"dark" override it.
// The choice is saved to the account (/api/v1/me/prefs) and copied to this
// browser, where public/theme.js applies it before the first paint.
import type { Schemas } from './api/client'

export type Theme = Schemas['Prefs']['theme']
export type Prefs = Schemas['Prefs']

const STORAGE_KEY = 'userPrefs' // shared with the old pages (web/usermenu.py)

export function applyTheme(theme: Theme) {
  const root = document.documentElement
  if (theme === 'light' || theme === 'dark') root.dataset.theme = theme
  else delete root.dataset.theme
}

export function rememberPrefs(prefs: Prefs) {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(prefs))
  } catch {
    // private mode or storage full: the account copy still holds it
  }
}
