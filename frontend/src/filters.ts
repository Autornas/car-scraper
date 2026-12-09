// The deals explorer's filters live in the address bar, so a search can be
// bookmarked, shared or reloaded. Only what differs from the defaults is
// written there: a plain / means "candidates, still listed, best first".
import type { CarQuery, Sort, Source, Verdict } from './api/client'

export type Filters = {
  q: string
  make: string
  model: string
  verdict: (Verdict | 'none')[]
  source: Source[]
  fuel: string[]
  gearbox: string[]
  body: string[]
  yearMin: number | null
  yearMax: number | null
  priceMin: number | null
  priceMax: number | null
  kmMax: number | null
  powerMin: number | null
  seller: 'any' | 'dealer' | 'private'
  labelled: 'any' | 'yes' | 'no'
  underOnly: boolean
  includeStale: boolean
  includeGone: boolean
  sort: Sort
  page: number
}

export const VERDICTS: { value: Verdict | 'none'; label: string }[] = [
  { value: 'deal', label: 'deal' },
  { value: 'unchecked', label: 'unchecked' },
  { value: 'damaged', label: 'damaged' },
  { value: 'problem', label: 'problem' },
  { value: 'not a real price', label: 'not a real price' },
  { value: 'none', label: 'no verdict' },
]

export const SORTS: { value: Sort; label: string }[] = [
  { value: 'best', label: 'Furthest under the usual price' },
  { value: 'price_asc', label: 'Cheapest first' },
  { value: 'price_desc', label: 'Dearest first' },
  { value: 'newest', label: 'Newest ads first' },
  { value: 'year_desc', label: 'Newest cars first' },
  { value: 'year_asc', label: 'Oldest cars first' },
  { value: 'km_asc', label: 'Lowest mileage first' },
  { value: 'drop_desc', label: 'Biggest price cut first' },
]

export const DEFAULTS: Filters = {
  q: '', make: '', model: '', verdict: ['deal', 'unchecked'], source: [], fuel: [], gearbox: [],
  body: [], yearMin: null, yearMax: null, priceMin: null, priceMax: null, kmMax: null,
  powerMin: null, seller: 'any', labelled: 'any', underOnly: false, includeStale: false,
  includeGone: false, sort: 'best', page: 1,
}

export const PAGE_SIZE = 50

const LISTS = ['verdict', 'source', 'fuel', 'gearbox', 'body'] as const
const NUMBERS = [['yearMin', 'year_min'], ['yearMax', 'year_max'], ['priceMin', 'price_min'],
  ['priceMax', 'price_max'], ['kmMax', 'km_max'], ['powerMin', 'kw_min']] as const
const FLAGS = [['underOnly', 'under'], ['includeStale', 'stale'], ['includeGone', 'gone']] as const

function number(text: string | null) {
  if (text == null || text === '') return null
  const value = Number(text)
  return Number.isFinite(value) && value >= 0 ? Math.round(value) : null
}

export function readFilters(params: URLSearchParams): Filters {
  const f: Filters = { ...DEFAULTS }
  f.q = params.get('q') ?? ''
  f.make = params.get('make') ?? ''
  f.model = f.make ? params.get('model') ?? '' : ''
  for (const key of LISTS) {
    // present but empty ("verdict=") means "none of them picked": every value
    if (params.has(key)) {
      const values = params.get(key)!.split(',').filter(Boolean)
      ;(f[key] as string[]) = key === 'verdict'
        ? values.filter((v) => VERDICTS.some((x) => x.value === v))
        : values
    }
  }
  for (const [key, name] of NUMBERS) f[key] = number(params.get(name))
  for (const [key, name] of FLAGS) {
    if (params.has(name)) f[key] = params.get(name) === '1'
  }
  const seller = params.get('seller')
  if (seller === 'dealer' || seller === 'private') f.seller = seller
  const labelled = params.get('labelled')
  if (labelled === 'yes' || labelled === 'no') f.labelled = labelled
  const sort = params.get('sort')
  if (SORTS.some((s) => s.value === sort)) f.sort = sort as Sort
  f.page = Math.max(1, number(params.get('page')) ?? 1)
  return f
}

export function writeFilters(f: Filters): URLSearchParams {
  const params = new URLSearchParams()
  if (f.q.trim()) params.set('q', f.q.trim())
  if (f.make) params.set('make', f.make)
  if (f.make && f.model) params.set('model', f.model)
  for (const key of LISTS) {
    const value = [...f[key]].sort().join(',')
    if (value !== [...DEFAULTS[key]].sort().join(',')) params.set(key, value)
  }
  for (const [key, name] of NUMBERS) if (f[key] != null) params.set(name, String(f[key]))
  for (const [key, name] of FLAGS) if (f[key] !== DEFAULTS[key]) params.set(name, f[key] ? '1' : '0')
  if (f.seller !== 'any') params.set('seller', f.seller)
  if (f.labelled !== 'any') params.set('labelled', f.labelled)
  if (f.sort !== DEFAULTS.sort) params.set('sort', f.sort)
  if (f.page > 1) params.set('page', String(f.page))
  return params
}

/** The API query for these filters. `isAdmin` adds the label filter. */
export function toQuery(f: Filters, isAdmin: boolean): CarQuery {
  return {
    q: f.q.trim() || undefined,
    make: f.make || undefined,
    model: f.make && f.model ? f.model : undefined,
    verdict: f.verdict,
    source: f.source,
    fuel: f.fuel,
    gearbox: f.gearbox,
    body: f.body,
    year_min: f.yearMin ?? undefined,
    year_max: f.yearMax ?? undefined,
    price_min: f.priceMin ?? undefined,
    price_max: f.priceMax ?? undefined,
    km_max: f.kmMax ?? undefined,
    power_min: f.powerMin ?? undefined,
    dealer: f.seller === 'any' ? undefined : f.seller === 'dealer',
    labelled: isAdmin && f.labelled !== 'any' ? f.labelled === 'yes' : undefined,
    under_only: f.underOnly,
    include_stale: f.includeStale,
    include_gone: f.includeGone,
    sort: f.sort,
    page: f.page,
    page_size: PAGE_SIZE,
  }
}

/** How many filters differ from the defaults (sort and page don't count). */
export function activeCount(f: Filters) {
  const params = writeFilters({ ...f, sort: DEFAULTS.sort, page: 1 })
  return [...params.keys()].length
}
