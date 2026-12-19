import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { TYPING_IDLE_MS, UserActivitySignal } from './UserActivitySignal'

describe('UserActivitySignal', () => {
  beforeEach(() => void vi.useFakeTimers())
  afterEach(() => void vi.useRealTimers())

  it('reports typing once and stops when the draft is abandoned', () => {
    const report = vi.fn()
    const signal = new UserActivitySignal(report)
    signal.typed()
    vi.advanceTimersByTime(TYPING_IDLE_MS - 1)
    signal.typed()
    expect(report.mock.calls).toEqual([[true]])
    vi.advanceTimersByTime(TYPING_IDLE_MS)
    expect(report.mock.calls).toEqual([[true], [false]])
  })

  it('stays active while recording, even after the message is sent', () => {
    const report = vi.fn()
    const signal = new UserActivitySignal(report)
    signal.typed()
    signal.setRecording(true)
    signal.stoppedTyping()
    expect(report.mock.calls).toEqual([[true]])
    signal.setRecording(false)
    expect(report.mock.calls).toEqual([[true], [false]])
  })

  it('tells a new connection again only if there is something to tell', () => {
    const report = vi.fn()
    const signal = new UserActivitySignal(report)
    signal.resend()
    expect(report).not.toHaveBeenCalled()
    signal.setRecording(true)
    signal.resend()
    expect(report.mock.calls).toEqual([[true], [true]])
  })
})
