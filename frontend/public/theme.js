// Applies the theme this browser last saw before anything is drawn, so a
// dark-theme user never sees a white flash. A file of its own (not inline)
// so the page needs no inline script. src/theme.ts keeps it up to date.
try {
  var p = JSON.parse(localStorage.getItem('userPrefs') || '{}')
  if (p.theme === 'light' || p.theme === 'dark') document.documentElement.dataset.theme = p.theme
} catch {}
