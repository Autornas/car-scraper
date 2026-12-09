// A car's asking price over time: one step per price change, with its usual
// range (p10-p90) as a pale band behind it.
import { useState } from 'react'
import { CartesianGrid, Line, LineChart, ReferenceArea, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { CarDetail } from '../../api/client'
import { eur } from '../../format'
import ChartTooltip from './ChartTooltip'
import { AXIS_TEXT, DOT, euroTick, GRID, LINE, SERIES_1 } from './chartTheme'

const day = new Intl.DateTimeFormat('lt-LT', { year: 'numeric', month: '2-digit', day: '2-digit' })

export default function PriceHistoryChart({ car }: { car: CarDetail }) {
  const [today] = useState(() => Date.now())
  const points = car.price_history.map((p) => ({ t: Date.parse(p.at), price: p.price }))
  // carry the last price to the last sighting (or today) so the line shows how long it held
  const end = car.gone && car.last_seen ? Date.parse(car.last_seen) : today
  const last = points.at(-1)
  if (last && end > last.t) points.push({ t: end, price: last.price })
  const prices = points.map((p) => p.price)
  const low = Math.min(...prices, car.lo ?? Infinity)
  const high = Math.max(...prices, car.hi ?? 0)

  return (
    <div className="chart" role="img"
      aria-label={`Asking price from ${eur(prices[0])} to ${eur(car.price)}; usual range ${eur(car.lo)} to ${eur(car.hi)}`}>
      <ResponsiveContainer width="100%" height={220}>
        <LineChart data={points} margin={{ top: 8, right: 16, bottom: 0, left: 8 }}>
          <CartesianGrid stroke={GRID} vertical={false} />
          {car.lo != null && car.hi != null && (
            <ReferenceArea y1={car.lo} y2={car.hi} fill={SERIES_1} fillOpacity={0.08} ifOverflow="extendDomain"
              label={{ value: 'usual range', position: 'insideTopLeft', ...AXIS_TEXT }} />
          )}
          <XAxis dataKey="t" type="number" scale="time" domain={['dataMin', 'dataMax']}
            tickFormatter={(t: number) => day.format(t)} tick={AXIS_TEXT} stroke={GRID} minTickGap={40} />
          <YAxis domain={[Math.floor(low * 0.9), Math.ceil(high * 1.05)]} tickFormatter={euroTick}
            tick={AXIS_TEXT} stroke={GRID} width={64} />
          <Tooltip cursor={{ stroke: 'var(--muted)', strokeWidth: 1 }}
            content={({ active, payload }) => active && payload?.length ? (
              <ChartTooltip title={day.format(payload[0].payload.t)}
                rows={[{ name: 'asking price', value: eur(payload[0].payload.price), color: SERIES_1 }]} />
            ) : null} />
          <Line type="stepAfter" dataKey="price" stroke={SERIES_1} {...LINE} isAnimationActive={false}
            dot={{ ...DOT, fill: SERIES_1 }} activeDot={{ ...DOT, r: 5, fill: SERIES_1 }} />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}
