import { useEffect } from 'react'

/** The browser tab's title for the current page. */
export default function usePageTitle(title: string) {
  useEffect(() => {
    document.title = `${title} · Car deals`
  }, [title])
}
