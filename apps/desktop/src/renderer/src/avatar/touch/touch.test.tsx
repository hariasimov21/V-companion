import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { HOLD_MS, REPEAT_MS, TouchGesture } from './TouchGesture'
import { TouchLayer } from './TouchLayer'
import { zoneAt } from './zones'

const ZONES = [
  { id: 'head', areas: [{ x: 0.3, y: 0.1, width: 0.2, height: 0.1 }] },
  { id: 'skirt', areas: [{ x: 0.1, y: 0.15, width: 0.6, height: 0.5 }] },
]

beforeEach(() => void vi.useFakeTimers())
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

it('finds the zone under a point, the first one winning', () => {
  expect(zoneAt(ZONES, 0.4, 0.18)).toBe('head')
  expect(zoneAt(ZONES, 0.4, 0.4)).toBe('skirt')
  expect(zoneAt(ZONES, 0.9, 0.9)).toBeNull()
})

describe('TouchGesture', () => {
  it('tells a tap from a caress, which repeats while held', () => {
    const onTouch = vi.fn()
    const gesture = new TouchGesture()
    gesture.listen(onTouch)
    gesture.press('head')
    gesture.release()
    expect(onTouch.mock.calls).toEqual([['head', 'tap']])
    gesture.press('head')
    vi.advanceTimersByTime(HOLD_MS + REPEAT_MS)
    gesture.release()
    vi.advanceTimersByTime(REPEAT_MS * 3)
    expect(onTouch.mock.calls.slice(1)).toEqual([
      ['head', 'stroke'],
      ['head', 'stroke'],
    ])
  })

  it('forgets a press that slides off its zone', () => {
    const onTouch = vi.fn()
    const gesture = new TouchGesture()
    gesture.listen(onTouch)
    gesture.press('head')
    gesture.move('skirt')
    vi.advanceTimersByTime(HOLD_MS * 2)
    gesture.release()
    expect(onTouch).not.toHaveBeenCalled()
  })
})

describe('TouchLayer', () => {
  const tapHead = () => {
    const layer = screen.getByTestId('touch-layer')
    layer.getBoundingClientRect = () => new DOMRect(0, 0, 100, 100)
    fireEvent(layer, new MouseEvent('pointerdown', { bubbles: true, clientX: 40, clientY: 15 }))
    fireEvent(layer, new MouseEvent('pointerup', { bubbles: true, clientX: 40, clientY: 15 }))
  }

  it('reports touches only while the character is free', () => {
    const onTouch = vi.fn()
    const view = render(<TouchLayer zones={ZONES} enabled bubble={null} onTouch={onTouch} />)
    tapHead()
    expect(onTouch).toHaveBeenCalledWith('head', 'tap')
    view.rerender(<TouchLayer zones={ZONES} enabled={false} bubble={null} onTouch={onTouch} />)
    tapHead()
    expect(onTouch).toHaveBeenCalledOnce()
  })

  it('shows what the character says', () => {
    render(
      <TouchLayer
        zones={ZONES}
        enabled={false}
        bubble={{ id: 1, text: '¡Oiga!', emotion: 'annoyed' }}
        onTouch={vi.fn()}
      />,
    )
    expect(screen.getByRole('status').textContent).toBe('¡Oiga!')
    expect(screen.getByText('💢')).toBeTruthy()
  })
})
