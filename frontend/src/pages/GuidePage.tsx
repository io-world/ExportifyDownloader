import { Marked } from 'marked'
import { useEffect } from 'react'
import { useLocation } from 'react-router'
// The guide in the project folder, built into the app, so the two always match.
import { usePageTitle } from '../title'
import guide from '../../../USER_GUIDE.md?raw'

/** The id GitHub gives a heading, so links such as #fixing-a-song work in the app too. */
const headingId = (text: string) =>
  text
    .toLowerCase()
    .replace(/<[^>]+>/g, '')
    .replace(/[^\p{L}\p{N}\s-]/gu, '')
    .trim()
    .replace(/\s/g, '-')

const markdown = new Marked({
  renderer: {
    heading({ tokens, depth, text }) {
      return `<h${depth} id="${headingId(text)}">${this.parser.parseInline(tokens)}</h${depth}>\n`
    },
    link({ href, title, tokens }) {
      const text = this.parser.parseInline(tokens)
      const titleAttribute = title ? ` title="${title}"` : ''
      // Links to other sites open in a new tab, so the app stays open.
      const target = /^https?:/.test(href) ? ' target="_blank" rel="noreferrer"' : ''
      return `<a href="${href}"${titleAttribute}${target}>${text}</a>`
    },
  },
})

// The guide is our own file, written with the app, so its HTML can be shown as it is.
const html = markdown.parse(guide, { async: false })

export function GuidePage() {
  const { hash } = useLocation()
  usePageTitle('Guide')

  // Opening /guide#settings jumps to that section.
  useEffect(() => {
    if (hash) document.getElementById(decodeURIComponent(hash.slice(1)))?.scrollIntoView()
  }, [hash])

  return <article className="guide" dangerouslySetInnerHTML={{ __html: html }} />
}
