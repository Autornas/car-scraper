// Numbers the way Lithuanian sites show them: 12 500 €, 180 000 km.
const eurFormat = new Intl.NumberFormat('lt-LT', { style: 'currency', currency: 'EUR', maximumFractionDigits: 0 })
const intFormat = new Intl.NumberFormat('lt-LT', { maximumFractionDigits: 0 })

export const eur = (value: number | null | undefined) => (value == null ? '—' : eurFormat.format(value))
export const int = (value: number | null | undefined) => (value == null ? '—' : intFormat.format(value))
export const km = (value: number | null | undefined) => (value == null ? '—' : `${intFormat.format(value)} km`)
export const pct = (value: number | null | undefined) =>
  value == null ? '—' : `${value > 0 ? '+' : ''}${value.toFixed(value % 1 === 0 ? 0 : 1)}%`
