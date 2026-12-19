import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { HandsFreeListener } from './HandsFreeListener'

const FRAME = 512
const frame = (level: number) => new Float32Array(FRAME).fill(level)
const push = (listener: HandsFreeListener, level: number, count: number) => {
  for (let i = 0; i < count; i++) listener.push(frame(level))
}

const fakeEvents = () => ({
  onReady: vi.fn<() => void>(),
  onSpeechStart: vi.fn<() => void>(),
  onSpeech: vi.fn<(wav: Uint8Array) => void>(),
  onDiscard: vi.fn<() => void>(),
  onLost: vi.fn<() => void>(),
})

class FakeTrack extends EventTarget {
  stopped = false
  stop() {
    this.stopped = true
  }
}

describe('HandsFreeListener', () => {
  let track: FakeTrack
  let events: ReturnType<typeof fakeEvents>

  beforeEach(() => {
    track = new FakeTrack()
    const stream = { getTracks: () => [track], getAudioTracks: () => [track] }
    vi.stubGlobal('navigator', {
      mediaDevices: { getUserMedia: vi.fn().mockResolvedValue(stream) },
    })
    vi.stubGlobal(
      'AudioContext',
      class {
        audioWorklet = { addModule: () => Promise.resolve() }
        destination = {}
        createMediaStreamSource() {
          return { connect() {} }
        }
        close() {
          return Promise.resolve()
        }
      },
    )
    vi.stubGlobal(
      'AudioWorkletNode',
      class {
        port = { onmessage: null }
        connect() {}
      },
    )
    events = fakeEvents()
  })
  afterEach(() => void vi.unstubAllGlobals())

  it('sends a whole sentence, including the moment before it was detected', async () => {
    const listener = new HandsFreeListener()
    await listener.start('', events)
    expect(events.onReady).toHaveBeenCalledOnce()
    push(listener, 0, 60)
    push(listener, 0.1, 30)
    push(listener, 0, 40)
    expect(events.onSpeechStart).toHaveBeenCalledOnce()
    expect(events.onSpeech).toHaveBeenCalledOnce()
    const wav = events.onSpeech.mock.calls[0]?.[0] ?? new Uint8Array()
    expect(String.fromCharCode(...wav.subarray(0, 4))).toBe('RIFF')
    const sentFrames = (wav.length - 44) / 2 / FRAME
    expect(sentFrames).toBeGreaterThan(30 + 28) // speech + closing pause + pre-roll
    expect(sentFrames).toBeLessThan(30 + 28 + 20)
  })

  it('hears nothing while paused, nor the echo right after', async () => {
    const listener = new HandsFreeListener()
    await listener.start('', events)
    push(listener, 0, 30)
    listener.setMode('paused')
    push(listener, 0.1, 60)
    listener.setMode('listen')
    push(listener, 0.1, 10)
    push(listener, 0, 60)
    expect(events.onSpeechStart).not.toHaveBeenCalled()
  })

  it('reports a sentence cut short by a pause', async () => {
    const listener = new HandsFreeListener()
    await listener.start('', events)
    push(listener, 0, 30)
    push(listener, 0.1, 20)
    listener.setMode('paused')
    expect(events.onDiscard).toHaveBeenCalledOnce()
    expect(events.onSpeech).not.toHaveBeenCalled()
  })

  it('closes the microphone, also if turned off while asking for permission', async () => {
    const listener = new HandsFreeListener()
    const starting = listener.start('', events)
    listener.stop()
    await starting
    expect(events.onReady).not.toHaveBeenCalled()
    expect(track.stopped).toBe(true)
  })

  it('reports an unplugged microphone', async () => {
    const listener = new HandsFreeListener()
    await listener.start('', events)
    track.dispatchEvent(new Event('ended'))
    expect(events.onLost).toHaveBeenCalledOnce()
  })
})
