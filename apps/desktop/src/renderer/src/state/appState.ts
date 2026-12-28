import type {
  AssistantPhase,
  CharacterSummary,
  Emotion,
  Gesture,
  HistoryEntry,
  PrivacySettings,
  ServerEvent,
  TouchZone,
  WebSource,
} from '../protocol/types'
import type { ListenMode } from '../speech/HandsFreeListener'
import type { ConnectionStatus } from '../websocket/BackendClient'

export interface SessionInfo {
  characterId: string
  characterName: string
  characters: CharacterSummary[]
  aiProvider: string
  aiIsRemote: boolean
  aiModel: string | null
  aiModels: string[]
  /** A newly selected model is loading into memory: nothing can be sent meanwhile. */
  modelLoading: boolean
  /** TTS ready and the active character has a voice. */
  voiceAvailable: boolean
  voiceEnabled: boolean
  /** Microphone allowed (privacy setting) and speech-to-text loaded. */
  micAvailable: boolean
  /** The character may speak first. */
  initiativeEnabled: boolean
  privacy: PrivacySettings
}

/** Microphone progress, local to this window (`opening` only happens in hands-free). */
export type MicState = 'idle' | 'opening' | 'recording' | 'transcribing'

export type ChatEntry =
  | { id: number; role: 'user'; text: string }
  | {
      id: number
      role: 'assistant'
      text: string
      emotion: Emotion
      gesture: Gesture
      /** Detailed help in Markdown, shown below the spoken text. */
      content: string
      /** Web pages the reply was based on. */
      sources: WebSource[]
    }

/** What the character is saying because it was touched. */
export interface TouchBubble {
  id: number
  text: string
  emotion: Emotion
}

type Role = ChatEntry['role']
type NewChatEntry = { [R in Role]: Omit<Extract<ChatEntry, { role: R }>, 'id'> }[Role]

export interface AppState {
  connection: ConnectionStatus
  /** Mirrors the backend's phase; the backend is the source of truth. */
  phase: AssistantPhase
  session: SessionInfo | null
  emotion: Emotion
  messages: ChatEntry[]
  lastError: string | null
  /** A gentle, non-error message (e.g. "I didn't catch that"). */
  notice: string | null
  mic: MicState
  /** The microphone stays open and sentences are sent without pressing anything. */
  handsFree: boolean
  /** Query the character is looking up on the internet right now. */
  searching: string | null
  touchZones: TouchZone[]
  touchBubble: TouchBubble | null
  /** What the active character remembers; null until the panel asks for it. */
  memory: MemoryView | null
  nextId: number
}

export interface MemoryView {
  facts: string[]
  summary: string
  enabled: boolean
}

export type AppAction =
  | { type: 'connection_changed'; status: ConnectionStatus }
  | { type: 'server_event'; event: ServerEvent }
  | { type: 'user_message_sent'; text: string }
  | { type: 'mic_changed'; mic: MicState }
  | { type: 'hands_free_changed'; on: boolean }
  | { type: 'notice_shown'; text: string }

export const initialAppState: AppState = {
  connection: 'disconnected',
  phase: 'idle',
  session: null,
  emotion: 'neutral',
  messages: [],
  lastError: null,
  notice: null,
  mic: 'idle',
  handsFree: false,
  searching: null,
  touchZones: [],
  touchBubble: null,
  memory: null,
  nextId: 1,
}

const MAX_MESSAGES = 200

function appendMessage(state: AppState, entry: NewChatEntry): AppState {
  const message: ChatEntry = { ...entry, id: state.nextId }
  return {
    ...state,
    messages: [...state.messages, message].slice(-MAX_MESSAGES),
    nextId: state.nextId + 1,
  }
}

/** Replaces the chat with a conversation restored by the backend (its source of truth). */
function withHistory(state: AppState, history: HistoryEntry[]): AppState {
  const messages = history.slice(-MAX_MESSAGES).map(
    (entry, index): ChatEntry =>
      entry.role === 'user'
        ? { id: state.nextId + index, role: 'user', text: entry.text }
        : {
            id: state.nextId + index,
            role: 'assistant',
            text: entry.text,
            emotion: entry.emotion ?? 'neutral',
            gesture: entry.gesture ?? 'none',
            content: entry.content ?? '',
            sources: entry.sources ?? [],
          },
  )
  return { ...state, messages, searching: null, nextId: state.nextId + messages.length }
}

