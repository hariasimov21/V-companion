/**
 * Per-character backgrounds produced by tools/background/generate_backgrounds.py
 * (`make background`): one wide image plus a small scene.json with how to frame it and
 * which ambient effect to draw on top.
 */

export const AMBIENCES = ['none', 'motes', 'magic', 'rain', 'glow'] as const
export type Ambience = (typeof AMBIENCES)[number]

export interface SceneManifest {
  version: 1
  id: string
  background: string
  /** Point of the image (fractions 0..1) kept in view when the window crops it. */
  focus: { x: number; y: number }
  ambience: Ambience
}

export interface Scene {
  manifest: SceneManifest
  imageUrl: string
}

type JsonObject = Record<string, unknown>

const isObject = (value: unknown): value is JsonObject =>
  typeof value === 'object' && value !== null && !Array.isArray(value)

const isFraction = (value: unknown): value is number =>
  typeof value === 'number' && value >= 0 && value <= 1

export function parseSceneManifest(data: unknown): SceneManifest | null {
  if (!isObject(data) || data['version'] !== 1) return null
  const { id, background, focus, ambience } = data
  if (typeof id !== 'string' || !id || typeof background !== 'string' || !background) return null
  if (!isObject(focus) || !isFraction(focus['x']) || !isFraction(focus['y'])) return null
  const effect = AMBIENCES.find((name) => name === ambience) ?? 'none'
  return { version: 1, id, background, focus: { x: focus['x'], y: focus['y'] }, ambience: effect }
}

/** Module path (e.g. "./assets/akari/scene.json") -> parsed JSON / asset URL. */
export function buildScenes(
  manifests: Record<string, unknown>,
  images: Record<string, string>,
): Map<string, Scene> {
  const scenes = new Map<string, Scene>()
  for (const [path, data] of Object.entries(manifests)) {
    const manifest = parseSceneManifest(data)
    if (!manifest) continue
    const imageUrl = images[path.replace(/scene\.json$/, manifest.background)]
    if (imageUrl) scenes.set(manifest.id, { manifest, imageUrl })
  }
  return scenes
}

// Generated and gitignored (personal art): the folder may be empty, then the plain theme shows.
const bundledManifests = import.meta.glob<unknown>('./assets/*/scene.json', {
  eager: true,
  import: 'default',
})
const bundledImages = import.meta.glob<string>('./assets/*/*.webp', {
  eager: true,
  query: '?url',
  import: 'default',
})

export const bundledScenes: ReadonlyMap<string, Scene> = buildScenes(
  bundledManifests,
  bundledImages,
)
