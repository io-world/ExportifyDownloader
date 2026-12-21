import { useEffect } from 'react'

/** Shows the page in the browser tab, as "<title> · Crate". Leave title out while the page loads. */
export function usePageTitle(title?: string) {
  useEffect(() => {
    document.title = title ? `${title} · Crate` : 'Crate'
  }, [title])
}
