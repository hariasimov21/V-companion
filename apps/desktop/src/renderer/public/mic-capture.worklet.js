/* global AudioWorkletProcessor, registerProcessor */
/** Hands the microphone's samples to the page in frames of 512 (32 ms at 16 kHz). */
const FRAME = 512

class MicCapture extends AudioWorkletProcessor {
  constructor() {
    super()
    this.frame = new Float32Array(FRAME)
    this.filled = 0
  }

  process(inputs) {
    const channel = inputs[0]?.[0]
    if (!channel) return true
    for (const sample of channel) {
      this.frame[this.filled++] = sample
      if (this.filled === FRAME) {
        this.port.postMessage(this.frame, [this.frame.buffer])
        this.frame = new Float32Array(FRAME)
        this.filled = 0
      }
    }
    return true
  }
}

registerProcessor('mic-capture', MicCapture)
