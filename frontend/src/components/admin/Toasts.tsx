// Messages in the corner: a task finished, failed, or a site refused it.
export type Toast = { id: string; kind: 'error' | 'warning' | 'success'; title: string; message: string; link?: string }

export default function Toasts({ toasts, onDismiss }: { toasts: Toast[]; onDismiss: (id: string) => void }) {
  if (!toasts.length) return null
  return (
    <div className="toasts" role="alert">
      {toasts.map((t) => (
        <div key={t.id} className={`toast ${t.kind}`}>
          <button type="button" className="toast-x" aria-label="Dismiss" onClick={() => onDismiss(t.id)}>×</button>
          <b>{t.title}</b>
          <p>{t.message}</p>
          {t.link && <a href={t.link} target="_blank" rel="noreferrer noopener">Open the refused page</a>}
        </div>
      ))}
    </div>
  )
}
