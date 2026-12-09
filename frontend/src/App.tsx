// The app's pages. Everything lives under /app (the Python server serves the
// built app there), so the router's paths are relative to it.
import { createBrowserRouter, RouterProvider } from 'react-router-dom'
import Layout from './components/Layout'
import { ControlPage, LabelsPage, ModelsPage } from './pages/AdminPages'
import CarPage from './pages/CarPage'
import DealsPage from './pages/DealsPage'
import MarketPage from './pages/MarketPage'
import NotFoundPage from './pages/NotFoundPage'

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
        { path: '*', element: <NotFoundPage /> },
      ],
    },
  ],
  { basename: '/app' },
)

export default function App() {
  return <RouterProvider router={router} />
}
