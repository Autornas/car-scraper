// A list of cars: a table on wide screens, cards on phones. Both link to
// the car's own page.
import { Link } from 'react-router-dom'
import type { CarSummary } from '../api/client'
import { eur, km, pct } from '../format'
import useMediaQuery from '../useMediaQuery'
import { engineLine } from '../carText'
import { LabelBadge, SiteBadge, VerdictBadge } from './Badges'

function carName(car: CarSummary) {
  return car.title ?? `${car.make} ${car.model}`
}

function Status({ car }: { car: CarSummary }) {
  return (
    <>
      {car.gone && <span className="tag" title="No longer listed">left the site</span>}
      {!car.gone && car.stale && <span className="tag" title="Not seen in recent scans">not seen lately</span>}
      {car.also.length > 0 && (
        <span className="tag" title={car.also.map((o) => `${o.source}: ${eur(o.price)}`).join(', ')}>
          also on {car.also.map((o) => o.source).join(', ')}
        </span>
      )}
    </>
  )
}

function Price({ car }: { car: CarSummary }) {
  return (
    <>
      {eur(car.price)}
      {car.drop_pct > 0 && <div className="sub drop" title="Cut from the first price seen">↓ {car.drop_pct}%</div>}
    </>
  )
}

function VsLow({ value }: { value: number | null }) {
  return <span className={value != null && value < 0 ? 'under' : undefined}>{pct(value)}</span>
}

export default function CarList({ cars, showLabels }: { cars: CarSummary[]; showLabels: boolean }) {
  const phone = useMediaQuery('(max-width: 720px)')
  if (phone) {
    return (
      <ul className="car-cards">
        {cars.map((car) => (
          <li key={`${car.source}:${car.id}`}>
            <Link to={`/cars/${car.source}/${car.id}`} className="car-card">
              <div className="car-card-top">
                <b>{carName(car)}</b>
                <span className="car-card-price"><Price car={car} /></span>
              </div>
              <div className="muted">{car.year} · {km(car.mileage_km)} · {engineLine(car)}</div>
              <div className="car-card-tags">
                <span>usual {eur(car.lo)}–{eur(car.hi)} · <VsLow value={car.vs_low_pct} /></span>
                <VerdictBadge verdict={car.verdict} />
                {showLabels && <LabelBadge label={car.label} />}
                <Status car={car} />
              </div>
            </Link>
          </li>
        ))}
      </ul>
    )
  }
  return (
    <div className="table-wrap">
      <table className="cars">
        <thead>
          <tr>
            <th>Car</th><th className="num">Year</th><th className="num">Mileage</th>
            <th className="num">Price</th><th className="num">Usual range</th>
            <th className="num" title="Price against the low end of the usual range">vs low</th>
            <th className="num" title="What cars like this one have been selling for">Likely sale</th>
            <th>Verdict</th><th className="num" title="Days listed">Days</th>
          </tr>
        </thead>
        <tbody>
          {cars.map((car) => (
            <tr key={`${car.source}:${car.id}`} className={car.gone || car.stale ? 'faded' : undefined}>
              <td className="car-cell">
                <Link to={`/cars/${car.source}/${car.id}`}>{carName(car)}</Link>
                <div className="sub"><SiteBadge source={car.source} /> {engineLine(car)} {car.location && `· ${car.location}`}</div>
                <div className="tags"><Status car={car} /></div>
              </td>
              <td className="num">{car.year}</td>
              <td className="num">{km(car.mileage_km)}</td>
              <td className="num"><Price car={car} /></td>
              <td className="num">{car.lo ? `${eur(car.lo)} – ${eur(car.hi)}` : '—'}</td>
              <td className="num"><VsLow value={car.vs_low_pct} /></td>
              <td className="num">{eur(car.likely_sale)}</td>
              <td>
                <VerdictBadge verdict={car.verdict} />
                {showLabels && <div><LabelBadge label={car.label} /></div>}
              </td>
              <td className="num">{car.days != null ? Math.round(car.days) : '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
