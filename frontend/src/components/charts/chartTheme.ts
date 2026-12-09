// Chart colours and marks, from the site's CSS variables so both themes work.
// --series-1 (blue) and --series-2 (orange) pass the colour-blindness and
// normal-vision checks against both surfaces (dataviz validate_palette.js);
// the light orange is under 3:1 contrast, so its line always carries a
// visible label and the chart has a table view.
export const SERIES_1 = 'var(--series-1)'
export const SERIES_2 = 'var(--series-2)'
export const GRID = 'var(--line)'
export const AXIS_TEXT = { fill: 'var(--muted)', fontSize: 12 }
export const LINE = { strokeWidth: 2, strokeLinecap: 'round' as const, strokeLinejoin: 'round' as const }
export const DOT = { r: 4, strokeWidth: 2, stroke: 'var(--panel)' }

const shortEur = new Intl.NumberFormat('lt-LT', { notation: 'compact', maximumFractionDigits: 1 })
export const euroTick = (value: number) => `${shortEur.format(value)} €`
