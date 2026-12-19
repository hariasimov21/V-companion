import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { AudioSettings, type AudioSettingsProps } from './AudioSettings'

const devices = [
  { kind: 'audioinput', deviceId: 'default', label: 'Predeterminado' },
  { kind: 'audioinput', deviceId: 'usb-mic', label: 'Micrófono USB' },
  { kind: 'audioinput', deviceId: 'sony', label: 'Auriculares Sony (micrófono)' },
  { kind: 'audiooutput', deviceId: 'sony-out', label: 'Auriculares Sony' },
]

function props(overrides: Partial<AudioSettingsProps> = {}): AudioSettingsProps {
  return {
    voiceAvailable: true,
    voiceEnabled: true,
    onToggleVoice: vi.fn(),
    volume: 1,
    onVolume: vi.fn(),
    micAvailable: true,
    micDevice: '',
    onMicDevice: vi.fn(),
    speakerDevice: '',
    onSpeakerDevice: vi.fn(),
    canInterrupt: false,
    onCanInterrupt: vi.fn(),
    ...overrides,
  }
}

async function openPanel(p: AudioSettingsProps) {
  render(<AudioSettings {...p} />)
  await act(async () => {
    fireEvent.click(screen.getByText('🎧 Audio'))
  })
}

describe('AudioSettings', () => {
  beforeEach(() => {
    vi.stubGlobal('navigator', {
      mediaDevices: {
        enumerateDevices: vi.fn().mockResolvedValue(devices),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      },
    })
  })
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
  })

  it('lists the microphones and remembers the choice', async () => {
    const p = props()
    await openPanel(p)
    const select = screen.getByLabelText<HTMLSelectElement>('Micrófono')
    expect(Array.from(select.options).map((o) => o.text)).toEqual([
      'Predeterminado del sistema',
      'Micrófono USB',
      'Auriculares Sony (micrófono)',
    ])
    fireEvent.change(select, { target: { value: 'sony' } })
    expect(p.onMicDevice).toHaveBeenCalledWith('sony')
    expect(screen.getByText('Probar micrófono')).toBeTruthy()
  })

  it('explains how to enable the microphone when it is off', async () => {
    await openPanel(props({ micAvailable: false }))
    expect(screen.queryByLabelText('Micrófono')).toBeNull()
    expect(screen.getByText(/PRIVACY_MICROPHONE_ENABLED=true/)).toBeTruthy()
  })

  it('offers to reveal device names before the microphone was ever allowed', async () => {
    vi.stubGlobal('navigator', {
      mediaDevices: {
        enumerateDevices: vi.fn().mockResolvedValue(devices.map((d) => ({ ...d, label: '' }))),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
      },
    })
    await openPanel(props())
    expect(screen.getByText('Permitir el micrófono para ver sus nombres')).toBeTruthy()
  })
})
