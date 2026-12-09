// The app's pages; the Python server sends index.html for each of these
// addresses (web/app.py) and the router shows the page. Pages with
// charts load on first visit, so the deals list doesn't wait for the chart
// library.
import { lazy } from 'react'
import { createBrowserRouter, RouterProvider } from 'react-router-dom'
import Layout from './components/Layout'
import DealsPage from './pages/DealsPage'
import NotFoundPage from './pages/NotFoundPage'

const CarPage = lazy(() => import('./pages/CarPage'))
const MarketPage = lazy(() => import('./pages/MarketPage'))
// the admin pages: only admins ever download them
const ControlPage = lazy(() => import('./pages/ControlPage'))
const LabelsPage = lazy(() => import('./pages/LabelsPage'))
const ModelsPage = lazy(() => import('./pages/ModelsPage'))
const WatchlistPage = lazy(() => import('./pages/WatchlistPage'))

const router = createBrowserRouter(
  [
    {
      element: <Layout />,
      children: [
        { index: true, element: <DealsPage /> },
        { path: 'market', element: <MarketPage /> },
        { path: 'cars/:source/:id', element: <CarPage /> },
        { path: 'admin', element: <ControlPage /> },
        { path: 'admin/labels', element: <LabelsPage /> },
        { path: 'admin/models', element: <ModelsPage /> },
        { path: 'admin/watchlist', element: <WatchlistPage /> },
        { path: '*', element: <NotFoundPage /> },
      ],
    },
  ],
)

export default function App() {
  return <RouterProvider router={router} />
}
