import { useEffect } from 'react'

import type { MicState } from '../state/appState'

interface PushToTalkButtonProps {
  mic: MicState
  canTalk: boolean
  onStart: () => void
  onStop: () => void
}

const LABELS: Record<MicState, string> = {
  opening: '🎤',
  idle: '🎤',
  recording: '● Suelta para enviar',
  transcribing: 'Transcribiendo…',
}

/** Space bar while typing must still type a space. */
function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  return (
    target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT', 'BUTTON'].includes(target.tagName)
  )
}

/**
 * Hold to talk: the microphone records only while the button (or the space bar, when not
 * typing) is held down, and the recording is sent when released.
 */
export function PushToTalkButton({ mic, canTalk, onStart, onStop }: PushToTalkButtonProps) {
  useEffect(() => {
    const down = (event: KeyboardEvent) => {
      if (event.code !== 'Space' || event.repeat || isTypingTarget(event.target)) return
      event.preventDefault()
      if (canTalk) onStart()
    }
    const up = (event: KeyboardEvent) => {
      if (event.code !== 'Space' || isTypingTarget(event.target)) return
      event.preventDefault()
      onStop()
    }
    // Losing focus mid-press means the key-up never arrives: send what was said so far.
    const blur = () => onStop()
    window.addEventListener('keydown', down)
    window.addEventListener('keyup', up)
    window.addEventListener('blur', blur)
    return () => {
      window.removeEventListener('keydown', down)
      window.removeEventListener('keyup', up)
      window.removeEventListener('blur', blur)
    }
  }, [canTalk, onStart, onStop])

  const title = canTalk
    ? 'Mantén pulsado para hablar (o mantén la barra espaciadora)'
    : 'Micrófono no disponible ahora'
  return (
    <button
      type="button"
      className={`push-to-talk push-to-talk--${mic}`}
      title={mic === 'idle' ? title : undefined}
      aria-label="Mantén pulsado para hablar"
      aria-pressed={mic === 'recording'}
      disabled={mic === 'idle' && !canTalk}
      onPointerDown={(event) => {
        if (!canTalk) return
        event.currentTarget.setPointerCapture(event.pointerId)
        onStart()
      }}
      onPointerUp={onStop}
      onPointerCancel={onStop}
      onContextMenu={(event) => event.preventDefault()}
    >
      {LABELS[mic]}
    </button>
  )
}
