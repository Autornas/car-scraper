// The queries and changes the shell needs, wrapped for TanStack Query.
// Pages add their own next to them as they are built.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { applyTheme, rememberPrefs, type Prefs } from '../theme'
import { api, type Me } from './client'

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
