/**
 * Finds where speech starts and ends from the loudness of consecutive 32 ms frames.
 * It only has to be good at *when*: whether it really was speech (and not a door or a
 * keyboard) is decided later by Whisper's own voice filter, which returns no text.
 */

export const FRAME_MS = 32
const frames = (ms: number) => Math.round(ms / FRAME_MS)

/** Never react below this RMS, however silent the room is. */
const MIN_START_LEVEL = 0.012
const MIN_STOP_LEVEL = 0.008
/** Speech must stand out from the room's own noise (fan, street) by these factors. */
const START_OVER_NOISE = 3
const STOP_OVER_NOISE = 2
/** The room's noise is the quietest moment of this window: speech always has gaps. */
const NOISE_WINDOW = frames(3000)
/** Loud frames needed within the window to call it speech: a short "sí" passes. */
const START_WINDOW = frames(260)
const START_LOUD = frames(160)
/** Interrupting the character takes more, so a cough does not silence it. */
const INTERRUPT_WINDOW = frames(450)
const INTERRUPT_LOUD = frames(350)
/** A pause this long ends the sentence; shorter ones are just breathing or thinking. */
const END_SILENCE = frames(900)
/** Constant loud noise must not record forever. */
const MAX_SPEECH = frames(30_000)

export type SpeechEvent = 'start' | 'end' | null

export class SpeechDetector {
  private levels: number[] = []
  private recentLoud: boolean[] = []
  private speaking = false
  private quiet = 0
  private length = 0

  push(level: number, interrupting = false): SpeechEvent {
    this.levels.push(level)
    if (this.levels.length > NOISE_WINDOW) this.levels.shift()
    const noise = Math.min(...this.levels)

    if (this.speaking) {
      this.length += 1
      this.quiet = level < Math.max(MIN_STOP_LEVEL, noise * STOP_OVER_NOISE) ? this.quiet + 1 : 0
      if (this.quiet < END_SILENCE && this.length < MAX_SPEECH) return null
      this.stop()
      return 'end'
    }

    this.recentLoud.push(level > Math.max(MIN_START_LEVEL, noise * START_OVER_NOISE))
    const window = interrupting ? INTERRUPT_WINDOW : START_WINDOW
    while (this.recentLoud.length > window) this.recentLoud.shift()
    const loud = this.recentLoud.filter(Boolean).length
    if (loud < (interrupting ? INTERRUPT_LOUD : START_LOUD)) return null
    this.speaking = true
    return 'start'
  }

  /** Forgets any speech in progress, but keeps what it learned about the room. */
  stop(): void {
    this.speaking = false
    this.recentLoud = []
    this.quiet = 0
    this.length = 0
  }
}
