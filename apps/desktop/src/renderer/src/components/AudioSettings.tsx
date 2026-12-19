import { useCallback, useEffect, useRef, useState } from 'react'

import {
  type AudioDevices,
  canChooseOutput,
  DEFAULT_DEVICE,
  listAudioDevices,
  openMicrophone,
  revealDeviceLabels,
} from '../speech/audioDevices'
import { rmsLevel } from '../speech/MicRecorder'
import { MAX_VOICE_VOLUME } from '../speech/voiceVolume'

export interface AudioSettingsProps {
  voiceAvailable: boolean
  voiceEnabled: boolean
  onToggleVoice: (enabled: boolean) => void
  volume: number
  onVolume: (volume: number) => void
  micAvailable: boolean
  micDevice: string
  onMicDevice: (deviceId: string) => void
  speakerDevice: string
  onSpeakerDevice: (deviceId: string) => void
  canInterrupt: boolean
  onCanInterrupt: (on: boolean) => void
}

const EMPTY: AudioDevices = { inputs: [], outputs: [], labelsHidden: false }

/** 🎧 button in the status bar that opens every audio setting in one panel. */
export function AudioSettings(props: AudioSettingsProps) {
  const [open, setOpen] = useState(false)
  const root = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const outside = (event: MouseEvent) => {
      if (root.current && !root.current.contains(event.target as Node)) setOpen(false)
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', outside)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('mousedown', outside)
      document.removeEventListener('keydown', escape)
    }
  }, [open])

  const on = props.voiceAvailable && props.voiceEnabled
  return (
    <div className="audio-settings" ref={root}>
      <button
        type="button"
        className={`audio-settings__button ${on ? 'audio-settings__button--on' : ''}`}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen((value) => !value)}
      >
        🎧 Audio
      </button>
      {open && <AudioPanel {...props} />}
    </div>
  )
}

