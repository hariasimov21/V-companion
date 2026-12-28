/**
 * WebSocket protocol. Mirrors apps/backend/app/models/protocol.py.
 * Both sides are tested against shared/protocol-fixtures/ to catch drift.
 */

export const PROTOCOL_VERSION = 12

export const EMOTIONS = [
  'neutral',
  'happy',
  'excited',
  'sad',
  'annoyed',
  'embarrassed',
  'curious',
  'thinking',
  'sleepy',
  'surprised',
] as const
export type Emotion = (typeof EMOTIONS)[number]

export const GESTURES = [
  'none',
  'nod',
  'shake_head',
  'wave',
  'laugh',
  'sigh',
  'look_left',
  'look_right',
  'stretch',
] as const
export type Gesture = (typeof GESTURES)[number]

export const ASSISTANT_PHASES = ['idle', 'listening', 'thinking', 'speaking', 'error'] as const
export type AssistantPhase = (typeof ASSISTANT_PHASES)[number]

export const ERROR_CODES = [
  'ai_provider_error',
  'ai_timeout',
  'invalid_message',
  'busy',
  'unknown_character',
  'unknown_model',
  'microphone_disabled',
  'transcription_failed',
  'internal_error',
] as const
export type ErrorCode = (typeof ERROR_CODES)[number]

export interface PrivacySettings {
  microphone_enabled: boolean
  camera_enabled: boolean
  remote_vision_enabled: boolean
  /** The character may search the internet (local SearXNG). */
  web_search_enabled: boolean
  /** Cloud models (Claude) can be picked; older backends do not send it. */
  cloud_ai_enabled?: boolean
}

/** A web page a reply was based on. */
export interface WebSource {
  title: string
  url: string
}

// --- Server -> Client ---------------------------------------------------------

export interface CharacterSummary {
  id: string
  name: string
}

/** Rectangle in fractions (0..1) of the avatar image. */
export interface TouchArea {
  x: number
  y: number
  width: number
  height: number
}

/** A part of the avatar that reacts to touch; the first matching zone wins. */
export interface TouchZone {
  id: string
  areas: TouchArea[]
}

/** `stroke`: press and hold, or caress. */
export type TouchKind = 'tap' | 'stroke'

/** A past chat message, so a resumed conversation can be shown. */
export interface HistoryEntry {
  role: 'user' | 'assistant'
  text: string
  emotion?: Emotion | null
  gesture?: Gesture | null
  /** Detailed help (Markdown) attached to an assistant message. */
  content?: string
  /** Web pages the reply was based on. */
  sources?: WebSource[]
}

export interface SessionReadyEvent {
  type: 'session_ready'
  protocol_version: number
  character_id: string
  character_name: string
  characters: CharacterSummary[]
  history: HistoryEntry[]
  /** Empty or absent: this character does not react to touch. */
  touch_zones?: TouchZone[]
  ai_provider: string
  ai_is_remote: boolean
  /** Model in use and the installed ones the user can switch to (empty = not switchable). */
  ai_model: string | null
  ai_models: string[]
  ai_model_loading: boolean
  /** Voice: available = TTS service ready and the active character has a voice. */
  voice_available: boolean
  voice_enabled: boolean
  /** Push-to-talk: microphone allowed in privacy settings and speech-to-text loaded. */
  mic_available: boolean
  /** The character may speak first. */
  initiative_enabled: boolean
  privacy: PrivacySettings
  state: AssistantPhase
}

/** Broadcast after a switch: show that character's own conversation and swap the avatar. */
export interface CharacterChangedEvent {
  type: 'character_changed'
  character_id: string
  character_name: string
  history: HistoryEntry[]
  touch_zones?: TouchZone[]
}

/** Broadcast after a character's conversation was forgotten: empty the chat. */
export interface ConversationClearedEvent {
  type: 'conversation_cleared'
  character_id: string
}

/** Sent while a newly selected model loads (loading: true) and once it is ready. */
export interface ModelChangedEvent {
  type: 'model_changed'
  model: string
  loading: boolean
  /** Who reads the messages now, e.g. "ollama" or "anthropic" (cloud). */
  provider?: string
  remote?: boolean
}

export interface StateChangedEvent {
  type: 'state_changed'
  state: AssistantPhase
}

