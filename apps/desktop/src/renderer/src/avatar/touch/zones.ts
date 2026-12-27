import type { TouchZone } from '../../protocol/types'

/** The zone under a point given in fractions (0..1) of the avatar image; the first wins. */
export function zoneAt(zones: TouchZone[], x: number, y: number): string | null {
  const zone = zones.find(({ areas }) =>
    areas.some((a) => x >= a.x && x <= a.x + a.width && y >= a.y && y <= a.y + a.height),
  )
  return zone?.id ?? null
}
