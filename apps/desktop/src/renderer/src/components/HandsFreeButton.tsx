import type { ListenMode } from '../speech/HandsFreeListener'
import type { MicState } from '../state/appState'

interface HandsFreeButtonProps {
  on: boolean
  mic: MicState
  mode: ListenMode
  onToggle: (on: boolean) => void
}

function label({ on, mic, mode }: HandsFreeButtonProps): string {
  if (!on) return '👂'
  if (mic === 'opening') return '👂 Abriendo…'
  if (mic === 'recording') return '👂 Te oigo…'
  if (mic === 'transcribing') return '👂 Transcribiendo…'
  return mode === 'paused' ? '👂 En pausa' : '👂 Escuchando'
}

/** Opens the microphone until it is pressed again: just talk, no button to hold. */
export function HandsFreeButton(props: HandsFreeButtonProps) {
  const { on, mic, onToggle } = props
  return (
    <button
      type="button"
      className={`hands-free ${on ? 'hands-free--on' : ''} ${on && mic === 'recording' ? 'hands-free--hearing' : ''}`}
      aria-label="Manos libres"
      aria-pressed={on}
      title={
        on
          ? 'Micrófono abierto: habla cuando quieras. Pulsa para cerrarlo.'
          : 'Manos libres: deja el micrófono abierto y habla sin pulsar nada'
      }
      onClick={() => onToggle(!on)}
    >
      {label(props)}
    </button>
  )
}
