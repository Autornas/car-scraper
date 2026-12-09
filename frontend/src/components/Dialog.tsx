// A modal dialog on the native <dialog> element: focus is trapped and Escape
// closes it for free. Clicking the dimmed backdrop closes it too.
import { useEffect, useId, useRef, type ReactNode } from 'react'

type Props = { open: boolean; onClose: () => void; title: string; children: ReactNode }

export default function Dialog({ open, onClose, title, children }: Props) {
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()

  useEffect(() => {
    const dialog = ref.current
    if (!dialog) return
    if (open && !dialog.open) dialog.showModal()
    if (!open && dialog.open) dialog.close()
  }, [open])

  return (
    <dialog ref={ref} className="dialog" aria-labelledby={titleId}
      onClose={onClose}
      onClick={(e) => { if (e.target === ref.current) onClose() }}>
      <header>
        <h2 id={titleId}>{title}</h2>
        <button type="button" className="dialog-x" onClick={onClose} aria-label="Close">×</button>
      </header>
      <div className="dialog-body">{children}</div>
    </dialog>
  )
}