function reduceServerEvent(state: AppState, event: ServerEvent): AppState {
  switch (event.type) {
    case 'session_ready':
      return withHistory(
        {
          ...state,
          phase: event.state,
          touchZones: event.touch_zones ?? [],
          touchBubble: null,
          memory: null,
          session: {
            characterId: event.character_id,
            characterName: event.character_name,
            characters: event.characters,
            aiProvider: event.ai_provider,
            aiIsRemote: event.ai_is_remote,
            aiModel: event.ai_model,
            aiModels: event.ai_models,
            modelLoading: event.ai_model_loading,
            voiceAvailable: event.voice_available,
            voiceEnabled: event.voice_enabled,
            micAvailable: event.mic_available,
            initiativeEnabled: event.initiative_enabled,
            privacy: event.privacy,
          },
        },
        event.history,
      )
    case 'character_changed':
      // Each character has its own conversation: show the one the backend restored.
      return withHistory(
        {
          ...state,
          session: state.session && {
            ...state.session,
            characterId: event.character_id,
            characterName: event.character_name,
          },
          emotion: 'neutral',
          lastError: null,
          touchZones: event.touch_zones ?? [],
          touchBubble: null,
          memory: null,
        },
        event.history,
      )
    case 'conversation_cleared':
      if (state.session?.characterId !== event.character_id) return state
      return {
        ...state,
        messages: [],
        emotion: 'neutral',
        lastError: null,
        searching: null,
        // Forgetting the conversation also forgets what it remembered.
        memory: state.memory && { ...state.memory, facts: [], summary: '' },
      }
    case 'memory':
      if (state.session?.characterId !== event.character_id) return state
      return {
        ...state,
        memory: { facts: event.facts, summary: event.summary, enabled: event.enabled },
      }
    case 'model_changed':
      return {
        ...state,
        session: state.session && {
          ...state.session,
          aiModel: event.model,
          modelLoading: event.loading,
          aiProvider: event.provider || state.session.aiProvider,
          aiIsRemote: event.remote ?? state.session.aiIsRemote,
        },
        lastError: null,
      }
    case 'voice_changed':
      return {
        ...state,
        session: state.session && {
          ...state.session,
          voiceAvailable: event.available,
          voiceEnabled: event.enabled,
          micAvailable: event.mic_available,
        },
      }
    case 'initiative_changed':
      return {
        ...state,
        session: state.session && { ...state.session, initiativeEnabled: event.enabled },
      }
    case 'user_transcript':
      // Broadcast to every window; only the one that recorded was waiting for it.
      if (!event.text) {
        // Hands-free hears coughs and doors too: not understanding them is not news.
        if (state.handsFree) return { ...state, mic: 'idle' }
        return { ...state, mic: 'idle', notice: 'No te entendí. Mantén pulsado y vuelve a hablar.' }
      }
      return appendMessage(
        { ...state, mic: 'idle', notice: null, lastError: null },
        { role: 'user', text: event.text },
      )
    case 'web_search':
      return { ...state, searching: event.query }
    case 'speech_audio':
    case 'speech_end':
      return state // audio goes straight to the player, not through UI state
    case 'state_changed':
      return {
        ...state,
        phase: event.state,
        touchBubble: event.state === 'speaking' ? state.touchBubble : null,
      }
    case 'touch_reaction':
      return {
        ...state,
        touchBubble: { id: event.utterance_id, text: event.text, emotion: event.emotion },
      }
    case 'assistant_message':
      return appendMessage(
        { ...state, emotion: event.emotion, searching: null },
        {
          role: 'assistant',
          text: event.text,
          emotion: event.emotion,
          gesture: event.gesture,
          content: event.content ?? '',
          sources: event.sources ?? [],
        },
      )
    case 'error':
      return {
        ...state,
        lastError: event.message,
        searching: null,
        mic: state.mic === 'transcribing' ? 'idle' : state.mic,
      }
  }
}

export function appReducer(state: AppState, action: AppAction): AppState {
  switch (action.type) {
    case 'connection_changed':
      return {
        ...state,
        connection: action.status,
        // The transcript of a lost connection will never arrive.
        mic: action.status !== 'connected' && state.mic === 'transcribing' ? 'idle' : state.mic,
      }
    case 'server_event':
      return reduceServerEvent(state, action.event)
    case 'user_message_sent':
      return appendMessage(
        { ...state, lastError: null, notice: null },
        { role: 'user', text: action.text },
      )
    case 'notice_shown':
      return { ...state, notice: action.text }
    case 'hands_free_changed':
      return { ...state, handsFree: action.on, mic: 'idle', notice: null }
    case 'mic_changed':
      return { ...state, mic: action.mic, ...(action.mic === 'recording' ? { notice: null } : {}) }
  }
}

export type DisplayStatus = AssistantPhase | 'offline' | 'loading'

/** What the UI should show: connection problems first, then a model load, then the phase. */
export function selectDisplayStatus(state: AppState): DisplayStatus {
  if (state.connection !== 'connected') return 'offline'
  return state.session?.modelLoading ? 'loading' : state.phase
}

/** Connected, not thinking and no model loading: the backend would answer "busy" otherwise. */
function isReady(state: AppState): boolean {
  return state.connection === 'connected' && state.phase !== 'thinking' && !state.session?.modelLoading
}

export function selectCanSend(state: AppState): boolean {
  return isReady(state)
}

/** The character only reacts to touch while it is not doing anything else. */
export function selectCanTouch(state: AppState): boolean {
  return isReady(state) && state.phase !== 'speaking' && (state.mic === 'idle' || state.mic === 'opening')
}

/** Push-to-talk can start: same rules as typing, plus the microphone being available. */
export function selectCanTalk(state: AppState): boolean {
  return (
    isReady(state) &&
    state.mic === 'idle' &&
    !state.handsFree &&
    Boolean(state.session?.micAvailable)
  )
}

/** What an open hands-free microphone should do with what it hears right now. */
export function selectListenMode(state: AppState, canInterrupt: boolean): ListenMode {
  if (!isReady(state) || state.mic === 'transcribing') return 'paused'
  if (state.phase === 'speaking') return canInterrupt ? 'interrupt' : 'paused'
  return 'listen'
}

export function selectCanSwitchModel(state: AppState): boolean {
  return isReady(state) && (state.session?.aiModels.length ?? 0) > 0
}

/** Clearing mid-answer would be rejected as busy by the backend. */
export function selectCanClearConversation(state: AppState): boolean {
  return isReady(state) && state.messages.length > 0
}

/** Switching mid-answer would be rejected as busy by the backend. */
export function selectCanSwitchCharacter(state: AppState): boolean {
  return isReady(state)
}
