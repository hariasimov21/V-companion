/**
 * Push-to-talk recorder. The microphone is opened only while the user holds the button and
 * released as soon as they let go, so the browser's "recording" indicator is never on in
 * the background. The recording is compressed by the browser (opus) and transcribed
 * locally by the voice service.
 */

import { DEFAULT_DEVICE, openMicrophone } from './audioDevices'

/** Taps shorter than this are accidental presses, not speech. */
export const MIN_RECORDING_MS = 300
/** A stuck button must not record forever (the backend also caps the size). */
export const MAX_RECORDING_MS = 55_000

const PREFERRED_TYPES = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/webm']
/**
 * Loudest RMS seen while recording below which nothing reached the microphone (wrong or
 * muted device). Quiet speech is ~0.02-0.05; silence ~0.001.
 */
export const SILENT_LEVEL = 0.008
const LEVEL_SAMPLE_MS = 100

export interface Recording {
  mime: string
  base64: string
  durationMs: number
  /** Loudest RMS level during the recording (0..1). */
  level: number
}

export function rmsLevel(samples: Float32Array): number {
  if (samples.length === 0) return 0
  let sum = 0
  for (const sample of samples) sum += sample * sample
  return Math.sqrt(sum / samples.length)
}

export function pickMimeType(isSupported: (type: string) => boolean): string {
  return PREFERRED_TYPES.find(isSupported) ?? ''
}

/** Binary → base64 in slices: one huge String.fromCharCode call overflows the stack. */
export function toBase64(bytes: Uint8Array): string {
  let binary = ''
  const slice = 0x8000
  for (let i = 0; i < bytes.length; i += slice) {
    binary += String.fromCharCode(...bytes.subarray(i, i + slice))
  }
  return btoa(binary)
}

export class MicRecorder {
  private stream: MediaStream | null = null
  private recorder: MediaRecorder | null = null
  private chunks: Blob[] = []
  private startedAt = 0
  private timer: ReturnType<typeof setTimeout> | null = null
  private meter: { context: AudioContext; interval: ReturnType<typeof setInterval> } | null = null
  private level = 0

  get recording(): boolean {
    return this.recorder !== null
  }

  /**
   * Asks for the microphone (the browser prompts the first time) and starts recording.
   * `onTimeLimit` runs at MAX_RECORDING_MS so the owner can stop and send a stuck press.
   */
  async start(
    onTimeLimit: () => void = () => undefined,
    deviceId: string = DEFAULT_DEVICE,
  ): Promise<void> {
    if (this.recorder) return
    this.stream = await openMicrophone(deviceId)
    this.level = 0
    this.startMeter(this.stream)
    const mimeType = pickMimeType((type) => MediaRecorder.isTypeSupported(type))
    this.recorder = new MediaRecorder(this.stream, mimeType ? { mimeType } : undefined)
    this.chunks = []
    this.recorder.ondataavailable = (event) => {
      if (event.data.size > 0) this.chunks.push(event.data)
    }
    this.recorder.start()
    this.startedAt = performance.now()
    this.timer = setTimeout(onTimeLimit, MAX_RECORDING_MS)
  }

  /** Stops and returns the recording, or null when it was too short to be speech. */
  async stop(): Promise<Recording | null> {
    const recorder = this.recorder
    if (!recorder) return null
    const durationMs = performance.now() - this.startedAt
    const stopped = new Promise<void>((resolve) => {
      recorder.onstop = () => resolve()
    })
    recorder.stop()
    await stopped
    const mime = recorder.mimeType || 'audio/webm'
    this.sampleLevel()
    this.release()
    if (durationMs < MIN_RECORDING_MS) return null
    const bytes = new Uint8Array(await new Blob(this.chunks, { type: mime }).arrayBuffer())
    this.chunks = []
    return { mime: mime.replace(/\s+/g, ''), base64: toBase64(bytes), durationMs, level: this.level }
  }

  /** Discards the recording (e.g. the window lost focus mid-press). */
  cancel(): void {
    if (this.recorder && this.recorder.state !== 'inactive') this.recorder.stop()
    this.chunks = []
    this.release()
  }

  /** Tracks the loudest level, to tell "said nothing" apart from "mic not capturing". */
  private startMeter(stream: MediaStream): void {
    try {
      const context = new AudioContext()
      const analyser = context.createAnalyser()
      analyser.fftSize = 2048
      context.createMediaStreamSource(stream).connect(analyser)
      const block = new Float32Array(analyser.fftSize)
      const interval = setInterval(() => {
        analyser.getFloatTimeDomainData(block)
        this.level = Math.max(this.level, rmsLevel(block))
      }, LEVEL_SAMPLE_MS)
      this.meter = { context, interval }
    } catch {
      this.level = 1 // cannot measure: never block a recording because of the meter
    }
  }

  private sampleLevel(): void {
    // One last reading for very short recordings.
    if (!this.meter) return
    clearInterval(this.meter.interval)
  }

  private release(): void {
    if (this.timer) clearTimeout(this.timer)
    this.timer = null
    if (this.meter) {
      clearInterval(this.meter.interval)
      void this.meter.context.close()
      this.meter = null
    }
    this.stream?.getTracks().forEach((track) => track.stop())
    this.stream = null
    this.recorder = null
  }
}
