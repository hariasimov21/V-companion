import { type PointerEvent, useEffect, useState } from 'react'

import type { Emotion, TouchKind, TouchZone } from '../../protocol/types'
import type { TouchBubble } from '../../state/appState'
import { TouchGesture } from './TouchGesture'
import { zoneAt } from './zones'

interface TouchLayerProps {
  zones: TouchZone[]
  /** False while the character is busy: touches do nothing. */
  enabled: boolean
  bubble: TouchBubble | null
  onTouch: (zone: string, kind: TouchKind) => void
}

const EFFECTS: Partial<Record<Emotion, string>> = {
  happy: '♥',
  excited: '♥',
  embarrassed: '♥',
  annoyed: '💢',
  surprised: '❗',
  sad: '💧',
}

/** Invisible layer over the avatar: turns presses into touches and shows the reaction. */
export function TouchLayer({ zones, enabled, bubble, onTouch }: TouchLayerProps) {
  const [gesture] = useState(() => new TouchGesture())
  useEffect(() => {
    gesture.listen((zone, kind) => {
      if (enabled) onTouch(zone, kind)
    })
  }, [gesture, enabled, onTouch])
  useEffect(() => () => gesture.cancel(), [gesture])
  const [over, setOver] = useState(false)
  const [point, setPoint] = useState({ x: 0.5, y: 0.2 })

  const locate = (event: PointerEvent<HTMLDivElement>) => {
    const box = event.currentTarget.getBoundingClientRect()
    const x = (event.clientX - box.left) / box.width
    const y = (event.clientY - box.top) / box.height
    return { x, y, zone: zoneAt(zones, x, y) }
  }

  return (
    <div
      className={`touch-layer${over ? ' touch-layer--over' : ''}`}
      data-testid="touch-layer"
      onPointerDown={(event) => {
        if (event.button !== 0) return
        const { x, y, zone } = locate(event)
        if (zone !== null) setPoint({ x, y })
        gesture.press(zone)
      }}
      onPointerMove={(event) => {
        const { zone } = locate(event)
        setOver(zone !== null)
        gesture.move(zone)
      }}
      onPointerUp={() => gesture.release()}
      onPointerCancel={() => gesture.cancel()}
      onPointerLeave={() => {
        setOver(false)
        gesture.cancel()
      }}
      onContextMenu={(event) => event.preventDefault()} // long press on touch screens
    >
      {bubble && (
        <>
          <span
            key={bubble.id}
            className="touch-layer__effect"
            style={{ left: `${point.x * 100}%`, top: `${point.y * 100}%` }}
            aria-hidden
          >
            {EFFECTS[bubble.emotion]}
          </span>
          <p className="touch-layer__bubble" role="status">
            {bubble.text}
          </p>
        </>
      )}
    </div>
  )
}
