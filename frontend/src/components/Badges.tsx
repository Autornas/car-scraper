// Small labels that recur on every car: its verdict, your label, its site.
import type { CarSummary, Label } from '../api/client'
import { LABEL_TEXT, SITE_NAME } from '../carText'

const VERDICT_TEXT: Record<string, string> = {
  deal: 'Under its usual price; the ad was read and nothing wrong was found.',
  unchecked: "Under its usual price, but the ad hasn't been read yet.",
  damaged: 'The seller declared damage or a defect.',
  problem: 'The ad mentions a problem (not running, no TA, export, parts, import).',
  'not a real price': 'Far too cheap to be an asking price: a deposit, a lease payment, a typo.',
}


export function VerdictBadge({ verdict }: { verdict: CarSummary['verdict'] }) {
  if (!verdict) return null
  return (
    <span className={`verdict v-${verdict.replaceAll(' ', '-')}`} title={VERDICT_TEXT[verdict]}>
      {verdict}
    </span>
  )
}

export function LabelBadge({ label }: { label: Label | null }) {
  if (!label) return null
  return <span className="label-badge" title="Your label">✓ {LABEL_TEXT[label]}</span>
}

export function SiteBadge({ source }: { source: CarSummary['source'] }) {
  return <span className={`site site-${source}`}>{SITE_NAME[source]}</span>
}
