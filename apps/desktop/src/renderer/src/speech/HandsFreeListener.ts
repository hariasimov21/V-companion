import { openMicrophone } from './audioDevices'
import { rmsLevel } from './MicRecorder'
import { FRAME_MS, SpeechDetector } from './SpeechDetector'
import { encodeWav } from './wav'

/** Whisper's native rate. */
const SAMPLE_RATE = 16_000
/** Audio kept from before speech is detected, so the first syllable is not cut. */
const PRE_ROLL_FRAMES = Math.round(600 / FRAME_MS)
/** After the character stops, its voice still rings in the room (or in Bluetooth delay). */
const TAIL_FRAMES = Math.round(350 / FRAME_MS)

/**
 * `listen`: waiting for the user. `interrupt`: the character is talking and may be cut off.
 * `paused`: the microphone stays open but everything it hears is thrown away.
 */
export type ListenMode = 'listen' | 'interrupt' | 'paused'

export interface HandsFreeEvents {
  /** The microphone is open and being heard (opening it can take seconds). */
  onReady: () => void
  onSpeechStart: () => void
  /** A whole sentence, as a WAV file. */
  onSpeech: (wav: Uint8Array) => void
  /** Speech in progress was thrown away because listening was paused. */
  onDiscard: () => void
  /** The microphone was unplugged or its permission revoked. */
  onLost: () => void
}

/** Turns an open microphone into sentences, without pressing anything. */
export class HandsFreeListener {
  private stream: MediaStream | null = null
  private context: AudioContext | null = null
  private readonly detector = new SpeechDetector()
  private buffer: Float32Array[] = []
  private speaking = false
  private mode: ListenMode = 'listen'
  private ignoreFrames = 0
  /** Distinguishes this start from one cancelled while the browser asked for permission. */
  private session = 0

  private events: HandsFreeEvents | null = null

  async start(deviceId: string, events: HandsFreeEvents): Promise<void> {
    this.stop()
    this.events = events
    const session = this.session
    const stream = await openMicrophone(deviceId)
    if (session !== this.session) {
      stream.getTracks().forEach((track) => track.stop())
      return
    }
    this.stream = stream
    stream.getAudioTracks()[0]?.addEventListener('ended', () => {
      if (this.stream === stream) events.onLost()
    })
    // No output device: otherwise its clock drives the capture, and a stalled one (WSLg,
    // Bluetooth) would leave gaps in what is heard.
    const options: AudioContextOptions & { sinkId: { type: 'none' } } = {
      sampleRate: SAMPLE_RATE,
      sinkId: { type: 'none' },
    }
    const context = new AudioContext(options)
    this.context = context
    await context.audioWorklet.addModule(new URL('mic-capture.worklet.js', document.baseURI).href)
    if (session !== this.session) return
    const capture = new AudioWorkletNode(context, 'mic-capture')
    capture.port.onmessage = (event: MessageEvent<Float32Array>) => {
      if (session === this.session) this.push(event.data)
    }
    context.createMediaStreamSource(stream).connect(capture)
    capture.connect(context.destination) // outputs silence; keeps the node running
    events.onReady()
  }

  /** Closes the microphone. */
  stop(): void {
    this.session += 1
    this.stream?.getTracks().forEach((track) => track.stop())
    this.stream = null
    void this.context?.close()
    this.context = null
    this.reset()
  }

  setMode(mode: ListenMode): void {
    if (mode === this.mode) return
    if (this.mode === 'paused') this.ignoreFrames = TAIL_FRAMES
    this.mode = mode
    if (mode !== 'paused') return
    const interrupted = this.speaking
    this.reset()
    if (interrupted) this.events?.onDiscard()
  }

  push(frame: Float32Array): void {
    if (this.mode === 'paused') return
    if (this.ignoreFrames > 0) {
      this.ignoreFrames -= 1
      return
    }
    this.buffer.push(frame)
    const event = this.detector.push(rmsLevel(frame), this.mode === 'interrupt')
    if (event === 'start') {
      this.speaking = true
      this.events?.onSpeechStart()
    } else if (event === 'end') {
      const sentence = this.buffer
      this.reset()
      this.events?.onSpeech(encodeWav(sentence, SAMPLE_RATE))
    } else if (!this.speaking && this.buffer.length > PRE_ROLL_FRAMES) {
      this.buffer.shift()
    }
  }

  private reset(): void {
    this.detector.stop()
    this.buffer = []
    this.speaking = false
  }
}
