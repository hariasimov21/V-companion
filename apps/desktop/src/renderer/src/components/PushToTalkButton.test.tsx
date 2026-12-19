import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { PushToTalkButton } from './PushToTalkButton'

afterEach(cleanup)

describe('PushToTalkButton', () => {
  it('records while held and stops on release', () => {
    const onStart = vi.fn()
    const onStop = vi.fn()
    render(<PushToTalkButton mic="idle" canTalk onStart={onStart} onStop={onStop} />)
    const button = screen.getByLabelText('Mantén pulsado para hablar')
    button.setPointerCapture = () => undefined
    fireEvent.pointerDown(button, { pointerId: 1 })
    expect(onStart).toHaveBeenCalledOnce()
    fireEvent.pointerUp(button, { pointerId: 1 })
    expect(onStop).toHaveBeenCalledOnce()
  })

  it('holds the space bar to talk, except while typing', () => {
    const onStart = vi.fn()
    const onStop = vi.fn()
    render(
      <>
        <input aria-label="texto" />
        <PushToTalkButton mic="idle" canTalk onStart={onStart} onStop={onStop} />
      </>,
    )
    fireEvent.keyDown(window, { code: 'Space' })
    fireEvent.keyUp(window, { code: 'Space' })
    expect(onStart).toHaveBeenCalledOnce()
    expect(onStop).toHaveBeenCalledOnce()

    fireEvent.keyDown(screen.getByLabelText('texto'), { code: 'Space' })
    expect(onStart).toHaveBeenCalledOnce() // typing a space does not record
  })

  it('cannot start when the microphone is not usable', () => {
    const onStart = vi.fn()
    render(<PushToTalkButton mic="idle" canTalk={false} onStart={onStart} onStop={() => {}} />)
    expect(screen.getByLabelText<HTMLButtonElement>('Mantén pulsado para hablar').disabled).toBe(true)
    fireEvent.keyDown(window, { code: 'Space' })
    expect(onStart).not.toHaveBeenCalled()
  })
})
