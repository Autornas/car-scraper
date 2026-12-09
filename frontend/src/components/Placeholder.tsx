// A page the new app doesn't have yet: what it will hold, and where the
// same thing works today on the old pages.
import { ExternalIcon } from './icons'

type Props = { title: string; children: string; oldHref?: string; oldLabel?: string }

export default function Placeholder({ title, children, oldHref, oldLabel }: Props) {
  return (
    <section className="notice">
      <h1>{title}</h1>
      <p>{children}</p>
      {oldHref && (
        <a className="button" href={oldHref}><ExternalIcon />{oldLabel ?? 'Open the old page'}</a>
      )}
    </section>
  )
}
