import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { initialAppState } from '../state/appState'
import { StatusBar } from './StatusBar'

afterEach(cleanup)

describe('StatusBar', () => {
  it('shows Offline and privacy indicators off by default', () => {
    render(<StatusBar state={initialAppState} />)
    expect(screen.getByTestId('status').textContent).toBe('Offline')
    expect(screen.getByText('Mic OFF')).toBeTruthy()
    expect(screen.getByText('Camera OFF')).toBeTruthy()
  })

  it('shows the backend phase and flags remote AI providers', () => {
    render(
      <StatusBar
        state={{
          ...initialAppState,
          connection: 'connected',
          phase: 'thinking',
          session: {
            characterId: 'akari',
            characterName: 'Akari',
            characters: [],
            aiProvider: 'openai',
            aiIsRemote: true,
            aiModel: null,
            aiModels: [],
            modelLoading: false,
            voiceAvailable: false,
            voiceEnabled: true,
            micAvailable: false,
            initiativeEnabled: false,
            privacy: {
              microphone_enabled: false,
              camera_enabled: false,
              remote_vision_enabled: false,
              web_search_enabled: false,
            },
          },
        }}
      />,
    )
    expect(screen.getByTestId('status').textContent).toBe('Thinking')
    expect(screen.getByText('AI: openai (remote)')).toBeTruthy()
  })

  it('keeps the audio settings behind the 🎧 Audio button', () => {
    const onToggleVoice = vi.fn()
    const onVoiceVolume = vi.fn()
    const session = {
      characterId: 'akari',
      characterName: 'Akari',
      characters: [],
      aiProvider: 'ollama',
      aiIsRemote: false,
      aiModel: null,
      aiModels: [],
      modelLoading: false,
      voiceAvailable: true,
      voiceEnabled: true,
      micAvailable: false,
      initiativeEnabled: false,
      privacy: {
        microphone_enabled: false,
        camera_enabled: false,
        remote_vision_enabled: false,
        web_search_enabled: false,
      },
    }
    render(
      <StatusBar
        state={{ ...initialAppState, connection: 'connected', session }}
        onToggleVoice={onToggleVoice}
        voiceVolume={0.8}
        onVoiceVolume={onVoiceVolume}
      />,
    )
    expect(screen.queryByLabelText('Volumen de la voz')).toBeNull() // closed by default

    fireEvent.click(screen.getByText('🎧 Audio'))
    fireEvent.click(screen.getByLabelText('Hablar en voz alta'))
    expect(onToggleVoice).toHaveBeenCalledWith(false)
    expect(screen.getByText('80%')).toBeTruthy()
    fireEvent.change(screen.getByLabelText('Volumen de la voz'), { target: { value: '1.2' } })
    expect(onVoiceVolume).toHaveBeenCalledWith(1.2)
    expect(screen.getByText(/PRIVACY_MICROPHONE_ENABLED=true/)).toBeTruthy() // mic is off

    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByLabelText('Volumen de la voz')).toBeNull()
  })

  it('turns the initiative on and off', () => {
    const onToggleInitiative = vi.fn()
    const session = {
      characterId: 'akari',
      characterName: 'Akari',
      characters: [],
      aiProvider: 'ollama',
      aiIsRemote: false,
      aiModel: null,
      aiModels: [],
      modelLoading: false,
      voiceAvailable: true,
      voiceEnabled: true,
      micAvailable: false,
      initiativeEnabled: false,
      privacy: {
        microphone_enabled: false,
        camera_enabled: false,
        remote_vision_enabled: false,
        web_search_enabled: false,
      },
    }
    render(
      <StatusBar
        state={{ ...initialAppState, connection: 'connected', session }}
        onToggleInitiative={onToggleInitiative}
      />,
    )
    fireEvent.click(screen.getByText('💬 Iniciativa OFF'))
    expect(onToggleInitiative).toHaveBeenCalledWith(true)
  })
})