export interface AssistantMessageEvent {
  type: 'assistant_message'
  text: string
  /** Detailed help in Markdown (steps, commands, code): shown in the chat, never spoken. */
  content?: string
  /** Web pages the reply was based on, when the character searched the internet. */
  sources?: WebSource[]
  emotion: Emotion
  emotion_intensity: number
  gesture: Gesture
  look_at_user: boolean
  /** When `voice` is true, speech_audio chunks for this utterance follow, then speech_end. */
  utterance_id: number
  voice: boolean
}

/** What the character says when touched: a bubble over the avatar, not a chat message. */
export interface TouchReactionEvent {
  type: 'touch_reaction'
  text: string
  emotion: Emotion
  emotion_intensity: number
  gesture: Gesture
  utterance_id: number
  voice: boolean
}

/** A piece of a spoken reply: base64 PCM, 16-bit little-endian, mono. */
export interface SpeechAudioEvent {
  type: 'speech_audio'
  utterance_id: number
  seq: number
  sample_rate: number
  pcm: string
}

/** No more audio for this utterance (`ok` false: it failed or was cut short). */
export interface SpeechEndEvent {
  type: 'speech_end'
  utterance_id: number
  ok: boolean
}

export interface VoiceChangedEvent {
  type: 'voice_changed'
  available: boolean
  enabled: boolean
  mic_available: boolean
}

export interface InitiativeChangedEvent {
  type: 'initiative_changed'
  enabled: boolean
}

/** What the user said in a recording (empty: nothing intelligible). */
export interface UserTranscriptEvent {
  type: 'user_transcript'
  text: string
}

/** The character is looking something up on the internet; the answer follows. */
export interface WebSearchEvent {
  type: 'web_search'
  query: string
}

/** What a character remembers about the user (after a request, an edit or an update). */
export interface MemoryEvent {
  type: 'memory'
  character_id: string
  facts: string[]
  summary: string
  /** Long-term memory is on in .env; off means nothing new is learned. */
  enabled: boolean
}

export interface ErrorEvent {
  type: 'error'
  code: ErrorCode
  message: string
}

export type ServerEvent =
  | SessionReadyEvent
  | CharacterChangedEvent
  | ConversationClearedEvent
  | ModelChangedEvent
  | SpeechAudioEvent
  | SpeechEndEvent
  | VoiceChangedEvent
  | InitiativeChangedEvent
  | UserTranscriptEvent
  | WebSearchEvent
  | StateChangedEvent
  | AssistantMessageEvent
  | TouchReactionEvent
  | MemoryEvent
  | ErrorEvent

// --- Client -> Server ---------------------------------------------------------

export interface UserMessageEvent {
  type: 'user_message'
  text: string
}

export interface SpeechFinishedEvent {
  type: 'speech_finished'
}

export interface SelectCharacterEvent {
  type: 'select_character'
  character_id: string
}

/** Forgets the active character's whole conversation. */
export interface ClearConversationEvent {
  type: 'clear_conversation'
}

/** Switches the AI model for every character (installed local models only). */
export interface SelectModelEvent {
  type: 'select_model'
  model: string
}

/** Turns the character's spoken voice on or off (remembered by the backend). */
export interface SetVoiceEvent {
  type: 'set_voice'
  enabled: boolean
}

/** Lets the character speak first, or not (remembered by the backend). */
export interface SetInitiativeEvent {
  type: 'set_initiative'
  enabled: boolean
}

/** The user is typing or recording: the character must not speak first meanwhile. */
export interface UserActivityEvent {
  type: 'user_activity'
  active: boolean
}

/** The user touched the avatar; ignored by the backend while the character is busy. */
export interface TouchEvent {
  type: 'touch'
  zone: string
  kind: TouchKind
}

/** A push-to-talk recording: base64 of the MediaRecorder output (e.g. webm/opus). */
export interface UserAudioEvent {
  type: 'user_audio'
  mime: string
  audio: string
}

/** Asks what the active character remembers (answered with a `memory` event). */
export interface GetMemoryEvent {
  type: 'get_memory'
}

/** Replaces what the active character remembers; the conversation is untouched. */
export interface EditMemoryEvent {
  type: 'edit_memory'
  facts: string[]
  summary: string
}

/** Limits the backend enforces on an edit. */
export const MEMORY_LIMITS = { facts: 40, factChars: 240, summaryChars: 2400 } as const

export type ClientEvent =
  | UserMessageEvent
  | SpeechFinishedEvent
  | SelectCharacterEvent
  | ClearConversationEvent
  | SelectModelEvent
  | SetVoiceEvent
  | SetInitiativeEvent
  | UserActivityEvent
  | TouchEvent
  | UserAudioEvent
  | GetMemoryEvent
  | EditMemoryEvent
