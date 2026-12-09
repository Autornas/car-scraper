// Asking prices by model year: the median (blue) with the middle half of
// prices as a pale band, and what the price model expects (orange). Both
// lines are labelled at their end and listed in the tooltip; the same
// numbers are in the table below the chart.
import { Area, CartesianGrid, ComposedChart, LabelList, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { Schemas } from '../../api/client'
import { eur, int } from '../../format'
import ChartTooltip from './ChartTooltip'
import { AXIS_TEXT, DOT, euroTick, GRID, LINE, SERIES_1, SERIES_2 } from './chartTheme'

type Point = Schemas['YearPoint']

export default function PriceByYearChart({ points }: { points: Point[] }) {
  const data = points.map((p) => ({ ...p, band: [p.p25, p.p75] as [number, number] }))
  const lastIndex = data.length - 1
  // The two lines often end close together: the label of the one ending
  // higher goes above its end, the other below, so they never overlap.
  const last = data[lastIndex]
  const medianOnTop = !last || last.median_expected == null || last.median >= last.median_expected
  const endLabel = (text: string, color: string, onTop: boolean) => (props: { index?: number; x?: number | string; y?: number | string }) =>
    props.index === lastIndex ? (
      <text x={Number(props.x) + 8} y={Number(props.y)} dy={onTop ? -4 : 14} fontSize={12} fontWeight={600} fill="var(--text)">
        <tspan fill={color}>● </tspan>{text}
      </text>
    ) : null

  return (
    <div className="chart">
      <div className="legend" aria-hidden="true">
        <span><span className="swatch" style={{ background: SERIES_1 }} />median asking price</span>
        <span><span className="swatch band" />middle half of prices</span>
        <span><span className="swatch" style={{ background: SERIES_2 }} />expected by the price model</span>
      </div>
      <div role="img" aria-label="Asking price by model year; the same figures are in the table below">
        <ResponsiveContainer width="100%" height={300}>
          <ComposedChart data={data} margin={{ top: 12, right: 96, bottom: 0, left: 8 }}>
            <CartesianGrid stroke={GRID} vertical={false} />
            <XAxis dataKey="year" tick={AXIS_TEXT} stroke={GRID} />
            <YAxis tickFormatter={euroTick} tick={AXIS_TEXT} stroke={GRID} width={64} />
            <Tooltip cursor={{ stroke: 'var(--muted)', strokeWidth: 1 }}
              content={({ active, payload }) => {
                if (!active || !payload?.length) return null
                const p = payload[0].payload as Point
                return (
                  <ChartTooltip title={`${p.year} · ${int(p.n)} cars`} rows={[
                    { name: 'median asking', value: eur(p.median), color: SERIES_1 },
                    { name: 'middle half', value: `${eur(p.p25)} – ${eur(p.p75)}` },
                    { name: 'expected', value: eur(p.median_expected), color: SERIES_2 },
                  ]} />
                )
              }} />
            <Area dataKey="band" stroke="none" fill={SERIES_1} fillOpacity={0.1} isAnimationActive={false} activeDot={false} />
            <Line dataKey="median" stroke={SERIES_1} {...LINE} isAnimationActive={false}
              dot={false} activeDot={{ ...DOT, fill: SERIES_1 }}>
              <LabelList dataKey="median" content={endLabel('median', SERIES_1, medianOnTop)} />
            </Line>
            <Line dataKey="median_expected" stroke={SERIES_2} {...LINE} isAnimationActive={false}
              dot={false} activeDot={{ ...DOT, fill: SERIES_2 }} connectNulls>
              <LabelList dataKey="median_expected" content={endLabel('expected', SERIES_2, !medianOnTop)} />
            </Line>
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <details className="table-view">
        <summary>Show as a table</summary>
        <div className="table-wrap">
          <table>
            <thead><tr><th>Year</th><th className="num">Cars</th><th className="num">Middle half</th>
              <th className="num">Median</th><th className="num">Expected</th></tr></thead>
            <tbody>
              {points.map((p) => (
                <tr key={p.year}><td>{p.year}</td><td className="num">{int(p.n)}</td>
                  <td className="num">{eur(p.p25)} – {eur(p.p75)}</td><td className="num">{eur(p.median)}</td>
                  <td className="num">{eur(p.median_expected)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  )
}
