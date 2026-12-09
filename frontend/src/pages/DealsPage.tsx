// The deals explorer: every priced car, filtered, sorted and paged on the
// server. The filters live in the address bar (src/filters.ts).
import { useCallback, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useCars, useFacets, useMe } from '../api/queries'
import CarList from '../components/CarList'
import FilterPanel from '../components/FilterPanel'
import Pager from '../components/Pager'
import { activeCount, PAGE_SIZE, readFilters, SORTS, toQuery, writeFilters, type Filters } from '../filters'
import { int } from '../format'
import usePageTitle from '../usePageTitle'

export default function DealsPage() {
  usePageTitle('Deals')
  const [params, setParams] = useSearchParams()
  const filters = readFilters(params)
  const isAdmin = useMe().data?.role === 'admin'
  const facets = useFacets()
  const cars = useCars(toQuery(filters, isAdmin))
  const [showFilters, setShowFilters] = useState(false)

  // any filter change starts again from page 1
  const change = useCallback((next: Partial<Filters>) => {
    setParams((current) => writeFilters({ ...readFilters(current), page: 1, ...next }))
  }, [setParams])
  const goToPage = (page: number) => {
    change({ page })
    window.scrollTo({ top: 0 })
  }

  const active = activeCount(filters)
  return (
    <div className="explorer">
      <aside className={`explorer-filters ${showFilters ? 'open' : ''}`}>
        <FilterPanel filters={filters} facets={facets.data} isAdmin={isAdmin} onChange={change} />
      </aside>

      <section className="explorer-results" aria-live="polite" aria-busy={cars.isFetching}>
        <div className="results-head">
          <h1>Deals</h1>
          <button type="button" className="filters-toggle" aria-expanded={showFilters}
            onClick={() => setShowFilters(!showFilters)}>
            Filters{active > 0 && ` (${active})`}
          </button>
          <label className="sort">
            <span className="muted">Sort</span>
            <select value={filters.sort} onChange={(e) => change({ sort: e.target.value as Filters['sort'] })}>
              {SORTS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
            </select>
          </label>
        </div>

        {cars.isPending && <p className="muted">Loading…</p>}
        {cars.isError && <p className="error">{cars.error.message}</p>}
        {cars.data && !cars.data.report_built && (
          <p className="notice">No prices yet: the cars need to be priced once with this version
            (the nightly job or <b>Update database</b> does it).</p>
        )}
        {cars.data?.report_built && (
          <>
            <p className="muted count-line">
              {int(cars.data.total)} {cars.data.total === 1 ? 'car' : 'cars'}
              {cars.isFetching && !cars.isPending && ' · updating…'}
            </p>
            {cars.data.items.length > 0
              ? <CarList cars={cars.data.items} showLabels={isAdmin} />
              : (
                <p className="notice">
                  No cars match these filters.
                  {/* When the scrapers have paused for a while, every car is
                      "not seen lately", which the default view hides. */}
                  {!filters.includeStale && (
                    <> Cars no scrape has seen lately are hidden.{' '}
                      <button type="button" className="link" onClick={() => change({ includeStale: true })}>
                        Show them
                      </button>
                    </>
                  )}
                </p>
              )}
            <Pager page={filters.page} pageSize={PAGE_SIZE} total={cars.data.total} onPage={goToPage} />
          </>
        )}
      </section>
    </div>
  )
}
