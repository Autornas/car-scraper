// A first page that proves the pieces connect: who you are, the report's
// figures and the best-priced cars, all through the typed API client.
// The real app shell (navigation, pages, theme) replaces this in step 3.
import { useQuery } from '@tanstack/react-query'
import { api, type CarSummary } from './api/client'

const eur = new Intl.NumberFormat('lt-LT', { style: 'currency', currency: 'EUR', maximumFractionDigits: 0 })

function useMe() {
  return useQuery({
    queryKey: ['me'],
    queryFn: async () => (await api.GET('/api/v1/me')).data!,
  })
}

function useOverview() {
  return useQuery({
    queryKey: ['overview'],
    queryFn: async () => (await api.GET('/api/v1/stats/overview')).data!,
  })
}

function useBestCars() {
  return useQuery({
    queryKey: ['cars', 'best'],
    queryFn: async () =>
      (await api.GET('/api/v1/cars', {
        params: { query: { sort: 'best', verdict: ['deal', 'unchecked'], page_size: 20 } },
      })).data!,
  })
}

function CarRow({ car }: { car: CarSummary }) {
  return (
    <tr>
      <td>{car.title ?? `${car.make} ${car.model}`}</td>
      <td className="num">{car.year}</td>
      <td className="num">{car.mileage_km ? `${car.mileage_km.toLocaleString('lt-LT')} km` : '—'}</td>
      <td className="num">{eur.format(car.price)}</td>
      <td className="num">{car.lo ? eur.format(car.lo) : '—'}</td>
      <td className="num">{car.vs_low_pct != null ? `${car.vs_low_pct}%` : '—'}</td>
      <td>{car.verdict ?? ''}</td>
    </tr>
  )
}

export default function App() {
  const me = useMe()
  const overview = useOverview()
  const cars = useBestCars()
  const error = me.error ?? overview.error ?? cars.error

  return (
    <main>
      <header>
        <h1>Car deals</h1>
        {me.data && <span className="who">{me.data.email} · {me.data.role}</span>}
      </header>

      {error && <p className="error">{error.message}</p>}

      {overview.data && (
        overview.data.report_built ? (
          <p className="summary">
            {overview.data.cars.toLocaleString('lt-LT')} cars, {overview.data.models} models ·
            median {overview.data.median_price ? eur.format(overview.data.median_price) : '—'} ·
            report built {overview.data.generated}
          </p>
        ) : (
          <p className="summary">No report yet: build it from the control page.</p>
        )
      )}

      {cars.isPending && <p>Loading…</p>}
      {cars.data && (
        <>
          <h2>Best priced ({cars.data.total.toLocaleString('lt-LT')} candidates)</h2>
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
        </>
      )}
    </main>
  )
}
