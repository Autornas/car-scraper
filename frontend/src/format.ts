// Numbers the way Lithuanian sites show them: 12 500 €, 180 000 km.
const eurFormat = new Intl.NumberFormat('lt-LT', { style: 'currency', currency: 'EUR', maximumFractionDigits: 0 })
const intFormat = new Intl.NumberFormat('lt-LT', { maximumFractionDigits: 0 })

export const eur = (value: number | null | undefined) => (value == null ? '—' : eurFormat.format(value))
export const int = (value: number | null | undefined) => (value == null ? '—' : intFormat.format(value))
export const km = (value: number | null | undefined) => (value == null ? '—' : `${intFormat.format(value)} km`)
export const pct = (value: number | null | undefined) =>
  value == null ? '—' : `${value > 0 ? '+' : ''}${value.toFixed(value % 1 === 0 ? 0 : 1)}%`

/** "just now", "12 min ago", "3 h ago", "5 days ago". */
export function ago(iso: string | null | undefined, now = Date.now()) {
  if (!iso) return '—'
  const seconds = (now - new Date(iso).getTime()) / 1000
  if (!Number.isFinite(seconds)) return '—'
  if (seconds < 90) return 'just now'
  if (seconds < 5400) return `${Math.round(seconds / 60)} min ago`
  if (seconds < 129_600) return `${Math.round(seconds / 3600)} h ago`
  return `${Math.round(seconds / 86_400)} days ago`
}
