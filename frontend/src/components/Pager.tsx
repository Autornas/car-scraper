// Previous / next with "page 3 of 120"; the page number lives in the URL.
import { int } from '../format'

type Props = { page: number; pageSize: number; total: number; onPage: (page: number) => void }

export default function Pager({ page, pageSize, total, onPage }: Props) {
  const pages = Math.max(1, Math.ceil(total / pageSize))
  if (pages <= 1) return null
  return (
    <nav className="pager" aria-label="Pages">
      <button type="button" disabled={page <= 1} onClick={() => onPage(page - 1)}>← Previous</button>
      <span className="muted">Page {int(page)} of {int(pages)}</span>
      <button type="button" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next →</button>
    </nav>
  )
}
