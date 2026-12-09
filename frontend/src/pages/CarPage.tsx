// One car: what it costs against what cars like it usually cost, its price
// over time, why it got its verdict, the seller's text, and the cars it is
// compared with. Admins label it here.
import type { ReactNode } from 'react'
import { Link, useParams } from 'react-router-dom'
import type { CarDetail, Label, Source } from '../api/client'
import { ApiError } from '../api/client'
import { useCar, useMe, useSetLabel, useSimilarCars } from '../api/queries'
import { engineLine, LABEL_TEXT, SITE_NAME } from '../carText'
import { SiteBadge, VerdictBadge } from '../components/Badges'
import CarList from '../components/CarList'
import PriceHistoryChart from '../components/charts/PriceHistoryChart'
import { ExternalIcon } from '../components/icons'
import PriceRange from '../components/PriceRange'
import { eur, int, km, pct } from '../format'
import usePageTitle from '../usePageTitle'

const SOURCES: Source[] = ['autoplius', 'autogidas']

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return <div className="fact"><dt>{label}</dt><dd>{children ?? '—'}</dd></div>
}

function LabelButtons({ car }: { car: CarDetail }) {
  const save = useSetLabel()
  const pick = (label: Label | null) => save.mutate({ source: car.source, id: car.id, label })
  return (
    <section className="card">
      <h2>Your label</h2>
      <p className="muted">Tells the model whether its verdict was right. Only admins see labels.</p>
      <div className="label-buttons" role="group" aria-label="Label this car">
        {(Object.keys(LABEL_TEXT) as Label[]).map((label) => (
          <button key={label} type="button" aria-pressed={car.label === label}
            className={car.label === label ? 'primary' : undefined}
            disabled={save.isPending} onClick={() => pick(car.label === label ? null : label)}>
            {LABEL_TEXT[label]}
          </button>
        ))}
        {car.label && <button type="button" className="subtle" disabled={save.isPending} onClick={() => pick(null)}>Remove label</button>}
      </div>
      {save.isError && <p className="error">{save.error.message}</p>}
    </section>
  )
}

function PriceCard({ car }: { car: CarDetail }) {
  const under = car.vs_low_pct != null && car.vs_low_pct < 0
  return (
    <section className="card price-card">
      <div className="price-line">
        <div>
          <div className="price-big">{eur(car.price)}</div>
          {car.drop_pct > 0 && <div className="drop">↓ {car.drop_pct}% from {eur(car.first_price)}</div>}
        </div>
        <div className="price-facts">
          <div><span className="muted">vs the low end</span> <b className={under ? 'under' : undefined}>{pct(car.vs_low_pct)}</b></div>
          <div><span className="muted">likely sale price</span> <b>{eur(car.likely_sale)}</b></div>
        </div>
      </div>
      <PriceRange car={car} />
    </section>
  )
}

function Verdict({ car }: { car: CarDetail }) {
  const similar = car.similar
  return (
    <section className="card">
      <h2>Verdict {car.verdict ? <VerdictBadge verdict={car.verdict} /> : <span className="muted">— not a candidate</span>}</h2>
      <ul className="reasons">
        {car.flags.map((flag) => <li key={flag}>Flag: <b>{flag}</b></li>)}
        {car.outlier && <li>Its price is far outside its group's, so it was left out of the group's figures.</li>}
        {similar && (
          <li>{int(similar.cheaper)} of {int(similar.n)} similar cars ask less (their median is {eur(similar.median)}, middle half {eur(similar.p25)}–{eur(similar.p75)}).</li>
        )}
        {car.sold_similar && (
          <li>{int(car.sold_similar.n)} similar cars have left the sites; their last asking price had a median of {eur(car.sold_similar.median)}.</li>
        )}
        <li>{car.description_checked ? 'The ad page has been read.' : "The ad page hasn't been read yet."}</li>
      </ul>
    </section>
  )
}

