import { describe, expect, it } from 'vitest'

import { FRAME_MS, SpeechDetector } from './SpeechDetector'

const VOICE = 0.08

/** Feeds `ms` of a steady level and returns the events with their time. */
function feed(detector: SpeechDetector, level: number, ms: number, interrupting = false) {
  const events: [string, number][] = []
  for (let t = 0; t < ms; t += FRAME_MS) {
    const event = detector.push(level, interrupting)
    if (event) events.push([event, t])
  }
  return events
}

describe('SpeechDetector', () => {
  it('starts on speech, survives short pauses and ends after a long one', () => {
    const detector = new SpeechDetector()
    expect(feed(detector, 0.001, 1000)).toEqual([])
    expect(feed(detector, VOICE, 1000).map(([event]) => event)).toEqual(['start'])
    expect(feed(detector, 0.001, 600)).toEqual([])
    expect(feed(detector, VOICE, 500)).toEqual([])
    expect(feed(detector, 0.001, 1200).map(([event]) => event)).toEqual(['end'])
  })

  it('ignores a click', () => {
    const detector = new SpeechDetector()
    feed(detector, 0.001, 1000)
    expect(feed(detector, 0.5, 64)).toEqual([])
    expect(feed(detector, 0.001, 1000)).toEqual([])
  })

  it('needs more to interrupt the character than to start a sentence', () => {
    const cough = 250
    const listening = new SpeechDetector()
    feed(listening, 0.001, 1000)
    expect(feed(listening, VOICE, cough)).toHaveLength(1)
    const interrupting = new SpeechDetector()
    feed(interrupting, 0.001, 1000, true)
    expect(feed(interrupting, VOICE, cough, true)).toEqual([])
    expect(feed(interrupting, VOICE, 400, true)).toHaveLength(1)
  })

  it('gets used to a constant noise and still hears speech over it', () => {
    const detector = new SpeechDetector()
    feed(detector, 0.001, 1000)
    const fan = feed(detector, 0.03, 10_000)
    expect(fan.map(([event]) => event)).toEqual(['start', 'end']) // only when it turns on
    expect(feed(detector, 0.03, 10_000)).toEqual([])
    expect(feed(detector, 0.15, 500).map(([event]) => event)).toEqual(['start'])
  })
})
