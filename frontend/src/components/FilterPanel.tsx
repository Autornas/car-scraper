// The deals explorer's filters. Every change goes straight to the address
// bar (see src/filters.ts); typed numbers and the search box are sent when
// you stop typing, not on every key.
import { useEffect, useState } from 'react'
import type { Facets } from '../api/client'
import { DEFAULTS, VERDICTS, type Filters } from '../filters'
import { int } from '../format'
import { SITE_NAME } from '../carText'

type Props = {
  filters: Filters
  facets: Facets | undefined
  isAdmin: boolean
  onChange: (change: Partial<Filters>) => void
}

/** A number box that reports its value on blur or Enter. */
function NumberField({ label, value, onCommit, placeholder }: {
  label: string; value: number | null; onCommit: (value: number | null) => void; placeholder?: string
}) {
  const [text, setText] = useState(value == null ? '' : String(value))
  // a change from outside (Reset, the address bar) replaces what was typed
  const [shown, setShown] = useState(value)
  if (value !== shown) {
    setShown(value)
    setText(value == null ? '' : String(value))
  }
  const commit = () => {
    const cleaned = text.replace(/\s/g, '')
    const next = cleaned === '' ? null : Number(cleaned)
    if (next === null || (Number.isFinite(next) && next >= 0)) {
      if (next !== value) onCommit(next === null ? null : Math.round(next))
    } else {
      setText(value == null ? '' : String(value))
    }
  }
  return (
    <label className="number-field">
      <span>{label}</span>
      <input inputMode="numeric" value={text} placeholder={placeholder}
        onChange={(e) => setText(e.target.value)} onBlur={commit}
        onKeyDown={(e) => { if (e.key === 'Enter') commit() }} />
    </label>
  )
}

function Checks<T extends string>({ legend, options, picked, onPick }: {
  legend: string
  options: { value: T; label: string; count?: number }[]
  picked: T[]
  onPick: (values: T[]) => void
}) {
  if (options.length === 0) return null
  return (
    <fieldset className="checks">
      <legend>{legend}</legend>
      {options.map((o) => (
        <label key={o.value}>
          <input type="checkbox" checked={picked.includes(o.value)}
            onChange={(e) => onPick(e.target.checked ? [...picked, o.value] : picked.filter((v) => v !== o.value))} />
          <span>{o.label}</span>
          {o.count != null && <span className="count">{int(o.count)}</span>}
        </label>
      ))}
    </fieldset>
  )
}

export default function FilterPanel({ filters: f, facets, isAdmin, onChange }: Props) {
  // the search box: sent 350 ms after the last key
  const [q, setQ] = useState(f.q)
  const [shownQ, setShownQ] = useState(f.q)
  if (f.q !== shownQ) {
    setShownQ(f.q)
    setQ(f.q)
  }
  useEffect(() => {
    if (q === f.q) return
    const timer = setTimeout(() => onChange({ q }), 350)
    return () => clearTimeout(timer)
  }, [q, f.q, onChange])

  const make = facets?.makes.find((m) => m.make === f.make)
  const top = (rows: { value: string; count: number }[] | undefined, n = 10) =>
    (rows ?? []).slice(0, n).map((r) => ({ value: r.value, label: r.value, count: r.count }))
  const verdictCounts = Object.fromEntries((facets?.verdicts ?? []).map((v) => [v.value, v.count]))

  return (
    <form className="filters" onSubmit={(e) => e.preventDefault()} aria-label="Filters">
      <label className="field">
        <span>Search</span>
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. golf, 320d, quattro" />
      </label>

      <label className="field">
        <span>Make</span>
        <select value={f.make} onChange={(e) => onChange({ make: e.target.value, model: '' })}>
          <option value="">Any make</option>
          {facets?.makes.map((m) => (
            <option key={m.make} value={m.make}>{m.make} ({int(m.count)})</option>
          ))}
        </select>
      </label>
      <label className="field">
        <span>Model</span>
        <select value={f.model} disabled={!make} onChange={(e) => onChange({ model: e.target.value })}>
          <option value="">{make ? 'Any model' : 'Pick a make first'}</option>
          {make?.models.map((m) => (
            <option key={m.model} value={m.model}>{m.model} ({int(m.count)})</option>
          ))}
        </select>
      </label>

      <div className="pair">
        <NumberField label="Year from" value={f.yearMin} placeholder={String(facets?.year_min ?? '')}
          onCommit={(yearMin) => onChange({ yearMin })} />
        <NumberField label="to" value={f.yearMax} placeholder={String(facets?.year_max ?? '')}
          onCommit={(yearMax) => onChange({ yearMax })} />
      </div>
      <div className="pair">
        <NumberField label="Price from €" value={f.priceMin} onCommit={(priceMin) => onChange({ priceMin })} />
        <NumberField label="to €" value={f.priceMax} onCommit={(priceMax) => onChange({ priceMax })} />
      </div>
      <div className="pair">
        <NumberField label="Mileage up to km" value={f.kmMax} onCommit={(kmMax) => onChange({ kmMax })} />
        <NumberField label="Power from kW" value={f.powerMin} onCommit={(powerMin) => onChange({ powerMin })} />
      </div>

      <Checks legend="Verdict" picked={f.verdict} onPick={(verdict) => onChange({ verdict })}
        options={VERDICTS.map((v) => ({ ...v, count: v.value === 'none' ? undefined : verdictCounts[v.value] ?? 0 }))} />

      <fieldset className="checks">
        <legend>Show</legend>
        <label>
          <input type="checkbox" checked={f.underOnly} onChange={(e) => onChange({ underOnly: e.target.checked })} />
          <span>Only under the usual price</span>
        </label>
        <label>
          <input type="checkbox" checked={f.includeStale} onChange={(e) => onChange({ includeStale: e.target.checked })} />
          <span>Cars not seen lately</span>
        </label>
        <label>
          <input type="checkbox" checked={f.includeGone} onChange={(e) => onChange({ includeGone: e.target.checked })} />
          <span>Cars that left the sites</span>
        </label>
      </fieldset>

      <label className="field">
        <span>Seller</span>
        <select value={f.seller} onChange={(e) => onChange({ seller: e.target.value as Filters['seller'] })}>
          <option value="any">Anyone</option>
          <option value="private">Private sellers</option>
          <option value="dealer">Dealers</option>
        </select>
      </label>
      {isAdmin && (
        <label className="field">
          <span>Your labels</span>
          <select value={f.labelled} onChange={(e) => onChange({ labelled: e.target.value as Filters['labelled'] })}>
            <option value="any">Labelled or not</option>
            <option value="no">Not labelled yet</option>
            <option value="yes">Labelled</option>
          </select>
        </label>
      )}

      <Checks legend="Site" picked={f.source} onPick={(source) => onChange({ source })}
        options={(facets?.sources ?? []).map((s) => ({
          value: s.value as Filters['source'][number], label: SITE_NAME[s.value as Filters['source'][number]] ?? s.value, count: s.count,
        }))} />
      <Checks legend="Fuel" picked={f.fuel} onPick={(fuel) => onChange({ fuel })} options={top(facets?.fuels)} />
      <Checks legend="Gearbox" picked={f.gearbox} onPick={(gearbox) => onChange({ gearbox })} options={top(facets?.gearboxes)} />
      <Checks legend="Body" picked={f.body} onPick={(body) => onChange({ body })} options={top(facets?.bodies)} />

      <button type="button" className="subtle" onClick={() => { setQ(''); onChange({ ...DEFAULTS }) }}>
        Reset filters
      </button>
    </form>
  )
}
