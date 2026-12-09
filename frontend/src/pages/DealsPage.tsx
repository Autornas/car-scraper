// The deals: for now the best-priced candidates. The full explorer (filters,
// sorting, paging, car pages) replaces this table next.
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api, type CarSummary } from '../api/client'
import { ExternalIcon } from '../components/icons'
import { eur, int, km, pct } from '../format'
import usePageTitle from '../usePageTitle'

function useBestCars() {
  return useQuery({
    queryKey: ['cars', { sort: 'best', verdict: ['deal', 'unchecked'], page_size: 25 }],
    queryFn: async () =>
      (await api.GET('/api/v1/cars', {
        params: { query: { sort: 'best', verdict: ['deal', 'unchecked'], page_size: 25 } },
      })).data!,
  })
}

function CarRow({ car }: { car: CarSummary }) {
  return (
    <tr>
      <td><Link to={`/cars/${car.source}/${car.id}`}>{car.title ?? `${car.make} ${car.model}`}</Link></td>
      <td className="num">{car.year}</td>
      <td className="num">{km(car.mileage_km)}</td>
      <td className="num">{eur(car.price)}</td>
      <td className="num">{eur(car.lo)}</td>
      <td className="num">{pct(car.vs_low_pct)}</td>
      <td><span className={`verdict v-${(car.verdict ?? 'none').replaceAll(' ', '-')}`}>{car.verdict ?? ''}</span></td>
    </tr>
  )
}

export default function DealsPage() {
  usePageTitle('Deals')
  const cars = useBestCars()
  return (
    <>
      <div className="page-head">
        <h1>Deals</h1>
        <a className="button subtle" href="/report"><ExternalIcon />Full report with filters</a>
      </div>
      {cars.isPending && <p className="muted" aria-busy="true">Loading…</p>}
      {cars.isError && <p className="error">{cars.error.message}</p>}
      {cars.data && !cars.data.report_built && (
        <p className="notice">No prices yet: the report needs to be rebuilt once with this version
          (the nightly job or <b>Update database</b> does it).</p>
      )}
      {cars.data?.report_built && (
        <>
          <p className="muted">
            {int(cars.data.total)} candidates under the low end of their usual price, best first.
          </p>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Car</th><th className="num">Year</th><th className="num">Mileage</th>
                  <th className="num">Price</th><th className="num">Usual low</th>
                  <th className="num">vs low</th><th>Verdict</th>
                </tr>
              </thead>
              <tbody>
                {cars.data.items.map((car) => <CarRow key={`${car.source}:${car.id}`} car={car} />)}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  )
}
