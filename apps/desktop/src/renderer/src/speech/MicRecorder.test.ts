import { describe, expect, it } from 'vitest'

import { pickMimeType, rmsLevel, SILENT_LEVEL, toBase64 } from './MicRecorder'

describe('MicRecorder helpers', () => {
  it('prefers opus in webm, then ogg', () => {
    expect(pickMimeType(() => true)).toBe('audio/webm;codecs=opus')
    expect(pickMimeType((type) => type.startsWith('audio/ogg'))).toBe('audio/ogg;codecs=opus')
    expect(pickMimeType(() => false)).toBe('')
  })

  it('encodes large recordings to base64 without overflowing the stack', () => {
    const bytes = new Uint8Array(200_000).map((_, i) => i % 256)
    const decoded = Uint8Array.from(atob(toBase64(bytes)), (char) => char.charCodeAt(0))
    expect(decoded).toEqual(bytes)
  })

  it('tells silence apart from quiet speech', () => {
    expect(rmsLevel(new Float32Array(1024))).toBe(0)
    expect(rmsLevel(new Float32Array(1024).fill(0.001))).toBeLessThan(SILENT_LEVEL)
    expect(rmsLevel(new Float32Array(1024).fill(0.03))).toBeGreaterThan(SILENT_LEVEL)
  })
})
