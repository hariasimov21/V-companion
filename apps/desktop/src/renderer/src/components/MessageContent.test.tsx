import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { MessageContent, MessageSources } from './MessageContent'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('MessageContent', () => {
  it('renders steps and code, and copies the code', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    vi.stubGlobal('navigator', { clipboard: { writeText } })
    render(
      <MessageContent
        markdown={'1. Actualiza:\n\n```bash\nsudo pacman -Syu\n```\n\nUsa `ffmpeg`.'}
      />,
    )
    expect(screen.getByText('sudo pacman -Syu')).toBeTruthy()
    expect(screen.getByText('ffmpeg').tagName).toBe('CODE')
    await act(async () => {
      fireEvent.click(screen.getByText('Copiar'))
    })
    expect(writeText).toHaveBeenCalledWith('sudo pacman -Syu')
    expect(screen.getByText('Copiado')).toBeTruthy()
  })

  it('never loads images or renders raw HTML from the model', () => {
    const { container } = render(
      <MessageContent markdown={'![x](https://tracker.example/pixel.png) <b>hola</b>'} />,
    )
    expect(container.querySelector('img')).toBeNull()
    expect(container.querySelector('b')).toBeNull()
  })

  it('only links to web pages, opened outside the app', () => {
    const { container } = render(
      <MessageContent markdown={'[wiki](https://wiki.archlinux.org) [mal](javascript:alert(1))'} />,
    )
    const links = container.querySelectorAll('a')
    expect(links).toHaveLength(1)
    expect(links[0]?.getAttribute('target')).toBe('_blank')
    expect(links[0]?.getAttribute('rel')).toContain('noopener')
    expect(screen.getByText('mal').tagName).toBe('SPAN')
  })

  it('lists the web sources as external links, dropping unsafe ones', () => {
    render(
      <MessageSources
        sources={[
          { title: 'ArchWiki', url: 'https://wiki.archlinux.org/title/Codecs' },
          { title: 'Truco', url: 'javascript:alert(1)' },
        ]}
      />,
    )
    const link = screen.getByText('ArchWiki').closest('a')
    expect(link?.getAttribute('href')).toBe('https://wiki.archlinux.org/title/Codecs')
    expect(link?.getAttribute('target')).toBe('_blank')
    expect(screen.getByText('Truco').closest('a')).toBeNull()
  })
})
