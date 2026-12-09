// The market at a glance: the report's figures, asking prices by model year
// for any make and model, and the biggest price cuts.
import { useState } from 'react'
import { useCars, useFacets, useMe, useOverview, usePriceByYear } from '../api/queries'
import CarList from '../components/CarList'
import PriceByYearChart from '../components/charts/PriceByYearChart'
import { eur, int } from '../format'
import usePageTitle from '../usePageTitle'

function PriceByYear() {
  const facets = useFacets()
  const [make, setMake] = useState('')
  const [model, setModel] = useState('')
  const years = usePriceByYear(make || null, model || null)
  const models = facets.data?.makes.find((m) => m.make === make)?.models ?? []
  return (
    <section className="card">
      <div className="card-head">
        <h2>Asking price by model year</h2>
        <div className="inline-fields">
          <select aria-label="Make" value={make} onChange={(e) => { setMake(e.target.value); setModel('') }}>
            <option value="">All makes</option>
            {facets.data?.makes.map((m) => <option key={m.make} value={m.make}>{m.make}</option>)}
          </select>
          <select aria-label="Model" value={model} disabled={!make} onChange={(e) => setModel(e.target.value)}>
            <option value="">{make ? 'All models' : 'Model'}</option>
            {models.map((m) => <option key={m.model} value={m.model}>{m.model}</option>)}
          </select>
        </div>
      </div>
      <p className="muted">Cars still listed with no problems found; years with fewer than 3 cars are left out.</p>
      {years.isError && <p className="error">{years.error.message}</p>}
      {years.data && (years.data.length > 1
        ? <PriceByYearChart points={years.data} />
        : <p className="notice">Too few cars to draw this.</p>)}
    </section>
  )
}

function PriceCuts() {
  const isAdmin = useMe().data?.role === 'admin'
  const cuts = useCars({ sort: 'drop_desc', verdict: [], page_size: 10, include_stale: false })
  if (!cuts.data?.items.length) return null
  return (
    <section>
      <h2>Biggest price cuts (still listed)</h2>
      <CarList cars={cuts.data.items} showLabels={isAdmin} />
    </section>
  )
}

function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {note && <div className="stat-note">{note}</div>}
    </div>
  )
}

export default function MarketPage() {
  usePageTitle('Market')
  const overview = useOverview()
  if (overview.isPending) return <p className="muted" aria-busy="true">Loading…</p>
  if (overview.isError) return <p className="error">{overview.error.message}</p>
  const o = overview.data
  if (!o.report_built) {
    return <p className="notice">No report yet: an admin builds it from the control page.</p>
  }
  return (
    <>
      <div className="page-head">
        <h1>Market</h1>
        <span className="muted">Report built {o.generated}</span>
      </div>
      <div className="stats">
        <Stat label="Cars" value={int(o.cars)} note={`${int(o.models)} models`} />
        <Stat label="Median asking price" value={eur(o.median_price)} />
        <Stat label="With an expected price" value={int(o.priced)} note={`${int(o.groups)} price groups`} />
        <Stat label="Price cuts" value={int(o.price_drops)} />
        <Stat label="On both sites" value={int(o.duplicates)} note="shown once" />
        <Stat label="Not seen lately" value={int(o.stale)}
          note={o.stale_days ? `over ${o.stale_days} days` : undefined} />
        {o.sale_ratio != null && (
          <Stat label="Likely sale vs asking" value={`${Math.round(o.sale_ratio * 100)}%`}
            note="from cars that left the sites" />
        )}
      </div>

      {o.sold && (o.sold.cheap_days != null || o.sold.dear_days != null) && (
        <section className="card">
          <h2>Do cheap cars sell faster?</h2>
          <p className="muted">
            Cars under their group's median left after <b>{o.sold.cheap_days ?? '—'} days</b> ({int(o.sold.cheap_n)} cars);
            the others after <b>{o.sold.dear_days ?? '—'} days</b> ({int(o.sold.dear_n)} cars).
          </p>
        </section>
      )}

      <PriceByYear />
      <PriceCuts />

      <section className="card">
        <h2>Verdicts</h2>
        <div className="table-wrap">
          <table>
            <thead>
              <tr><th>Verdict</th><th className="num">Cars</th><th className="num">Left the sites</th>
                <th className="num">Median days listed</th></tr>
            </thead>
            <tbody>
              {o.verdicts.map((v) => (
                <tr key={v.verdict}>
                  <td><span className={`verdict v-${v.verdict.replaceAll(' ', '-')}`}>{v.verdict}</span></td>
                  <td className="num">{int(v.n)}</td>
                  <td className="num">{int(v.gone_n)}</td>
                  <td className="num">{v.gone_days ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  )
}
