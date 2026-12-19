const HEADER_BYTES = 44

/** Mono 16-bit WAV of consecutive blocks of samples (-1..1). */
export function encodeWav(blocks: Float32Array[], sampleRate: number): Uint8Array {
  const length = blocks.reduce((total, block) => total + block.length, 0)
  const bytes = new Uint8Array(HEADER_BYTES + length * 2)
  const view = new DataView(bytes.buffer)
  const ascii = (offset: number, text: string) => {
    for (let i = 0; i < text.length; i++) view.setUint8(offset + i, text.charCodeAt(i))
  }
  ascii(0, 'RIFF')
  view.setUint32(4, bytes.length - 8, true)
  ascii(8, 'WAVEfmt ')
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true) // PCM
  view.setUint16(22, 1, true) // mono
  view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate * 2, true)
  view.setUint16(32, 2, true)
  view.setUint16(34, 16, true)
  ascii(36, 'data')
  view.setUint32(40, length * 2, true)
  let offset = HEADER_BYTES
  for (const block of blocks) {
    for (const sample of block) {
      view.setInt16(offset, Math.max(-1, Math.min(1, sample)) * 32767, true)
      offset += 2
    }
  }
  return bytes
}
