// The app's queries and changes, wrapped for TanStack Query. Query keys
// start with the resource name, so a change can refresh everything it touches
// (a new label: every car list, that car, the queue, the agreement figures).
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { applyTheme, rememberPrefs, type Prefs } from '../theme'
import { api, type CarQuery, type Label, type Me, type Schemas, type Source, type Verdict } from './client'

export function useMe() {
  return useQuery({
    queryKey: ['me'],
    queryFn: async () => (await api.GET('/api/v1/me')).data!,
    staleTime: 5 * 60_000,
  })
}

export function useOverview() {
  return useQuery({
    queryKey: ['overview'],
    queryFn: async () => (await api.GET('/api/v1/stats/overview')).data!,
  })
}

export function useFacets() {
  return useQuery({
    queryKey: ['facets'],
    queryFn: async () => (await api.GET('/api/v1/facets')).data!,
    staleTime: 10 * 60_000,
  })
}

/** A page of cars. The previous page stays on screen while the next loads. */
export function useCars(query: CarQuery) {
  return useQuery({
    queryKey: ['cars', query],
    queryFn: async () => (await api.GET('/api/v1/cars', { params: { query } })).data!,
    placeholderData: keepPreviousData,
  })
}

export function useCar(source: Source, id: string) {
  return useQuery({
    queryKey: ['car', source, id],
    queryFn: async () =>
      (await api.GET('/api/v1/cars/{source}/{ad_id}', { params: { path: { source, ad_id: id } } })).data!,
  })
}

export function useSimilarCars(source: Source, id: string) {
  return useQuery({
    queryKey: ['car', source, id, 'similar'],
    queryFn: async () =>
      (await api.GET('/api/v1/cars/{source}/{ad_id}/similar',
        { params: { path: { source, ad_id: id }, query: { limit: 30 } } })).data!,
  })
}

export function usePriceByYear(make: string | null, model: string | null) {
  return useQuery({
    queryKey: ['price-by-year', make, model],
    queryFn: async () =>
      (await api.GET('/api/v1/stats/price-by-year',
        { params: { query: { make: make || undefined, model: model || undefined } } })).data!,
    placeholderData: keepPreviousData,
  })
}

/** Set (or with label null, remove) your label on a car. Admins only. */
export function useSetLabel() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async ({ source, id, label }: { source: Source; id: string; label: Label | null }) => {
      const path = { source, ad_id: id }
      const response = label
        ? await api.PUT('/api/v1/cars/{source}/{ad_id}/label', { params: { path }, body: { label } })
        : await api.DELETE('/api/v1/cars/{source}/{ad_id}/label', { params: { path } })
      return response.data!
    },
    onSuccess: () => {
      for (const key of ['cars', 'car', 'label-queue', 'agreement']) {
        client.invalidateQueries({ queryKey: [key] })
      }
    },
  })
}

/** Save some of your settings; the theme changes at once, before the server answers. */
export function useSavePrefs() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (change: Partial<Prefs>) =>
      (await api.PATCH('/api/v1/me/prefs', { body: change })).data!,
    onMutate: (change) => {
      if (change.theme) applyTheme(change.theme)
    },
    onSuccess: (prefs) => {
      rememberPrefs(prefs)
      client.setQueryData<Me>(['me'], (me) => (me ? { ...me, prefs } : me))
    },
    onError: () => {
      // put back what the account still has
      const me = client.getQueryData<Me>(['me'])
      if (me) applyTheme(me.prefs.theme)
    },
  })
}

// ------------------------------------------------------------------ admin

/** The control page's view of tasks, watcher, database and backups, every 2 s. */
export function useAdminStatus() {
  return useQuery({
    queryKey: ['admin-status'],
    queryFn: async () => (await api.GET('/api/v1/admin/status')).data!,
    refetchInterval: 2000,
    refetchIntervalInBackground: false,
  })
}

export type JobTask = 'update' | 'rescrape_all' | 'build_report' | 'start_watcher'

export function useJobControl() {
  const client = useQueryClient()
  const refresh = () => client.invalidateQueries({ queryKey: ['admin-status'] })
  const start = useMutation({
    mutationFn: async (task: JobTask) =>
      (await api.POST('/api/v1/admin/jobs', { body: { task } })).data!,
    onSettled: refresh,
  })
  const stop = useMutation({
    mutationFn: async (runner: 'jobs' | 'watcher') =>
      (await api.DELETE('/api/v1/admin/jobs/{runner}', { params: { path: { runner } } })).data!,
    onSettled: refresh,
  })
  return { start, stop }
}

export function useModelList() {
  return useQuery({
    queryKey: ['admin-models'],
    queryFn: async () => (await api.GET('/api/v1/admin/models')).data!,
    staleTime: Infinity,
  })
}

export function useSaveModelList() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (text: string) => (await api.PUT('/api/v1/admin/models', { body: { text } })).data!,
    onSuccess: (saved) => client.setQueryData(['admin-models'], { text: saved.text, count: saved.count }),
  })
}

export function useWatchlist() {
  return useQuery({
    queryKey: ['admin-watchlist'],
    queryFn: async () => (await api.GET('/api/v1/admin/watchlist')).data!,
    staleTime: Infinity,
  })
}

export function useSaveWatchlist() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (body: Schemas['WatchlistChange']) =>
      (await api.PUT('/api/v1/admin/watchlist', { body })).data!,
    onSuccess: (saved) => {
      client.setQueryData(['admin-watchlist'], saved)
      client.invalidateQueries({ queryKey: ['admin-status'] })
    },
  })
}

export function useLabelQueue(verdict: Verdict[]) {
  return useQuery({
    queryKey: ['label-queue', verdict],
    queryFn: async () =>
      (await api.GET('/api/v1/labels/queue', { params: { query: { verdict, limit: 30 } } })).data!,
    placeholderData: keepPreviousData,
  })
}

export function useAgreement() {
  return useQuery({
    queryKey: ['agreement'],
    queryFn: async () => (await api.GET('/api/v1/labels/agreement')).data!,
  })
}
