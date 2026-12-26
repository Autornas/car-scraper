// The control page: start and stop the scrapers, watch their output live,
// see whether the sites are answering, what the watcher found, and how the
// database and backups stand. Refreshed every 2 seconds.
import { useState } from 'react'
import type { Schemas } from '../api/client'
import { useAdminStatus, useJobControl, type JobTask } from '../api/queries'
import NewDeals from '../components/admin/NewDeals'
import OutputPanes from '../components/admin/OutputPanes'
import Toasts, { type Toast } from '../components/admin/Toasts'
import RequireAdmin from '../components/RequireAdmin'
import { ago, int } from '../format'
import usePageTitle from '../usePageTitle'

type Status = Schemas['AdminStatus']
type Task = Schemas['TaskState']

const TASKS: { action: JobTask; name: string; title: string; text: string; confirm?: string; main?: boolean }[] = [
  { action: 'update', name: 'update', title: 'Update database', main: true,
    text: 'Everything in one go: scrapes what is due on both sites at the same time, flags damaged cars, reads the best candidates\' ads and rebuilds the report. Stop any time; the next run resumes.' },
  { action: 'rescrape_all', name: 'full re-scrape', title: 'Full re-scrape',
    text: 'The same update, but every model again regardless of age. Several hours. Cars no longer on the sites leave the lists, but their last price still counts in the medians.',
    confirm: 'Re-scrape every model? This takes several hours.' },
  { action: 'build_report', name: 'report build', title: 'Rebuild report only',
    text: 'Refits the price model and refreshes the deal list without scraping. About a minute.' },
]

/** One health line per site for the watcher: failing, stale, or its last scan. */
function siteHealth(site: string, s: Schemas['WatcherSite'] | null, running: boolean): [string, string] {
  if (!s?.last) return [`${site}: never run yet`, '']
  if (s.failures) return [`${site}: failing, the last ${s.failures} scan(s) could not read the site · last good scan ${ago(s.last_ok)}`, 'bad']
  if (running && s.stale) return [`${site}: no successful scan for ${ago(s.last_ok).replace(' ago', '')}; check the output`, 'bad']
  return [`${site}: last scan ${ago(s.last.started_at)} · ${s.last.new} new on ${s.last.pages} page(s)`
    + (s.last.hit_cap ? ' · hit the page cap, older ads may be missing' : ''), s.last.hit_cap ? 'bad' : 'good']
}

/** A message for each task error and each finished task; ids say which run it was about. */
function taskToasts(tasks: (Task | null)[]): Toast[] {
  const out: Toast[] = []
  for (const task of tasks) {
    if (!task) continue
    const id = task.started_at ?? task.name
    if (task.error) {
      out.push(task.challenge_url
        ? { id: `${id}:e`, kind: 'error', title: `${new URL(task.challenge_url).hostname} refused a request`,
            message: 'The refused page was opened in your browser. Wait a while, then restart the task; finished work is kept.',
            link: task.challenge_url }
        : { id: `${id}:e`, kind: 'error', title: `${task.name}: error`, message: task.error })
    }
    if (task.status && ['failed', 'completed', 'stopped'].includes(task.status)) {
      const t = { id: `${id}:f` }
      if (task.status === 'failed' && !task.error) out.push({ ...t, kind: 'error', title: `${task.name} failed`, message: `Exited with code ${task.exit_code}. See the output.` })
      else if (task.status === 'stopped') out.push({ ...t, kind: 'warning', title: `${task.name} stopped`, message: 'Stopped from the control page.' })
      else if (task.status === 'completed' && task.name === 'watcher') out.push({ ...t, kind: 'error', title: 'Watcher stopped unexpectedly', message: 'Start it again to resume its scans.' })
      else if (task.status === 'completed') out.push({ ...t, kind: 'success', title: `${task.name} finished`, message: 'Completed successfully.' })
    }
  }
  return out
}

function Stat({ value, label }: { value: string; label: string }) {
  return <div className="cstat"><div className="v">{value}</div><div className="l">{label}</div></div>
}