export default function CarPage() {
  const params = useParams()
  const source = SOURCES.includes(params.source as Source) ? (params.source as Source) : 'autoplius'
  const id = params.id ?? ''
  const car = useCar(source, id)
  const similar = useSimilarCars(source, id)
  const isAdmin = useMe().data?.role === 'admin'
  usePageTitle(car.data ? car.data.title ?? `${car.data.make} ${car.data.model}` : 'Car')

  if (car.isPending) return <p className="muted">Loading…</p>
  if (car.isError) {
    const missing = car.error instanceof ApiError && car.error.status === 404
    return (
      <section className="notice">
        <h1>{missing ? 'Car not found' : "Can't load this car"}</h1>
        <p>{missing ? 'It is not in the current report: it may have been merged with a listing on the other site, or the report was rebuilt without it.' : car.error.message}</p>
        <Link to="/">Back to the deals</Link>
      </section>
    )
  }
  const c = car.data
  return (
    <div className="car-page">
      <div className="page-head">
        <div>
          <h1>{c.title ?? `${c.make} ${c.model}`}</h1>
          <p className="muted">
            <SiteBadge source={c.source} /> {c.year} · {km(c.mileage_km)} · {engineLine(c)}
            {c.gone && ' · left the site'}{!c.gone && c.stale && ' · not seen lately'}
          </p>
        </div>
        <div className="head-actions">
          {c.link && <a className="button" href={c.link} target="_blank" rel="noreferrer noopener"><ExternalIcon />Open the ad</a>}
          {c.also.map((o) => o.link && (
            <a key={o.link} className="button subtle" href={o.link} target="_blank" rel="noreferrer noopener">
              <ExternalIcon />{SITE_NAME[o.source as Source] ?? o.source}: {eur(o.price)}
            </a>
          ))}
        </div>
      </div>

      <div className="car-grid">
        <div className="car-main">
          <PriceCard car={c} />
          <section className="card">
            <h2>Asking price over time</h2>
            {c.price_history.length > 1
              ? <PriceHistoryChart car={c} />
              : <p className="muted">Unchanged at {eur(c.price)} since it was first seen{c.first_seen ? ` (${c.first_seen.slice(0, 10)})` : ''}.</p>}
          </section>
          {c.description != null && (
            <section className="card">
              <h2>Seller's description</h2>
              <p className="description">{c.description || <span className="muted">The ad has no description.</span>}</p>
            </section>
          )}
        </div>
        <div className="car-side">
          <Verdict car={c} />
          {isAdmin && <LabelButtons car={c} />}
          <section className="card">
            <h2>The car</h2>
            <dl className="facts">
              <Fact label="Year">{c.year}</Fact>
              <Fact label="Mileage">{km(c.mileage_km)}</Fact>
              <Fact label="Engine">{c.engine_l ? `${c.engine_l} l` : null}</Fact>
              <Fact label="Power">{c.power_kw ? `${c.power_kw} kW` : null}</Fact>
              <Fact label="Fuel">{c.fuel}</Fact>
              <Fact label="Gearbox">{c.gearbox}</Fact>
              <Fact label="Body">{c.body}</Fact>
              <Fact label="Town">{c.location}</Fact>
              <Fact label="Seller">{c.dealer == null ? null : c.dealer ? 'dealer' : 'private'}</Fact>
              <Fact label="Listed">{c.days != null ? `${Math.round(c.days)} days` : null}</Fact>
            </dl>
          </section>
          {c.group && (
            <section className="card">
              <h2>Its price group</h2>
              <p className="muted">{c.make} {c.model} {c.group.grp}: {int(c.group.n)} cars.</p>
              <dl className="facts">
                <Fact label="Median price">{eur(c.group.median)}</Fact>
                <Fact label="Middle half">{eur(c.group.p25)} – {eur(c.group.p75)}</Fact>
                <Fact label="Median mileage">{km(c.group.median_km)}</Fact>
                <Fact label="Typical miss">{c.group.err != null ? `±${c.group.err}%` : null}</Fact>
              </dl>
            </section>
          )}
        </div>
      </div>

      <section className="similar">
        <h2>Similar cars</h2>
        <p className="muted">Same model, a year either side, mileage within 30%, no problems found; cheapest first.</p>
        {similar.isPending && <p className="muted">Loading…</p>}
        {similar.data && (similar.data.length
          ? <CarList cars={similar.data} showLabels={isAdmin} />
          : <p className="notice">No similar cars in the database.</p>)}
      </section>
    </div>
  )
}
