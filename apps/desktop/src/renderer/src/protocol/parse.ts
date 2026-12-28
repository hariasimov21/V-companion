import {
  ASSISTANT_PHASES,
  EMOTIONS,
  ERROR_CODES,
  GESTURES,
  type CharacterSummary,
  type HistoryEntry,
  type PrivacySettings,
  type ServerEvent,
  type TouchArea,
  type TouchZone,
  type WebSource,
} from './types'

type JsonObject = Record<string, unknown>

const isObject = (value: unknown): value is JsonObject =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

const isString = (value: unknown): value is string => typeof value === 'string'
const isBoolean = (value: unknown): value is boolean => typeof value === 'boolean'

const isOneOf =
  <T extends string>(options: readonly T[]) =>
  (value: unknown): value is T =>
    isString(value) && (options as readonly string[]).includes(value)

const isPhase = isOneOf(ASSISTANT_PHASES)
const isEmotion = isOneOf(EMOTIONS)
const isGesture = isOneOf(GESTURES)
const isErrorCode = isOneOf(ERROR_CODES)

const isInteger = (value: unknown): value is number => Number.isInteger(value)

const isUnitInterval = (value: unknown): value is number =>
  typeof value === 'number' && value >= 0 && value <= 1

const isPrivacy = (value: unknown): value is PrivacySettings =>
  isObject(value) &&
  isBoolean(value['microphone_enabled']) &&
  isBoolean(value['camera_enabled']) &&
  isBoolean(value['remote_vision_enabled']) &&
  isBoolean(value['web_search_enabled'])

const isCharacterSummary = (value: unknown): value is CharacterSummary =>
  isObject(value) && isString(value['id']) && isString(value['name'])

const isSource = (value: unknown): value is WebSource =>
  isObject(value) && isString(value['title']) && isString(value['url'])

const isSources = (value: unknown): value is WebSource[] =>
  Array.isArray(value) && value.every(isSource)

const isOptional =
  <T>(check: (value: unknown) => value is T) =>
  (value: unknown): value is T | null | undefined =>
    value === undefined || value === null || check(value)

const isHistoryEntry = (value: unknown): value is HistoryEntry =>
  isObject(value) &&
  (value['role'] === 'user' || value['role'] === 'assistant') &&
  isString(value['text']) &&
  isOptional(isEmotion)(value['emotion']) &&
  isOptional(isGesture)(value['gesture']) &&
  isOptional(isString)(value['content']) &&
  isOptional(isSources)(value['sources'])

const isStringList = (value: unknown): value is string[] =>
  Array.isArray(value) && value.every(isString)

const isHistory = (value: unknown): value is HistoryEntry[] =>
  Array.isArray(value) && value.every(isHistoryEntry)

const isTouchArea = (value: unknown): value is TouchArea =>
  isObject(value) && ['x', 'y', 'width', 'height'].every((key) => isUnitInterval(value[key]))

const isTouchZones = (value: unknown): value is TouchZone[] | undefined =>
  value === undefined ||
  (Array.isArray(value) &&
    value.every(
      (zone) =>
        isObject(zone) &&
        isString(zone['id']) &&
        Array.isArray(zone['areas']) &&
        zone['areas'].every(isTouchArea),
    ))

const validators: Record<ServerEvent['type'], (data: JsonObject) => boolean> = {
  session_ready: (d) =>
    typeof d['protocol_version'] === 'number' &&
    isString(d['character_id']) &&
    isString(d['character_name']) &&
    Array.isArray(d['characters']) &&
    d['characters'].every(isCharacterSummary) &&
    isHistory(d['history']) &&
    isTouchZones(d['touch_zones']) &&
    isString(d['ai_provider']) &&
    isBoolean(d['ai_is_remote']) &&
    (d['ai_model'] === null || isString(d['ai_model'])) &&
    Array.isArray(d['ai_models']) &&
    d['ai_models'].every(isString) &&
    isBoolean(d['ai_model_loading']) &&
    isBoolean(d['voice_available']) &&
    isBoolean(d['voice_enabled']) &&
    isBoolean(d['mic_available']) &&
    isBoolean(d['initiative_enabled']) &&
    isPrivacy(d['privacy']) &&
    isPhase(d['state']),
  character_changed: (d) =>
    isString(d['character_id']) &&
    isString(d['character_name']) &&
    isHistory(d['history']) &&
    isTouchZones(d['touch_zones']),
  conversation_cleared: (d) => isString(d['character_id']),
  memory: (d) =>
    isString(d['character_id']) &&
    isStringList(d['facts']) &&
    isString(d['summary']) &&
    isBoolean(d['enabled']),
  model_changed: (d) =>
    isString(d['model']) &&
    isBoolean(d['loading']) &&
    (d['provider'] === undefined || isString(d['provider'])) &&
    (d['remote'] === undefined || isBoolean(d['remote'])),
  state_changed: (d) => isPhase(d['state']),
  assistant_message: (d) =>
    isString(d['text']) &&
    (d['content'] === undefined || isString(d['content'])) &&
    (d['sources'] === undefined || isSources(d['sources'])) &&
    isEmotion(d['emotion']) &&
    isUnitInterval(d['emotion_intensity']) &&
    isGesture(d['gesture']) &&
    isBoolean(d['look_at_user']) &&
    isInteger(d['utterance_id']) &&
    isBoolean(d['voice']),
  touch_reaction: (d) =>
    isString(d['text']) &&
    isEmotion(d['emotion']) &&
    isUnitInterval(d['emotion_intensity']) &&
    isGesture(d['gesture']) &&
    isInteger(d['utterance_id']) &&
    isBoolean(d['voice']),
  speech_audio: (d) =>
    isInteger(d['utterance_id']) &&
    isInteger(d['seq']) &&
    (d['seq'] as number) >= 0 &&
    isInteger(d['sample_rate']) &&
    (d['sample_rate'] as number) > 0 &&
    isString(d['pcm']),
  speech_end: (d) => isInteger(d['utterance_id']) && isBoolean(d['ok']),
  voice_changed: (d) =>
    isBoolean(d['available']) && isBoolean(d['enabled']) && isBoolean(d['mic_available']),
  initiative_changed: (d) => isBoolean(d['enabled']),
  user_transcript: (d) => isString(d['text']),
  web_search: (d) => isString(d['query']),
  error: (d) => isErrorCode(d['code']) && isString(d['message']),
}

const hasValidator = (type: unknown): type is ServerEvent['type'] =>
  isString(type) && Object.hasOwn(validators, type)

/** Validates untrusted data from the socket. Returns null for anything off-protocol. */
export function parseServerEvent(data: unknown): ServerEvent | null {
  if (!isObject(data) || !hasValidator(data['type'])) return null
  return validators[data['type']](data) ? (data as unknown as ServerEvent) : null
}

export function parseServerMessage(raw: string): ServerEvent | null {
  try {
    return parseServerEvent(JSON.parse(raw))
  } catch {
    return null
  }
}
