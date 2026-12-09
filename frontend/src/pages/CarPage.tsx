import { useParams } from 'react-router-dom'
import Placeholder from '../components/Placeholder'
import usePageTitle from '../usePageTitle'

export default function CarPage() {
  usePageTitle('Car')
  const { source, id } = useParams()
  return (
    <Placeholder title="Car details" oldHref="/report" oldLabel="Open the deals report">
      {`Price history, the usual price range, similar cars and the verdict for ${source}:${id} come with the deals explorer.`}
    </Placeholder>
  )
}
