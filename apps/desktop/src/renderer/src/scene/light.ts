/**
 * The scene follows the user's real clock: a tinted layer over the background, so the same
 * image feels like morning, evening or night. One CSS class, recomputed every few minutes.
 */

export type Light = 'dawn' | 'day' | 'dusk' | 'night'

export function lightAt(date: Date): Light {
  const hour = date.getHours()
  if (hour >= 6 && hour < 8) return 'dawn'
  if (hour >= 8 && hour < 18) return 'day'
  if (hour >= 18 && hour < 21) return 'dusk'
  return 'night'
}

/** Visual effects (particles, parallax) can be turned off; the image itself always shows. */
const STORAGE_KEY = 'malfoid.sceneEffects'

export function loadSceneEffects(): boolean {
  try {
    return localStorage.getItem(STORAGE_KEY) !== '0'
  } catch {
    return true
  }
}

export function saveSceneEffects(on: boolean): void {
  try {
    localStorage.setItem(STORAGE_KEY, on ? '1' : '0')
  } catch {
    // Not persisted this time.
  }
}
