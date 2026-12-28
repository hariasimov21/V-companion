import { useCallback, useEffect, useReducer, useRef, useState } from 'react'

import { AvatarDirector } from '../avatar/AvatarDirector'
import { ObservableAvatarController } from '../avatar/ObservableAvatarController'
import { appConfig } from '../config/appConfig'
import type {
  AssistantMessageEvent,
  ErrorEvent,
  ServerEvent,
  TouchKind,
  TouchReactionEvent,
} from '../protocol/types'
import { AudioSpeechPlayer } from '../speech/AudioSpeechPlayer'
import {
  loadCanInterrupt,
  loadMicDevice,
  loadSpeakerDevice,
  saveCanInterrupt,
  saveMicDevice,
  saveSpeakerDevice,
} from '../speech/audioDevices'
import { type HandsFreeEvents, HandsFreeListener } from '../speech/HandsFreeListener'
import { MicRecorder, SILENT_LEVEL, toBase64 } from '../speech/MicRecorder'
import { clampVolume, loadVoiceVolume, saveVoiceVolume } from '../speech/voiceVolume'
import { TextOnlySpeechOutput } from '../speech/SpeechOutput'
import { type AppState, appReducer, initialAppState, selectListenMode } from '../state/appState'
import { BackendClient } from '../websocket/BackendClient'
import { UserActivitySignal } from './UserActivitySignal'

interface CompanionSession {
  state: AppState
  avatar: ObservableAvatarController
  sendUserMessage: (text: string) => boolean
  selectCharacter: (characterId: string) => boolean
  clearConversation: () => boolean
  /** Asks what the active character remembers (arrives in `state.memory`). */
  requestMemory: () => boolean
  /** Replaces what the active character remembers. */
  editMemory: (facts: string[], summary: string) => boolean
  selectModel: (model: string) => boolean
  setVoice: (enabled: boolean) => boolean
  /** Lets the character speak first (remembered by the backend). */
  setInitiative: (enabled: boolean) => boolean
  /** The draft changed: the character must not speak first while the user writes. */
  noteDraft: (empty: boolean) => void
  /** 0 .. 1.5, remembered on this device. */
  voiceVolume: number
  setVoiceVolume: (volume: number) => void
  /** Push-to-talk: start while the button is held, stop (and send) when released. */
  startTalking: () => void
  stopTalking: () => void
  /** Hands-free: opens the microphone until turned off. Never on by itself. */
  setHandsFree: (on: boolean) => void
  /** Talking in hands-free cuts the character off, remembered on this device. */
  canInterrupt: boolean
  setCanInterrupt: (on: boolean) => void
  /** The user touched a zone of the avatar. */
  touch: (zone: string, kind: TouchKind) => void
  /** Chosen microphone / output ('' = system default), remembered on this device. */
  micDevice: string
  setMicDevice: (deviceId: string) => void
  speakerDevice: string
  setSpeakerDevice: (deviceId: string) => void
}

/**
 * Wires the backend connection, UI state, avatar and speech output together.
 * React components only see state and a send function.
 */
