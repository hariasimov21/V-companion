import { type ComponentPropsWithoutRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

import type { WebSource } from '../protocol/types'

/**
 * Detailed help from the character (steps, commands, code) rendered from Markdown.
 * Safe by construction: react-markdown never renders raw HTML, images are dropped (no
 * remote loads from model output) and links open outside the app.
 */
export function MessageContent({ markdown }: { markdown: string }) {
  return (
    <div className="message-content">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        disallowedElements={['img']}
        unwrapDisallowed
        components={{ pre: CodeBlock, a: ExternalLink }}
      >
        {markdown}
      </ReactMarkdown>
    </div>
  )
}

/** Pages a reply was based on, after the character searched the internet. */
export function MessageSources({ sources }: { sources: WebSource[] }) {
  return (
    <div className="message-sources">
      <span className="message-sources__label">Fuentes:</span>
      <ol>
        {sources.map((source) => (
          <li key={source.url}>
            <ExternalLink href={source.url} title={source.url}>
              {source.title || source.url}
            </ExternalLink>
          </li>
        ))}
      </ol>
    </div>
  )
}

function ExternalLink({ href, title, children }: ComponentPropsWithoutRef<'a'>) {
  const safe = typeof href === 'string' && /^https?:\/\//.test(href)
  if (!safe) return <span>{children}</span>
  return (
    <a href={href} title={title} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  )
}

function CodeBlock({ children }: ComponentPropsWithoutRef<'pre'>) {
  const [copied, setCopied] = useState(false)
  const code = textOf(children).replace(/\n$/, '')
  const copy = () => {
    navigator.clipboard
      ?.writeText(code)
      .then(() => {
        setCopied(true)
        setTimeout(() => setCopied(false), 1500)
      })
      .catch(() => undefined)
  }
  return (
    <div className="message-content__code">
      <button type="button" className="message-content__copy" onClick={copy}>
        {copied ? 'Copiado' : 'Copiar'}
      </button>
      <pre>{children}</pre>
    </div>
  )
}

/** Plain text of rendered children (the code element inside <pre>). */
function textOf(node: unknown): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node)
  if (Array.isArray(node)) return node.map(textOf).join('')
  if (node && typeof node === 'object' && 'props' in node) {
    return textOf((node as { props: { children?: unknown } }).props.children)
  }
  return ''
}
