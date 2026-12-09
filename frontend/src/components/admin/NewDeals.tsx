// Cheap cars the watcher found in its last scans, newest first.
import type { Schemas } from '../../api/client'
import { ago, eur, int, km } from '../../format'

type Deal = Schemas['NewDeal']

function similarText(d: Deal) {
  if (d.similar_n == null) return ''
  if (!d.similar_n) return 'no similar cars in the database yet'
  const text = `cheaper than ${int(d.similar_n - (d.similar_cheaper ?? 0))} of ${int(d.similar_n)} similar (median ${eur(d.similar_median)})`
  return d.verdict === 'maybe' ? `${text}, too few to be sure` : text
}

function Also({ also }: { also: string | null }) {
  if (!also) return null
  const [site, price, link] = also.split('|')
  return <> · <a href={link} target="_blank" rel="noreferrer noopener">also on {site} {price ? eur(Number(price)) : ''} ↗</a></>
}

export default function NewDeals({ deals, empty }: { deals: Deal[]; empty: string }) {
  if (!deals.length) return <p className="muted pad">{empty}</p>
  return (
    <ul className="new-deals">
      {deals.map((d) => {
        const under = d.lo && d.price ? Math.round(((d.lo - d.price) / d.lo) * 100) : null
        const verdict = d.verdict ?? 'other'
        return (
          <li key={`${d.source}:${d.id}`}>
            <div className="new-deal-top">
              <b>{d.watch ? <span className="star" title="Fits your watchlist">★ </span> : null}{d.title} {d.year}</b>
              <span className="num">{eur(d.price)}</span>
              <span className={`verdict v-${verdict.replaceAll(' ', '-')}`}>{verdict}</span>
            </div>
            <div className="muted small">
              {d.source} · typical asking {eur(d.mid)}{under != null && ` · ${under}% under the low end`}
              {d.km != null && ` · ${km(d.km)}`}{similarText(d) && ` · ${similarText(d)}`}
              {d.flags && ` · ${d.flags.split('|').join(', ')}`}<Also also={d.also} /> · {ago(d.found_at)} ·{' '}
              {d.link && <a href={d.link} target="_blank" rel="noreferrer noopener">open ↗</a>}
            </div>
          </li>
        )
      })}
    </ul>
  )
}
