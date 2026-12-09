// A task's live output, one pane per site side by side, so who printed a
// line is never in doubt. Scrapers start their lines with "[site] "; lines
// no site owns (step headings, the report build) show in every pane.
import { useEffect, useRef } from 'react'
import type { Schemas } from '../../api/client'
import { ago } from '../../format'

const ERROR = /traceback|error|failed|http (4|5)\d\d|refus|challenge|cut short|no response/i
const TAG = /^(\s*)\[(\w+)\] /

type Props = {
  sites: string[]
  lines: string[]
  status: Schemas['TaskState']['sites'] | undefined
  idle: string
  follow: boolean
  onFollowChange: (follow: boolean) => void
}

function Pane({ site, lines, info, idle, follow, onFollowChange }: {
  site: string; lines: [string, boolean][]; info: Schemas['SiteOutput'] | undefined
  idle: string; follow: boolean; onFollowChange: (follow: boolean) => void
}) {
  const pre = useRef<HTMLPreElement>(null)
  useEffect(() => {
    if (follow && pre.current) pre.current.scrollTop = pre.current.scrollHeight
  }, [lines, follow])

  let state = <span className="muted">no output yet</span>
  if (info?.state === 'blocked') {
    state = <span className="bad">problem {ago(info.problem_at)}: {info.problem?.replace(/^!\s*/, '')}</span>
  } else if (info) {
    state = <span className="good">answering · last line {ago(info.at)}{info.problem && ` · earlier problem ${ago(info.problem_at)}`}</span>
  }
  return (
    <div className="pane">
      <div className="pane-head"><b>{site}</b> {state}</div>
      <pre ref={pre} tabIndex={0} aria-label={`${site} output`}
        onScroll={(e) => {
          const el = e.currentTarget
          onFollowChange(el.scrollHeight - el.scrollTop - el.clientHeight < 30)
        }}>
        {lines.length === 0 ? idle : lines.map(([line, own], i) => {
          const heading = line.trimStart().startsWith('▶')
          const cls = heading ? 'step' : own && ERROR.test(line) ? 'err' : undefined
          return cls ? <span key={i} className={cls}>{line}</span> : line
        })}
      </pre>
    </div>
  )
}

export default function OutputPanes({ sites, lines, status, idle, follow, onFollowChange }: Props) {
  const shown = sites.length ? sites : ['output']
  return (
    <div className="panes">
      {shown.map((site) => {
        const mine: [string, boolean][] = []
        for (const line of lines) {
          const match = line.match(TAG)
          if (match && sites.includes(match[2])) {
            if (match[2] === site) mine.push([line.replace(TAG, '$1'), true])
          } else {
            mine.push([line, false])
          }
        }
        return <Pane key={site} site={site} lines={mine} info={status?.[site]} idle={idle}
          follow={follow} onFollowChange={onFollowChange} />
      })}
    </div>
  )
}
