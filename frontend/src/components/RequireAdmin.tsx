// Admin pages: a viewer who opens one by its address gets a plain refusal
// (the server would refuse every request the page makes anyway).
import type { ReactNode } from 'react'
import { useMe } from '../api/queries'

export default function RequireAdmin({ children }: { children: ReactNode }) {
  const me = useMe()
  if (me.data?.role !== 'admin') {
    return (
      <section className="notice">
        <h1>Admins only</h1>
        <p>This page is for the people who run the scrapers.</p>
      </section>
    )
  }
  return children
}
