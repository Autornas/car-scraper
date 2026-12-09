// Labelling: the candidates furthest under their usual price that you
// haven't labelled, one at a time. Your answer says whether the verdict was
// right; the table shows how often it has been, per verdict.
import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import type { CarSummary, Label, Verdict } from '../api/client'
import { useAgreement, useCar, useLabelQueue, useSetLabel } from '../api/queries'
import { SiteBadge, VerdictBadge } from '../components/Badges'
import { ExternalIcon } from '../components/icons'
import PriceRange from '../components/PriceRange'
import RequireAdmin from '../components/RequireAdmin'
import { engineLine, LABEL_TEXT } from '../carText'
import { eur, int, km, pct } from '../format'
import usePageTitle from '../usePageTitle'

const KEYS: { key: string; label: Label }[] = [
  { key: 'd', label: 'deal' }, { key: 'x', label: 'damaged' }, { key: 'f', label: 'fake' },
]
const QUEUE_VERDICTS: Verdict[] = ['deal', 'unchecked', 'not a real price', 'damaged', 'problem']

function Current({ car, onLabel, onSkip, saving }: {
  car: CarSummary; onLabel: (label: Label) => void; onSkip: () => void; saving: boolean
}) {
  const detail = useCar(car.source, car.id)
  return (
    <section className="card label-card">
      <div className="page-head">
        <div>
          <h2><Link to={`/cars/${car.source}/${car.id}`}>{car.title ?? `${car.make} ${car.model}`}</Link> <VerdictBadge verdict={car.verdict} /></h2>
          <p className="muted"><SiteBadge source={car.source} /> {car.year} · {km(car.mileage_km)} · {engineLine(car)}{car.location && ` · ${car.location}`}</p>
        </div>
        {car.link && <a className="button" href={car.link} target="_blank" rel="noreferrer noopener"><ExternalIcon />Open the ad</a>}
      </div>
      <div className="price-line">
        <div className="price-big">{eur(car.price)}</div>
        <div className="price-facts">
          <div><span className="muted">vs the low end</span> <b className="under">{pct(car.vs_low_pct)}</b></div>
          <div><span className="muted">likely sale price</span> <b>{eur(car.likely_sale)}</b></div>
        </div>
      </div>
      {detail.data && <PriceRange car={detail.data} />}
      {car.flags.length > 0 && <p>Flags: <b>{car.flags.join(', ')}</b></p>}
      {detail.data?.description != null && (
        <p className="description small">{detail.data.description || <span className="muted">The ad has no description.</span>}</p>
      )}
      <div className="label-buttons" role="group" aria-label="Label this car">
        {KEYS.map(({ key, label }) => (
          <button key={label} type="button" disabled={saving} onClick={() => onLabel(label)}>
            {LABEL_TEXT[label]} <kbd>{key.toUpperCase()}</kbd>
          </button>
        ))}
        <button type="button" className="subtle" disabled={saving} onClick={onSkip}>Skip <kbd>S</kbd></button>
      </div>
    </section>
  )
}

function Agreement() {
  const rows = useAgreement()
  if (!rows.data) return null
  return (
    <section className="card">
      <h2>How often the verdicts were right</h2>
      <p className="muted">Of the cars you labelled, how many your label agrees with. "damaged" agrees with damaged and problem cars.</p>
      <div className="table-wrap flat">
        <table>
          <thead><tr><th>Verdict</th><th className="num">Cars</th><th className="num">You labelled</th><th>You agreed</th></tr></thead>
          <tbody>
            {rows.data.map((r) => {
              const share = r.labelled ? r.agreed / r.labelled : null
              return (
                <tr key={r.verdict}>
                  <td>{r.verdict}</td>
                  <td className="num">{int(r.n)}</td>
                  <td className="num">{int(r.labelled)}</td>
                  <td>
                    {share == null ? <span className="muted">—</span> : (
                      <span className="meter-row">
                        <span className="meter" aria-hidden="true"><span style={{ width: `${share * 100}%` }} /></span>
                        {Math.round(share * 100)}% <span className="muted">({int(r.agreed)})</span>
                      </span>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function Labels() {
  usePageTitle('Labelling')
  const [verdicts, setVerdicts] = useState<Verdict[]>(['deal', 'unchecked'])
  const [skipped, setSkipped] = useState<string[]>([])
  const queue = useLabelQueue(verdicts)
  const save = useSetLabel()
  const waiting = (queue.data ?? []).filter((c) => !skipped.includes(`${c.source}:${c.id}`))
  const car = waiting[0]

  const label = (value: Label) => car && save.mutate({ source: car.source, id: car.id, label: value })
  const skip = () => car && setSkipped([...skipped, `${car.source}:${car.id}`])

  // D / X / F label, S skips; not while typing somewhere
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey || save.isPending || !car) return
      const target = e.target as HTMLElement
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)) return
      const key = e.key.toLowerCase()
      const hit = KEYS.find((k) => k.key === key)
      if (hit) save.mutate({ source: car.source, id: car.id, label: hit.label })
      else if (key === 's') setSkipped((s) => [...s, `${car.source}:${car.id}`])
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [car, save])

  return (
    <div className="labels">
      <div className="page-head">
        <h1>Labelling</h1>
        <fieldset className="checks inline">
          <legend className="muted">Which verdicts</legend>
          {QUEUE_VERDICTS.map((v) => (
            <label key={v}>
              <input type="checkbox" checked={verdicts.includes(v)}
                onChange={(e) => setVerdicts(e.target.checked ? [...verdicts, v] : verdicts.filter((x) => x !== v))} />
              <span>{v}</span>
            </label>
          ))}
        </fieldset>
      </div>
      {save.isError && <p className="error">{save.error.message}</p>}
      {queue.isPending && <p className="muted">Loading…</p>}
      {verdicts.length === 0 && <p className="notice">Pick at least one verdict.</p>}
      {queue.data && verdicts.length > 0 && (car
        ? <>
            <p className="muted">{waiting.length >= 30 ? '30 or more' : int(waiting.length)} cars waiting, furthest under their usual price first. Keys: D real deal · X damaged · F fake price · S skip.</p>
            <Current key={`${car.source}:${car.id}`} car={car} onLabel={label} onSkip={skip} saving={save.isPending} />
          </>
        : <p className="notice">Nothing left to label for these verdicts. Cars no scrape has seen lately are left out, since their ads may be gone.{skipped.length > 0 && ` (${skipped.length} skipped this visit.)`}</p>)}
      <Agreement />
    </div>
  )
}

export default function LabelsPage() {
  return <RequireAdmin><Labels /></RequireAdmin>
}
