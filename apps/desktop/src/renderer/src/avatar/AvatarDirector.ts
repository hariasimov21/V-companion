import type { AssistantMessageEvent, AssistantPhase, TouchReactionEvent } from '../protocol/types'
import type { AvatarController, AvatarExpression } from './AvatarController'

/** The face of a touch reaction lingers a moment before going back to the previous one. */
const TOUCH_LINGER_MS = 1200
const THINKING_EXPRESSION = { emotion: 'thinking', intensity: 0.6 } as const

/**
 * Translates protocol events into avatar commands. This is the seam between the agent
 * world (phases, assistant messages) and the rendering world (AvatarController).
 */
export class AvatarDirector {
  /** The face left by the conversation, to return to after a touch. */
  private mood: AvatarExpression = { emotion: 'neutral', intensity: 0.5 }
  private touched = false
  private linger: ReturnType<typeof setTimeout> | null = null

  constructor(private readonly avatar: AvatarController) {}

  onPhaseChanged(phase: AssistantPhase): void {
    if (phase === 'thinking') this.endTouch()
    if (phase === 'idle' && this.touched) {
      this.linger ??= setTimeout(() => {
        this.endTouch()
        void this.avatar.setExpression(this.mood)
      }, TOUCH_LINGER_MS)
    }
    if (phase === 'thinking') void this.avatar.setExpression(THINKING_EXPRESSION)
    this.avatar.setSpeaking(phase === 'speaking')
    if (phase !== 'speaking') this.avatar.setMouthOpen(0)
  }

  /** Back to a calm, neutral pose (e.g. a different character took over). */
  reset(): void {
    this.endTouch()
    this.mood = { emotion: 'neutral', intensity: 0.5 }
    void this.avatar.setExpression(this.mood)
    this.avatar.setSpeaking(false)
    this.avatar.setMouthOpen(0)
  }

  onAssistantMessage(message: AssistantMessageEvent): void {
    this.endTouch()
    this.mood = { emotion: message.emotion, intensity: message.emotion_intensity }
    void this.avatar.setExpression(this.mood)
    if (message.gesture !== 'none') void this.avatar.playMotion(message.gesture)
    if (message.look_at_user) this.avatar.lookAt(0, 0)
  }

  onTouchReaction(reaction: TouchReactionEvent): void {
    this.endTouch()
    this.touched = true
    void this.avatar.setExpression({
      emotion: reaction.emotion,
      intensity: reaction.emotion_intensity,
    })
    if (reaction.gesture !== 'none') void this.avatar.playMotion(reaction.gesture)
    this.avatar.lookAt(0, 0)
  }

  private endTouch(): void {
    if (this.linger !== null) clearTimeout(this.linger)
    this.linger = null
    this.touched = false
  }
}
