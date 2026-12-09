// Which Autoplius models the database scraper covers: one make/model a line.
import { useState } from 'react'
import { useModelList, useSaveModelList } from '../api/queries'
import RequireAdmin from '../components/RequireAdmin'
import { int } from '../format'
import usePageTitle from '../usePageTitle'

function Editor({ initial, count }: { initial: string; count: number }) {
  const [text, setText] = useState(initial)
  const save = useSaveModelList()
  const lines = text.split('\n').filter((l) => l.trim() && !l.trim().startsWith('#')).length
  return (
    <>
      <textarea className="models-text" spellCheck={false} aria-label="Model list" value={text}
        onChange={(e) => setText(e.target.value)} />
      <div className="bar">
        <button type="button" className="primary" disabled={save.isPending || text === initial}
          onClick={() => save.mutate(text, { onSuccess: (saved) => setText(saved.text) })}>
          Save model list
        </button>
        <span className={`status ${save.isError ? 'bad' : save.isSuccess ? 'ok' : ''}`} role="status">
          {save.isPending ? 'Saving…' : save.isError ? save.error.message : save.isSuccess ? save.data.message
            : text === initial ? `${int(count)} models` : `${int(lines)} lines, not saved yet`}
        </span>
      </div>
    </>
  )
}

function Models() {
  usePageTitle('Models')
  const models = useModelList()
  return (
    <div className="models">
      <h1>Models</h1>
      <p className="muted">
        Autoplius models the database scraper covers, one <code>make/model</code> per line (for
        example <code>audi/a3</code>). The list starts as every make and model on Autoplius. Remove a
        line to switch that model off (its saved listings stay); add it back to switch it on. Only
        names from the site's catalogue are accepted. autogidas.lt is scraped per make and switched
        on or off as a whole in <code>config.toml</code>.
      </p>
      {models.isPending && <p className="muted">Loading…</p>}
      {models.isError && <p className="error">{models.error.message}</p>}
      {models.data && <Editor key={models.data.text} initial={models.data.text} count={models.data.count} />}
    </div>
  )
}

export default function ModelsPage() {
  return <RequireAdmin><Models /></RequireAdmin>
}
