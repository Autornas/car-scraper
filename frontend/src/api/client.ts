// The typed client for the REST API (scripts/web/api.py).
//
// `paths` and `components` are generated from the Python code by
// `npm run gen:api`: every URL, query parameter and response field below is
// checked by TypeScript against what the server really sends.
import createClient, { type Middleware } from 'openapi-fetch'
import type { components, operations, paths } from './schema'

export type Schemas = components['schemas']
export type CarSummary = Schemas['CarSummary']
export type CarDetail = Schemas['CarDetail']
export type CarPage = Schemas['CarPage']
export type Facets = Schemas['Facets']
export type Overview = Schemas['Overview']
export type Me = Schemas['Me']
export type Verdict = NonNullable<CarSummary['verdict']>
export type Label = NonNullable<CarSummary['label']>
export type Source = CarSummary['source']
export type Sort = NonNullable<CarQuery['sort']>
/** The query parameters of GET /api/v1/cars. */
export type CarQuery = NonNullable<operations['list_cars_api_v1_cars_get']['parameters']['query']>

/** A refusal from the server: its status and its plain-language message. */
export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

// Every refusal has the shape {ok: false, message}; turn it into an ApiError
// so callers (and TanStack Query) see one kind of failure.
const throwOnError: Middleware = {
  async onResponse({ response }) {
    if (response.ok) return undefined
    let message = `${response.status} ${response.statusText}`
    try {
      const body = await response.clone().json()
      if (body && typeof body.message === 'string') message = body.message
    } catch {
      // not JSON: keep the status line
    }
    throw new ApiError(response.status, message)
  },
}

// Same origin: in development Vite forwards /api to the Python server
// (vite.config.ts), in production the Python server serves this app itself.
export const api = createClient<paths>({ baseUrl: '' })
api.use(throwOnError)
