// One tooltip for every chart: the value first, then its name.
import type { ReactNode } from 'react'

export type TooltipRow = { name: string; value: string; color?: string }

export default function ChartTooltip({ title, rows }: { title: ReactNode; rows: TooltipRow[] }) {
  return (
    <div className="chart-tooltip">
      <div className="chart-tooltip-title">{title}</div>
      {rows.map((row) => (
        <div key={row.name} className="chart-tooltip-row">
          {row.color && <span className="swatch" style={{ background: row.color }} />}
          <b>{row.value}</b> <span className="muted">{row.name}</span>
        </div>
      ))}
    </div>
  )
}