function AudioPanel(props: AudioSettingsProps) {
  const [devices, setDevices] = useState<AudioDevices>(EMPTY)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(() => {
    if (!navigator.mediaDevices?.enumerateDevices) return
    listAudioDevices()
      .then(setDevices)
      .catch(() => setError('No se pudieron listar los dispositivos de audio.'))
  }, [])

  useEffect(() => {
    refresh()
    navigator.mediaDevices?.addEventListener?.('devicechange', refresh)
    return () => navigator.mediaDevices?.removeEventListener?.('devicechange', refresh)
  }, [refresh])

  const reveal = () => {
    revealDeviceLabels()
      .then(refresh)
      .catch(() =>
        setError('Permiso denegado: actívalo en el candado de la barra de direcciones.'),
      )
  }

  const percent = Math.round(props.volume * 100)
  return (
    <div className="audio-settings__panel" role="dialog" aria-label="Ajustes de audio">
      <section>
        <h3>Voz del personaje</h3>
        {props.voiceAvailable ? (
          <>
            <label className="audio-settings__row">
              <input
                type="checkbox"
                checked={props.voiceEnabled}
                onChange={(event) => props.onToggleVoice(event.target.checked)}
              />
              Hablar en voz alta
            </label>
            <label className="audio-settings__row">
              Volumen
              <input
                type="range"
                min={0}
                max={MAX_VOICE_VOLUME}
                step={0.05}
                value={props.volume}
                disabled={!props.voiceEnabled}
                aria-label="Volumen de la voz"
                aria-valuetext={`${percent} %`}
                onChange={(event) => props.onVolume(Number(event.target.value))}
              />
              <span className="audio-settings__value">{percent}%</span>
            </label>
          </>
        ) : (
          <p className="audio-settings__hint">
            No disponible: inicia el servicio de voz (make dev) o crea la voz del personaje
            (make voice).
          </p>
        )}
        {canChooseOutput() && devices.outputs.length > 0 && (
          <label className="audio-settings__row">
            Salida
            <select
              value={props.speakerDevice}
              aria-label="Salida de audio"
              onChange={(event) => props.onSpeakerDevice(event.target.value)}
            >
              <option value={DEFAULT_DEVICE}>Predeterminada del sistema</option>
              {devices.outputs.map((device) => (
                <option key={device.id} value={device.id}>
                  {device.label}
                </option>
              ))}
            </select>
          </label>
        )}
      </section>

      <section>
        <h3>Micrófono</h3>
        {props.micAvailable ? (
          <>
            {devices.labelsHidden && (
              <button type="button" className="audio-settings__link" onClick={reveal}>
                Permitir el micrófono para ver sus nombres
              </button>
            )}
            <label className="audio-settings__row">
              Entrada
              <select
                value={props.micDevice}
                aria-label="Micrófono"
                onChange={(event) => props.onMicDevice(event.target.value)}
              >
                <option value={DEFAULT_DEVICE}>Predeterminado del sistema</option>
                {devices.inputs.map((device) => (
                  <option key={device.id} value={device.id}>
                    {device.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="audio-settings__row">
              <input
                type="checkbox"
                checked={props.canInterrupt}
                onChange={(event) => props.onCanInterrupt(event.target.checked)}
              />
              Interrumpirle hablando en manos libres
            </label>
            <p className="audio-settings__hint">
              Úsalo con auriculares: con altavoces podría oírse a sí mismo e interrumpirse.
            </p>
            <MicLevelTest deviceId={props.micDevice} />
          </>
        ) : (
          <p className="audio-settings__hint">
            Desactivado. Pon PRIVACY_MICROPHONE_ENABLED=true en .env y reinicia (make dev).
          </p>
        )}
      </section>
      {error && <p className="audio-settings__error">{error}</p>}
    </div>
  )
}

/** Opens the chosen microphone only while testing and shows its live level. */
function MicLevelTest({ deviceId }: { deviceId: string }) {
  const [testing, setTesting] = useState(false)
  const [level, setLevel] = useState(0)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    if (!testing) return
    let stream: MediaStream | null = null
    let context: AudioContext | null = null
    let frame = 0
    let cancelled = false
    openMicrophone(deviceId)
      .then((opened) => {
        if (cancelled) {
          opened.getTracks().forEach((track) => track.stop())
          return
        }
        stream = opened
        context = new AudioContext()
        const analyser = context.createAnalyser()
        analyser.fftSize = 2048
        context.createMediaStreamSource(opened).connect(analyser)
        const block = new Float32Array(analyser.fftSize)
        const tick = () => {
          analyser.getFloatTimeDomainData(block)
          setLevel(rmsLevel(block))
          frame = requestAnimationFrame(tick)
        }
        tick()
      })
      .catch(() => {
        setFailed(true)
        setTesting(false)
      })
    return () => {
      cancelled = true
      cancelAnimationFrame(frame)
      stream?.getTracks().forEach((track) => track.stop())
      void context?.close()
      setLevel(0)
    }
  }, [testing, deviceId])

  // Speech RMS is ~0.02-0.2: scale so normal speech fills most of the bar.
  const width = Math.min(100, Math.round(level * 500))
  return (
    <div className="audio-settings__test">
      <button
        type="button"
        onClick={() => {
          setFailed(false)
          setTesting((value) => !value)
        }}
      >
        {testing ? 'Detener prueba' : 'Probar micrófono'}
      </button>
      {testing && (
        <div
          className="audio-settings__meter"
          role="meter"
          aria-label="Nivel del micrófono"
          aria-valuemin={0}
          aria-valuemax={100}
          aria-valuenow={width}
        >
          <div className="audio-settings__meter-fill" style={{ width: `${width}%` }} />
        </div>
      )}
      <p className="audio-settings__hint">
        {failed
          ? 'No se pudo abrir ese micrófono.'
          : testing
            ? 'Habla: la barra debe moverse. Si no se mueve, elige otro micrófono.'
            : 'El micrófono solo se abre durante la prueba, mientras mantienes 🎤 o con 👂 activado.'}
      </p>
    </div>
  )
}
