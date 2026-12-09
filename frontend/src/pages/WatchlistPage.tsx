// The watchlist: which new deals you hear about. Cars that fit get a star in
// the control page's New deals, and Telegram alerts go out only for them.
import { useState } from 'react'
import type { Schemas } from '../api/client'
import { useSaveWatchlist, useWatchlist } from '../api/queries'
import RequireAdmin from '../components/RequireAdmin'
import usePageTitle from '../usePageTitle'

type Watchlist = Schemas['Watchlist']
type NumberKey = 'price_min' | 'price_max' | 'year_min' | 'km_max' | 'min_discount'
const NUMBERS: { key: NumberKey; label: string }[] = [
  { key: 'price_min', label: 'Price from, €' }, { key: 'price_max', label: 'Price to, €' },
  { key: 'year_min', label: 'Year from' }, { key: 'km_max', label: 'Mileage up to, km' },
  { key: 'min_discount', label: 'At least % under the typical price' },
]

function telegramText(state: Schemas['WatchlistState']) {
  if (!state.telegram) return 'Telegram is not set up on this PC yet, so for now the watchlist only marks cars in New deals. To get a message on your phone for each one, add a bot token to data/secrets.toml (README, "Telegram alerts").'
  if (state.alerts_on) return 'Telegram is set up: you get a message for each new deal that fits.'
  return 'Telegram is set up, but deal alerts are switched off in config.toml ([alerts] deals).'
}

function Form({ initial }: { initial: Watchlist }) {
  const [makes, setMakes] = useState(initial.makes.join(', '))
  const [numbers, setNumbers] = useState<Record<NumberKey, string>>(() =>
    Object.fromEntries(NUMBERS.map(({ key }) => [key, initial[key] ? String(initial[key]) : ''])) as Record<NumberKey, string>)
  const [maybe, setMaybe] = useState(initial.include_maybe)
  const save = useSaveWatchlist()

  const value = (key: NumberKey) => Number(numbers[key]) || 0
  const submit = (clear: boolean) => save.mutate(clear
    ? { makes: '', include_maybe: false, price_min: 0, price_max: 0, year_min: 0, km_max: 0, min_discount: 0 }
    : { makes, include_maybe: maybe, price_min: value('price_min'), price_max: value('price_max'),
        year_min: value('year_min'), km_max: value('km_max'), min_discount: value('min_discount') }, {
    onSuccess: (saved) => {
      setMakes(saved.watchlist.makes.join(', '))
      setNumbers(Object.fromEntries(NUMBERS.map(({ key }) => [key, saved.watchlist[key] ? String(saved.watchlist[key]) : ''])) as Record<NumberKey, string>)
      setMaybe(saved.watchlist.include_maybe)
    },
  })

  return (
    <form className="watchlist-form" onSubmit={(e) => { e.preventDefault(); submit(false) }}>
      <label className="field wide">
        <span>Makes and models</span>
        <input value={makes} onChange={(e) => setMakes(e.target.value)} spellCheck={false}
          placeholder="bmw, audi a4, volkswagen/passat" />
        <small className="muted">Separated by commas. A make alone means all its models. Empty = every make.</small>
      </label>
      <div className="fields">
        {NUMBERS.map(({ key, label }) => (
          <label key={key} className="field">
            <span>{label}</span>
            <input type="number" min={0} value={numbers[key]} placeholder="any"
              onChange={(e) => setNumbers({ ...numbers, [key]: e.target.value })} />
          </label>
        ))}
      </div>
      <p className="muted small">The typical price is the median of similar cars in the database (same model, year ±1, mileage ±30%), or the price model's expected price when there are fewer than 5 of them.</p>
      <label className="check">
        <input type="checkbox" checked={maybe} onChange={(e) => setMaybe(e.target.checked)} />
        Also alert for "maybe" cars (too few similar cars to confirm the deal)
      </label>
      <div className="bar">
        <button type="submit" className="primary" disabled={save.isPending}>Save watchlist</button>
        <button type="button" disabled={save.isPending} onClick={() => submit(true)}>Clear</button>
        <span className={`status ${save.isError ? 'bad' : save.isSuccess ? 'ok' : ''}`} role="status">
          {save.isPending ? 'Saving…' : save.isError ? save.error.message : save.isSuccess ? save.data.message : ''}
        </span>
      </div>
    </form>
  )
}

function WatchlistEditor() {
  usePageTitle('Watchlist')
  const state = useWatchlist()
  return (
    <div className="watchlist">
      <h1>Watchlist</h1>
      <p className="muted">
        Say which new deals matter to you. Cars that fit get a ★ in New deals on the control page
        (with a <b>Watchlist only</b> filter there), and Telegram alerts are sent only for them.
        Leave everything empty to be told about every confirmed deal.
      </p>
      {state.isPending && <p className="muted">Loading…</p>}
      {state.isError && <p className="error">{state.error.message}</p>}
      {state.data && (
        <>
          <Form initial={state.data.watchlist} />
          <p className="muted">{telegramText(state.data)}</p>
        </>
      )}
    </div>
  )
}

export default function WatchlistPage() {
  return <RequireAdmin><WatchlistEditor /></RequireAdmin>
}