export function useCompanionSession(): CompanionSession {
  const [state, dispatch] = useReducer(appReducer, initialAppState)
  const [avatar] = useState(() => new ObservableAvatarController())
  const [client] = useState(
    () => new BackendClient(appConfig.backendWsUrl, appConfig.reconnect),
  )
  const [activity] = useState(
    () => new UserActivitySignal((active) => client.send({ type: 'user_activity', active })),
  )
  const speechAbort = useRef<AbortController | null>(null)
  const [voiceVolume, setVolumeState] = useState(loadVoiceVolume)
  // Real lip sync: the mouth follows the loudness of the character's voice.
  const [voice] = useState(() => {
    const player = new AudioSpeechPlayer((level) => avatar.setMouthOpen(level))
    player.setVolume(loadVoiceVolume())
    player.setOutputDevice(loadSpeakerDevice())
    return player
  })
  const [micDevice, setMicDeviceState] = useState(loadMicDevice)
  const [speakerDevice, setSpeakerDeviceState] = useState(loadSpeakerDevice)

  useEffect(() => {
    const director = new AvatarDirector(avatar)
    const speech = new TextOnlySpeechOutput(appConfig.speech)

    const stopSpeech = () => {
      speechAbort.current?.abort()
      speechAbort.current = null
    }

    /** Voiced replies play their streamed audio; the rest wait a reading-time estimate. */
    const speak = (message: AssistantMessageEvent | TouchReactionEvent) => {
      stopSpeech()
      const abort = new AbortController()
      speechAbort.current = abort
      const done = message.voice
        ? voice.play(message.utterance_id, abort.signal)
        : speech.speak(message.text, abort.signal)
      done
        .then(() => {
          if (speechAbort.current === abort) speechAbort.current = null
          client.send({ type: 'speech_finished' })
        })
        .catch(() => undefined) // Aborted: a newer turn or a disconnect took over.
    }

    const handleEvent = (event: ServerEvent) => {
      dispatch({ type: 'server_event', event })
      if (event.type === 'state_changed' || event.type === 'session_ready') {
        director.onPhaseChanged(event.state)
      } else if (event.type === 'character_changed' || event.type === 'conversation_cleared') {
        stopSpeech() // A line from the previous conversation must not keep "playing".
        director.reset()
      } else if (event.type === 'assistant_message') {
        director.onAssistantMessage(event)
        speak(event)
      } else if (event.type === 'touch_reaction') {
        director.onTouchReaction(event)
        speak(event)
      } else if (event.type === 'speech_audio') {
        voice.push(event.utterance_id, event.sample_rate, event.pcm)
      } else if (event.type === 'speech_end') {
        voice.end(event.utterance_id)
      }
    }

    const offEvent = client.onEvent(handleEvent)
    const offStatus = client.onStatus((status) => {
      dispatch({ type: 'connection_changed', status })
      if (status === 'connected') activity.resend()
      if (status === 'disconnected') {
        stopSpeech()
        director.onPhaseChanged('idle')
      }
    })
    client.connect()

    return () => {
      offEvent()
      offStatus()
      stopSpeech()
      voice.dispose()
      activity.dispose()
      client.disconnect()
    }
  }, [activity, avatar, client, voice])

  useEffect(() => activity.setRecording(state.mic !== 'idle'), [activity, state.mic])

  /** The user starts talking: silence the character and tell the backend it is done, or it
   * would keep "speaking" if the recording turns out to be empty. */
  const interruptSpeech = useCallback(() => {
    if (!speechAbort.current) return
    speechAbort.current.abort()
    speechAbort.current = null
    client.send({ type: 'speech_finished' })
  }, [client])

  // Push-to-talk.
  const [recorder] = useState(() => new MicRecorder())

  const stopTalking = useCallback(() => {
    if (!recorder.recording) return
    recorder
      .stop()
      .then((recording) => {
        if (!recording) {
          dispatch({ type: 'mic_changed', mic: 'idle' }) // a tap, not speech
          return
        }
        if (recording.level < SILENT_LEVEL) {
          // Nothing reached the microphone: likely the wrong or a muted device.
          dispatch({ type: 'mic_changed', mic: 'idle' })
          dispatch({
            type: 'notice_shown',
            text: 'No se oyó nada. Revisa qué micrófono está elegido en 🎧 Audio (arriba) y prueba su nivel.',
          })
          return
        }
        const sent = client.send({
          type: 'user_audio',
          mime: recording.mime,
          audio: recording.base64,
        })
        dispatch({ type: 'mic_changed', mic: sent ? 'transcribing' : 'idle' })
      })
      .catch(() => dispatch({ type: 'mic_changed', mic: 'idle' }))
  }, [client, recorder])

  const startTalking = useCallback(() => {
    if (recorder.recording) return
    interruptSpeech() // talking over the character silences it right away
    dispatch({ type: 'mic_changed', mic: 'recording' })
    recorder.start(stopTalking, micDevice).catch((error: unknown) => {
      recorder.cancel()
      dispatch({ type: 'mic_changed', mic: 'idle' })
      dispatch({ type: 'server_event', event: microphoneError(error) })
    })
  }, [interruptSpeech, recorder, stopTalking, micDevice])

  // Hands-free.
  const [canInterrupt, setCanInterruptState] = useState(loadCanInterrupt)
  const [listener] = useState(() => new HandsFreeListener())
  const listenMode = selectListenMode(state, canInterrupt)
  const micAvailable = Boolean(state.session?.micAvailable)

  useEffect(() => listener.setMode(listenMode), [listener, listenMode])

  useEffect(() => {
    if (!state.handsFree) return
    if (!micAvailable) {
      dispatch({ type: 'hands_free_changed', on: false })
      return
    }
    const events: HandsFreeEvents = {
      onReady: () => dispatch({ type: 'mic_changed', mic: 'idle' }),
      onSpeechStart: () => {
        interruptSpeech()
        dispatch({ type: 'mic_changed', mic: 'recording' })
      },
      onSpeech: (wav) => {
        const sent = client.send({ type: 'user_audio', mime: 'audio/wav', audio: toBase64(wav) })
        dispatch({ type: 'mic_changed', mic: sent ? 'transcribing' : 'idle' })
      },
      onDiscard: () => dispatch({ type: 'mic_changed', mic: 'idle' }),
      onLost: () => {
        dispatch({ type: 'hands_free_changed', on: false })
        dispatch({ type: 'notice_shown', text: 'Se perdió el micrófono: manos libres apagado.' })
      },
    }
    dispatch({ type: 'mic_changed', mic: 'opening' })
    listener.start(micDevice, events).catch((error: unknown) => {
      dispatch({ type: 'hands_free_changed', on: false })
      dispatch({ type: 'server_event', event: microphoneError(error) })
    })
    return () => listener.stop()
  }, [client, interruptSpeech, listener, micAvailable, micDevice, state.handsFree])

  const setHandsFree = useCallback((on: boolean) => dispatch({ type: 'hands_free_changed', on }), [])

  const setCanInterrupt = useCallback((on: boolean) => {
    saveCanInterrupt(on)
    setCanInterruptState(on)
  }, [])

  const touch = useCallback(
    (zone: string, kind: TouchKind) => void client.send({ type: 'touch', zone, kind }),
    [client],
  )

  const setMicDevice = useCallback((deviceId: string) => {
    saveMicDevice(deviceId)
    setMicDeviceState(deviceId)
  }, [])

  const setSpeakerDevice = useCallback(
    (deviceId: string) => {
      saveSpeakerDevice(deviceId)
      voice.setOutputDevice(deviceId)
      setSpeakerDeviceState(deviceId)
    },
    [voice],
  )

  useEffect(() => () => recorder.cancel(), [recorder])

  const sendUserMessage = useCallback(
    (text: string) => {
      const trimmed = text.trim()
      if (!trimmed) return false
      speechAbort.current?.abort() // The user interrupting cancels the current speech.
      const sent = client.send({ type: 'user_message', text: trimmed })
      if (sent) {
        dispatch({ type: 'user_message_sent', text: trimmed })
        activity.stoppedTyping()
      }
      return sent
    },
    [activity, client],
  )

  const selectCharacter = useCallback(
    (characterId: string) => client.send({ type: 'select_character', character_id: characterId }),
    [client],
  )

  const clearConversation = useCallback(
    () => client.send({ type: 'clear_conversation' }),
    [client],
  )

  const requestMemory = useCallback(() => client.send({ type: 'get_memory' }), [client])

  const editMemory = useCallback(
    (facts: string[], summary: string) => client.send({ type: 'edit_memory', facts, summary }),
    [client],
  )

  const selectModel = useCallback(
    (model: string) => client.send({ type: 'select_model', model }),
    [client],
  )

  const setVoice = useCallback(
    (enabled: boolean) => client.send({ type: 'set_voice', enabled }),
    [client],
  )

  const setInitiative = useCallback(
    (enabled: boolean) => client.send({ type: 'set_initiative', enabled }),
    [client],
  )

  const noteDraft = useCallback(
    (empty: boolean) => (empty ? activity.stoppedTyping() : activity.typed()),
    [activity],
  )

  const setVoiceVolume = useCallback(
    (volume: number) => {
      const clamped = clampVolume(volume)
      voice.setVolume(clamped)
      saveVoiceVolume(clamped)
      setVolumeState(clamped)
    },
    [voice],
  )

  return {
    state,
    avatar,
    sendUserMessage,
    selectCharacter,
    clearConversation,
    requestMemory,
    editMemory,
    selectModel,
    setVoice,
    setInitiative,
    noteDraft,
    voiceVolume,
    setVoiceVolume,
    startTalking,
    stopTalking,
    micDevice,
    setMicDevice,
    speakerDevice,
    setSpeakerDevice,
    setHandsFree,
    canInterrupt,
    setCanInterrupt,
    touch,
  }
}

function microphoneError(error: unknown): ErrorEvent {
  const denied = error instanceof DOMException && error.name === 'NotAllowedError'
  return {
    type: 'error',
    code: 'microphone_disabled',
    message: denied
      ? 'Permiso de micrófono denegado: actívalo en el candado de la barra de direcciones.'
      : 'No se pudo abrir el micrófono.',
  }
}
