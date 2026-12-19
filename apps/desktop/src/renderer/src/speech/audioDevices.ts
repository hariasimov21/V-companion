/**
 * Microphone and speaker selection. The choice is per device (like any media app), so it
 * lives in localStorage. Storage can be unavailable: every access is guarded.
 */

export interface AudioDevice {
  id: string
  label: string
}

export interface AudioDevices {
  inputs: AudioDevice[]
  outputs: AudioDevice[]
  /** Browsers hide device names until the microphone has been allowed once. */
  labelsHidden: boolean
}

const MIC_KEY = 'malfoid.micDeviceId'
const INTERRUPT_KEY = 'malfoid.canInterrupt'
const SPEAKER_KEY = 'malfoid.speakerDeviceId'
/** '' means "whatever Windows / the browser uses by default". */
export const DEFAULT_DEVICE = ''

function toDevices(all: MediaDeviceInfo[], kind: MediaDeviceKind): AudioDevice[] {
  return all
    .filter((device) => device.kind === kind && device.deviceId && device.deviceId !== 'default')
    .map((device, index) => ({
      id: device.deviceId,
      label: device.label || `${kind === 'audioinput' ? 'Micrófono' : 'Salida'} ${index + 1}`,
    }))
}

export async function listAudioDevices(): Promise<AudioDevices> {
  const all = await navigator.mediaDevices.enumerateDevices()
  const audio = all.filter((device) => device.kind === 'audioinput' || device.kind === 'audiooutput')
  return {
    inputs: toDevices(all, 'audioinput'),
    outputs: toDevices(all, 'audiooutput'),
    labelsHidden: audio.length > 0 && audio.every((device) => !device.label),
  }
}

/** Asks for the microphone once (browser prompt) so device names become visible. */
export async function revealDeviceLabels(): Promise<void> {
  const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
  stream.getTracks().forEach((track) => track.stop())
}

/** Choosing where the voice plays needs AudioContext.setSinkId (Chromium 110+). */
export function canChooseOutput(): boolean {
  return typeof AudioContext !== 'undefined' && 'setSinkId' in AudioContext.prototype
}

function load(key: string): string {
  try {
    return localStorage.getItem(key) ?? DEFAULT_DEVICE
  } catch {
    return DEFAULT_DEVICE
  }
}

function save(key: string, value: string): void {
  try {
    if (value) localStorage.setItem(key, value)
    else localStorage.removeItem(key)
  } catch {
    // Not remembered this time; the choice still applies until the app closes.
  }
}

export const loadMicDevice = () => load(MIC_KEY)
export const saveMicDevice = (id: string) => save(MIC_KEY, id)
export const loadSpeakerDevice = () => load(SPEAKER_KEY)
export const saveSpeakerDevice = (id: string) => save(SPEAKER_KEY, id)

/** Hands-free: talking cuts the character off (off by default, it needs headphones). */
export const loadCanInterrupt = () => load(INTERRUPT_KEY) === '1'
export const saveCanInterrupt = (on: boolean) => save(INTERRUPT_KEY, on ? '1' : '')

/** Audio constraints for getUserMedia, for the chosen microphone (or the default). */
export function micConstraints(deviceId: string): MediaTrackConstraints {
  return {
    ...(deviceId ? { deviceId: { exact: deviceId } } : {}),
    channelCount: 1,
    // Keeps the character's own voice (from the speakers) out of the recording.
    echoCancellation: true,
    noiseSuppression: true,
    autoGainControl: true,
  }
}

/** Opens the chosen microphone; if it was unplugged, falls back to the default one. */
export async function openMicrophone(deviceId: string): Promise<MediaStream> {
  try {
    return await navigator.mediaDevices.getUserMedia({ audio: micConstraints(deviceId) })
  } catch (error) {
    if (deviceId && error instanceof DOMException && error.name === 'OverconstrainedError') {
      return navigator.mediaDevices.getUserMedia({ audio: micConstraints(DEFAULT_DEVICE) })
    }
    throw error
  }
}
