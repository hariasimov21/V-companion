import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { lightAt } from './light'
import { buildScenes, parseSceneManifest, type Scene } from './sceneAssets'
import { SceneBackground } from './SceneBackground'

const manifest = {
  version: 1,
  id: 'akari',
  background: 'background.webp',
  focus: { x: 0.3, y: 0.6 },
  ambience: 'motes',
}

describe('scene manifest', () => {
  it('parses a valid manifest and tolerates an unknown ambience', () => {
    expect(parseSceneManifest(manifest)?.focus).toEqual({ x: 0.3, y: 0.6 })
    expect(parseSceneManifest({ ...manifest, ambience: 'snow' })?.ambience).toBe('none')
  })

  it.each([
    { ...manifest, version: 2 },
    { ...manifest, id: '' },
    { ...manifest, focus: { x: 1.5, y: 0 } },
    { ...manifest, background: 3 },
    null,
  ])('rejects %j', (data) => {
    expect(parseSceneManifest(data)).toBeNull()
  })

  it('pairs each manifest with its image and skips sets without one', () => {
    const scenes = buildScenes(
      {
        './assets/akari/scene.json': manifest,
        './assets/mimi/scene.json': { ...manifest, id: 'mimi' },
      },
      { './assets/akari/background.webp': '/url/akari.webp' },
    )
    expect([...scenes.keys()]).toEqual(['akari'])
    expect(scenes.get('akari')?.imageUrl).toBe('/url/akari.webp')
  })
})

describe('light', () => {
  it.each([
    [7, 'dawn'],
    [12, 'day'],
    [19, 'dusk'],
    [23, 'night'],
    [3, 'night'],
  ])('at %i h is %s', (hour, light) => {
    expect(lightAt(new Date(2026, 11, 26, hour, 30))).toBe(light)
  })
})

describe('SceneBackground', () => {
  const parsed = parseSceneManifest(manifest)
  if (!parsed) throw new Error('fixture must be valid')
  const scenes = new Map<string, Scene>([['akari', { manifest: parsed, imageUrl: '/url/akari.webp' }]])

  it('draws nothing for a character without a background', () => {
    render(<SceneBackground characterId="mimi" effects scenes={scenes} />)
    expect(screen.queryByTestId('scene')).toBeNull()
  })

  it('frames the image on its focus point and adds particles only with effects', () => {
    const { container, rerender } = render(
      <SceneBackground characterId="akari" effects scenes={scenes} />,
    )
    const image = container.querySelector<HTMLElement>('.scene__image')
    expect(image?.style.backgroundPosition).toBe('30% 60%')
    expect(container.querySelectorAll('.scene__particle').length).toBeGreaterThan(0)

    rerender(<SceneBackground characterId="akari" effects={false} scenes={scenes} />)
    expect(container.querySelectorAll('.scene__particle')).toHaveLength(0)
    expect(screen.getByTestId('scene').className).not.toContain('scene--effects')
  })
})
