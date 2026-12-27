import { type CSSProperties, useEffect, useRef, useState } from 'react'

import { lightAt } from './light'
import { type Ambience, bundledScenes, type Scene } from './sceneAssets'

/**
 * Full-window background behind the avatar and the chat. Cheap by design: one static image
 * drawn once, plus effects that only animate `transform`/`opacity` (composited by the GPU,
 * no repaints): a few dozen particles and a slight parallax.
 */

const LIGHT_REFRESH_MS = 5 * 60 * 1000

const PARTICLES: Record<Ambience, number> = { none: 0, motes: 26, magic: 30, rain: 70, glow: 18 }

/** Deterministic 0..1 values, so particles do not jump around on every render. */
function noise(i: number, salt: number): number {
  const x = Math.sin(i * 127.1 + salt * 311.7) * 43758.5453
  return x - Math.floor(x)
}

function particleStyle(i: number): CSSProperties {
  return {
    '--x': `${(noise(i, 1) * 100).toFixed(2)}%`,
    '--y': `${(noise(i, 2) * 100).toFixed(2)}%`,
    '--size': noise(i, 3).toFixed(3),
    '--delay': `${(-noise(i, 4) * 20).toFixed(2)}s`,
    '--speed': noise(i, 5).toFixed(3),
    '--drift': `${((noise(i, 6) - 0.5) * 80).toFixed(1)}px`,
  } as CSSProperties
}

function Particles({ ambience }: { ambience: Ambience }) {
  const count = PARTICLES[ambience]
  if (count === 0) return null
  return (
    <div className={`scene__ambience scene__ambience--${ambience}`} aria-hidden>
      {Array.from({ length: count }, (_, i) => (
        <span key={i} className="scene__particle" style={particleStyle(i)} />
      ))}
    </div>
  )
}

function useLight() {
  const [light, setLight] = useState(() => lightAt(new Date()))
  useEffect(() => {
    const timer = setInterval(() => setLight(lightAt(new Date())), LIGHT_REFRESH_MS)
    return () => clearInterval(timer)
  }, [])
  return light
}

/** Writes the pointer position (-1..1) into CSS variables, at most once per frame. */
function useParallax(enabled: boolean) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const element = ref.current
    if (!enabled || !element) return
    let frame = 0
    const onMove = (event: PointerEvent) => {
      if (frame) return
      frame = requestAnimationFrame(() => {
        frame = 0
        element.style.setProperty('--px', ((event.clientX / innerWidth) * 2 - 1).toFixed(3))
        element.style.setProperty('--py', ((event.clientY / innerHeight) * 2 - 1).toFixed(3))
      })
    }
    window.addEventListener('pointermove', onMove, { passive: true })
    return () => {
      window.removeEventListener('pointermove', onMove)
      cancelAnimationFrame(frame)
      element.style.removeProperty('--px')
      element.style.removeProperty('--py')
    }
  }, [enabled])
  return ref
}

interface SceneBackgroundProps {
  characterId: string | null
  effects: boolean
  scenes?: ReadonlyMap<string, Scene>
}

export function SceneBackground({
  characterId,
  effects,
  scenes = bundledScenes,
}: SceneBackgroundProps) {
  const scene = characterId ? scenes.get(characterId) : undefined
  const light = useLight()
  const ref = useParallax(effects && Boolean(scene))
  if (!scene) return null

  const { focus, ambience } = scene.manifest
  return (
    <div
      ref={ref}
      className={`scene scene--${light} ${effects ? 'scene--effects' : ''}`}
      data-testid="scene"
      aria-hidden
    >
      <div
        key={characterId}
        className="scene__image"
        style={{
          backgroundImage: `url("${scene.imageUrl}")`,
          backgroundPosition: `${focus.x * 100}% ${focus.y * 100}%`,
        }}
      />
      <div className="scene__light" />
      {effects && <Particles ambience={ambience} />}
      <div className="scene__shade" />
    </div>
  )
}

export function hasScene(characterId: string | null, scenes = bundledScenes): boolean {
  return characterId !== null && scenes.has(characterId)
}
