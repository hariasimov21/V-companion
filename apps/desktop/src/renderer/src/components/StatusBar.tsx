import {
  type AppState,
  type DisplayStatus,
  selectCanSwitchModel,
  selectDisplayStatus,
} from '../state/appState'
import { AudioSettings } from './AudioSettings'
import { ModelPicker } from './ModelPicker'

const STATUS_LABELS: Record<DisplayStatus, string> = {
  idle: 'Idle',
  listening: 'Listening',
  thinking: 'Thinking',
  speaking: 'Speaking',
  error: 'Error',
  offline: 'Offline',
  loading: 'Cargando modelo…',
}

function Indicator({ label, active, title }: { label: string; active: boolean; title: string }) {
  return (
    <span className={`indicator ${active ? 'indicator--on' : 'indicator--off'}`} title={title}>
      {label} {active ? 'ON' : 'OFF'}
    </span>
  )
}

interface StatusBarProps {
  state: AppState
  onSelectModel?: (model: string) => void
  onToggleVoice?: (enabled: boolean) => void
  onToggleInitiative?: (enabled: boolean) => void
  voiceVolume?: number
  onVoiceVolume?: (volume: number) => void
  micDevice?: string
  onMicDevice?: (deviceId: string) => void
  speakerDevice?: string
  onSpeakerDevice?: (deviceId: string) => void
  canInterrupt?: boolean
  onCanInterrupt?: (on: boolean) => void
  /** Undefined: the character has no background, nothing to toggle. */
  sceneEffects?: boolean | undefined
  onSceneEffects?: (on: boolean) => void
}

export function StatusBar({
  state,
  onSelectModel = () => undefined,
  onToggleVoice = () => undefined,
  onToggleInitiative = () => undefined,
  voiceVolume = 1,
  onVoiceVolume = () => undefined,
  micDevice = '',
  onMicDevice = () => undefined,
  speakerDevice = '',
  onSpeakerDevice = () => undefined,
  canInterrupt = false,
  onCanInterrupt = () => undefined,
  sceneEffects,
  onSceneEffects = () => undefined,
}: StatusBarProps) {
  const status = selectDisplayStatus(state)
  const { session } = state

  return (
    <header className="status-bar">
      <div className="status-bar__group">
        <span className={`status-badge status-badge--${status}`} data-testid="status">
          {STATUS_LABELS[status]}
        </span>
        <span className="status-bar__item">
          Backend: <strong>{state.connection}</strong>
        </span>
        <span className="status-bar__item">
          Emotion: <strong>{state.emotion}</strong>
        </span>
      </div>
      <div className="status-bar__group">
        {session && session.aiModels.length > 0 && session.aiModel && (
          <ModelPicker
            models={session.aiModels}
            currentModel={session.aiModel}
            disabled={!selectCanSwitchModel(state)}
            onSelect={onSelectModel}
          />
        )}
        {session && (
          <span
            className={`indicator ${session.aiIsRemote ? 'indicator--remote' : 'indicator--off'}`}
            title={session.aiIsRemote ? 'Messages are sent to a remote AI API' : 'AI runs locally'}
          >
            AI: {session.aiProvider} {session.aiIsRemote ? '(remote)' : '(local)'}
          </span>
        )}
        {session && (
          <button
            type="button"
            className={`initiative-toggle ${session.initiativeEnabled ? 'initiative-toggle--on' : ''}`}
            aria-pressed={session.initiativeEnabled}
            title={
              session.initiativeEnabled
                ? 'El personaje puede hablarte primero (al volver, tras un silencio o de madrugada). Pulsa para silenciarlo.'
                : 'El personaje solo responde. Pulsa para que pueda hablarte primero.'
            }
            onClick={() => onToggleInitiative(!session.initiativeEnabled)}
          >
            💬 Iniciativa {session.initiativeEnabled ? 'ON' : 'OFF'}
          </button>
        )}
        {session && (
          <AudioSettings
            voiceAvailable={session.voiceAvailable}
            voiceEnabled={session.voiceEnabled}
            onToggleVoice={onToggleVoice}
            volume={voiceVolume}
            onVolume={onVoiceVolume}
            micAvailable={session.micAvailable}
            micDevice={micDevice}
            onMicDevice={onMicDevice}
            speakerDevice={speakerDevice}
            onSpeakerDevice={onSpeakerDevice}
            canInterrupt={canInterrupt}
            onCanInterrupt={onCanInterrupt}
          />
        )}
        {sceneEffects !== undefined && (
          <button
            type="button"
            className={`initiative-toggle ${sceneEffects ? 'initiative-toggle--on' : ''}`}
            aria-pressed={sceneEffects}
            title={
              sceneEffects
                ? 'Partículas y movimiento del fondo. Pulsa para apagarlos (máximo rendimiento).'
                : 'Fondo fijo, sin efectos. Pulsa para activar partículas y movimiento.'
            }
            onClick={() => onSceneEffects(!sceneEffects)}
          >
            ✨ Efectos {sceneEffects ? 'ON' : 'OFF'}
          </button>
        )}
        <Indicator
          label="Mic"
          active={state.handsFree || state.mic === 'recording'}
          title={
            state.handsFree
              ? 'Micrófono abierto (manos libres): pulsa 👂 para cerrarlo'
              : state.mic === 'recording'
              ? 'Grabando: suelta el botón para enviar'
              : 'El micrófono solo se abre mientras mantienes pulsado 🎤 o con 👂 activado'
          }
        />
        {session && (
          <span
            className={`indicator ${state.searching ? 'indicator--on' : 'indicator--off'}`}
            title={
              session.privacy.web_search_enabled
                ? 'Puede buscar en internet (SearXNG local). Se enciende mientras busca.'
                : 'Búsqueda en internet desactivada (PRIVACY_WEB_SEARCH_ENABLED en .env)'
            }
          >
            Web {state.searching ? 'ON' : session.privacy.web_search_enabled ? 'lista' : 'OFF'}
          </span>
        )}
        <Indicator label="Camera" active={false} title="Camera capture (not available yet)" />
      </div>
    </header>
  )
}