function DatabaseCard({ status }: { status: Status }) {
  const db = status.database
  const b = status.backup
  return (
    <section className="card flush">
      <h2 className="card-title">Database</h2>
      <div className="cstats">
        <Stat value={int(db.listings)} label={db.gone ? `listings · ${int(db.gone)} no longer for sale` : 'listings'} />
        <Stat value={`${int(db.models_done)} / ${int(db.models_total)}`} label="models scraped" />
        <Stat value={ago(db.last_scraped)} label="last model scraped" />
        <Stat value={db.damaged == null ? '—' : int(db.damaged)}
          label={db.damage_checked ? `damaged · ${Math.round((db.damage_checked / Math.max(1, db.listings)) * 100)}% checked` : 'damaged · not checked yet'} />
        <Stat value={db.watcher ? int(db.watcher.new_24h) : '—'} label="new ads, last 24 h" />
        <Stat value={ago(db.report_built)} label="report built" />
      </div>
      <p className={`backupline ${b?.error ? 'bad' : ''}`}>
        {!b ? 'Backups are off (set [backup] dir in config.local.toml).'
          : b.error ? `Backup failed: ${b.error}`
          : b.last ? `Backup: ${ago(b.last)} to ${b.dir} · every ${b.every_days} days · ${b.count} kept`
          : `Backup: none yet · will be written to ${b.dir}`}
      </p>
    </section>
  )
}

function TasksCard({ status }: { status: Status }) {
  const { start, stop } = useJobControl()
  const task = status.task
  const running = task?.status === 'running' || task?.status === 'starting'
  const watching = status.watcher_task?.status === 'running'
  const busy = start.isPending || stop.isPending
  const error = start.error ?? stop.error
  const watcher = status.database.watcher
  return (
    <section className="card flush">
      <h2 className="card-title">Scrapers</h2>
      <div className={`task ${watching ? 'running' : ''}`}>
        <div className="task-text">
          <b>New-listing watcher</b>
          <p className="muted small">Reads each site's newest ads every 3 minutes, prices them, and opens the cheap ones to check for defects.</p>
          <p className="small">
            {Object.entries(watcher?.sites ?? {}).length === 0 ? <span className="muted">Never run yet.</span>
              : Object.entries(watcher!.sites).map(([site, s]) => {
                const [text, cls] = siteHealth(site, s, watching)
                return <span key={site} className={cls}>{text}<br /></span>
              })}
          </p>
        </div>
        <button type="button" disabled={busy} className={watching ? 'danger' : undefined}
          onClick={() => (watching ? stop.mutate('watcher') : start.mutate('start_watcher'))}>
          {watching ? 'Stop' : 'Start'}
        </button>
      </div>
      {running && !TASKS.some((t) => t.name === task.name) && (
        <div className="task running">
          <div className="task-text">
            <b>{task.name[0].toUpperCase() + task.name.slice(1)}</b>
            <p className="muted small">Started by itself {ago(task.started_at)}. It re-scrapes every model with ads and rebuilds the report, so there is no need for another update now.</p>
          </div>
          <button type="button" disabled={busy} className="danger" onClick={() => stop.mutate('jobs')}>Stop</button>
        </div>
      )}
      {TASKS.map((t) => {
        const mine = running && task?.name === t.name
        return (
          <div key={t.action} className={`task ${mine ? 'running' : ''}`}>
            <div className="task-text">
              <b>{t.title}</b>
              <p className="muted small">{t.text}</p>
            </div>
            <button type="button" disabled={busy || (running && !mine)}
              className={mine ? 'danger' : t.main ? 'primary' : undefined}
              onClick={() => {
                if (mine) stop.mutate('jobs')
                else if (!t.confirm || window.confirm(t.confirm)) start.mutate(t.action)
              }}>
              {mine ? 'Stop' : 'Start'}
            </button>
          </div>
        )
      })}
      {error && <p className="error pad">{error.message}</p>}
      <details className="more">
        <summary>Recent actions</summary>
        <ul className="audit">
          {status.audit.length === 0 && <li className="muted">Nothing yet.</li>}
          {status.audit.map((a, i) => (
            <li key={i}><b>{a.action}</b> {a.detail} <span className="muted">· {a.email} · {ago(a.at)}</span></li>
          ))}
        </ul>
      </details>
    </section>
  )
}

