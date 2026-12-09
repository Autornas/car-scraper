import { Link } from 'react-router-dom'
import usePageTitle from '../usePageTitle'

export default function NotFoundPage() {
  usePageTitle('Not found')
  return (
    <section className="notice">
      <h1>No such page</h1>
      <p><Link to="/">Back to the deals</Link></p>
    </section>
  )
}
