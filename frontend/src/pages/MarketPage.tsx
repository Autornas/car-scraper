// The market at a glance: the report's own figures. Charts (price by year,
// price drops) come with the deals explorer.
import { useOverview } from '../api/queries'
import { eur, int } from '../format'
import usePageTitle from '../usePageTitle'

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
