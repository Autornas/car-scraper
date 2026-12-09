// The admin area. Each page is built in the admin step; until then they
// point to the old control page, which still does all of this.
import Placeholder from '../components/Placeholder'
import RequireAdmin from '../components/RequireAdmin'
import usePageTitle from '../usePageTitle'

export function ControlPage() {
  usePageTitle('Control')
  return (
    <RequireAdmin>
      <Placeholder title="Control" oldHref="/admin" oldLabel="Open the old control page">
        Start and stop the scrapers with their live output, watcher health, backups and the audit log.
      </Placeholder>
    </RequireAdmin>
  )
}

export function LabelsPage() {
  usePageTitle('Labelling')
  return (
    <RequireAdmin>
      <Placeholder title="Labelling" oldHref="/report" oldLabel="Label cars in the report">
        The best unlabelled candidates one at a time, with keyboard shortcuts, and how often your labels agree with the verdicts.
      </Placeholder>
    </RequireAdmin>
  )
}

export function ModelsPage() {
  usePageTitle('Models')
  return (
    <RequireAdmin>
      <Placeholder title="Models" oldHref="/admin#models" oldLabel="Edit the model list">
        Which makes and models the scraper covers.
      </Placeholder>
    </RequireAdmin>
  )
}
