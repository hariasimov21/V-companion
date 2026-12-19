/** A draft left untouched this long no longer counts as "writing". */
export const TYPING_IDLE_MS = 30_000

/**
 * Tells the backend when the user is typing or recording, so the character never speaks
 * first over them. Only changes are sent, never what is being written.
 */
export class UserActivitySignal {
  private typing: ReturnType<typeof setTimeout> | null = null
  private recording = false
  private reported = false

  constructor(private readonly report: (active: boolean) => void) {}

  typed(): void {
    this.clearTyping()
    this.typing = setTimeout(() => this.stoppedTyping(), TYPING_IDLE_MS)
    this.update()
  }

  /** The message was sent, or the draft emptied. */
  stoppedTyping(): void {
    this.clearTyping()
    this.update()
  }

  setRecording(recording: boolean): void {
    this.recording = recording
    this.update()
  }

  /** A new connection knows nothing about this window yet. */
  resend(): void {
    this.reported = false
    this.update()
  }

  dispose(): void {
    this.clearTyping()
  }

  private clearTyping(): void {
    if (this.typing) clearTimeout(this.typing)
    this.typing = null
  }

  private update(): void {
    const active = this.typing !== null || this.recording
    if (active === this.reported) return
    this.reported = active
    this.report(active)
  }
}