function Control() {
  usePageTitle('Control')
  const status = useAdminStatus()
  const [logSource, setLogSource] = useState<'job' | 'watcher'>('job')
  const [follow, setFollow] = useState(true)
  const [watchOnly, setWatchOnly] = useState(() => localStorage.getItem('watchOnly') === '1')
  const [toasts, setToasts] = useState<Toast[]>([])
  // Announce what changed since the last refresh; whatever had already
  // happened when the page opened is only marked as seen.
  const [seen, setSeen] = useState<Set<string> | null>(null)
  const [lastData, setLastData] = useState<Status | undefined>(undefined)
  if (status.data && status.data !== lastData) {
    setLastData(status.data)
    const all = taskToasts([status.data.task, status.data.watcher_task])
    if (seen === null) {
      setSeen(new Set(all.map((t) => t.id)))
    } else {
      const fresh = all.filter((t) => !seen.has(t.id))
      if (fresh.length) {
        setSeen(new Set([...seen, ...fresh.map((t) => t.id)]))
        setToasts([...toasts, ...fresh])
      }
    }
  }

  if (status.isPending) return <p className="muted">Loading…</p>
  if (status.isError && !status.data) return <p className="error">Control page not reachable: {status.error.message}</p>
  const s = status.data!
  const task = s.task
  const running = task?.status === 'running'
  const watching = s.watcher_task?.status === 'running'
  const watcher = s.database.watcher
  const only = watchOnly && !!watcher?.watchlist_set
  const deals = (only ? watcher?.watch_deals : watcher?.deals) ?? []

  return (
    <div className="control">
      <div className="page-head">
        <h1>Control</h1>
        <span className={`chip ${running || watching ? 'running' : task?.status === 'failed' ? 'failed' : ''}`} role="status">
          <span className="dot" />
          {status.isError ? 'Not reachable, retrying…'
            : (running ? `${task!.name} running · since ${new Date(task!.started_at!).toLocaleTimeString()}`
              : task ? `No task running · last: ${task.name} ${task.status}` : 'No task running')
              + (watching ? ' · watcher on' : ' · watcher off')}
        </span>
      </div>
      <div className="control-grid">
        <div className="control-col">
          <DatabaseCard status={s} />
          <TasksCard status={s} />
        </div>
        <div className="control-col">
          <section className="card flush">
            <h2 className="card-title">
              New deals
              {watcher?.watchlist_set && (
                <button type="button" className={`tab ${only ? 'on' : ''}`} aria-pressed={only}
                  onClick={() => { setWatchOnly(!watchOnly); localStorage.setItem('watchOnly', watchOnly ? '0' : '1') }}>
                  ★ Watchlist only
                </button>
              )}
              <span className="spacer" />
              <span className="muted small">
                {deals.length > 0 && `${deals.filter((d) => d.verdict === 'deal').length} confirmed of ${deals.length} ${only ? 'on your watchlist' : 'recent'}`}
              </span>
            </h2>
            <div className="deals-scroll">
              <NewDeals deals={deals} empty={only ? 'No recent deal fits your watchlist yet.' : 'Cars the watcher finds under their price range appear here.'} />
            </div>
          </section>
          <section className="card flush output">
            <h2 className="card-title">
              {logSource === 'job' ? (task ? `Output · ${task.name}` : 'Output') : 'Output · watcher'}
              <span className="tabs" role="group" aria-label="Whose output">
                <button type="button" className={`tab ${logSource === 'job' ? 'on' : ''}`} aria-pressed={logSource === 'job'} onClick={() => setLogSource('job')}>Tasks</button>
                <button type="button" className={`tab ${logSource === 'watcher' ? 'on' : ''}`} aria-pressed={logSource === 'watcher'} onClick={() => setLogSource('watcher')}>Watcher</button>
              </span>
              <span className="spacer" />
              <label className="small"><input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> Follow output</label>
            </h2>
            {logSource === 'job'
              ? <OutputPanes sites={s.sites} lines={s.logs} status={task?.sites} idle="No task started yet." follow={follow} onFollowChange={setFollow} />
              : <OutputPanes sites={s.sites} lines={s.watcher_logs} status={s.watcher_task?.sites} idle="The watcher has not printed anything yet." follow={follow} onFollowChange={setFollow} />}
          </section>
        </div>
      </div>
      <Toasts toasts={toasts} onDismiss={(id) => setToasts(toasts.filter((t) => t.id !== id))} />
    </div>
  )
}

export default function ControlPage() {
  return <RequireAdmin><Control /></RequireAdmin>
}
