import type { TouchKind } from '../../protocol/types'

/** Holding this long is a caress; releasing earlier, a tap. */
export const HOLD_MS = 450
/** While the caress goes on, it is repeated: ignored if the character is still reacting. */
export const REPEAT_MS = 1500

/** Tells a tap from a caress (press and hold, moving or not) on one zone. */
export class TouchGesture {
  private zone: string | null = null
  private stroked = false
  private timer: ReturnType<typeof setTimeout> | null = null

  private onTouch: (zone: string, kind: TouchKind) => void = () => undefined

  listen(onTouch: (zone: string, kind: TouchKind) => void): void {
    this.onTouch = onTouch
  }

  press(zone: string | null): void {
    this.cancel()
    if (zone === null) return
    this.zone = zone
    this.timer = setTimeout(this.stroke, HOLD_MS)
  }

  /** Sliding off the zone ends the gesture: what was pressed is what is touched. */
  move(zone: string | null): void {
    if (this.zone !== null && zone !== this.zone) this.cancel()
  }

  release(): void {
    const { zone, stroked } = this
    this.cancel()
    if (zone !== null && !stroked) this.onTouch(zone, 'tap')
  }

  cancel(): void {
    if (this.timer !== null) clearTimeout(this.timer)
    this.timer = null
    this.zone = null
    this.stroked = false
  }

  private readonly stroke = () => {
    if (this.zone === null) return
    this.stroked = true
    this.timer = setTimeout(this.stroke, REPEAT_MS)
    this.onTouch(this.zone, 'stroke')
  }
}
