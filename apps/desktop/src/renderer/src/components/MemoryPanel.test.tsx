import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { MemoryView } from '../state/appState'
import { MemoryPanel } from './MemoryPanel'

afterEach(cleanup)

const MEMORY: MemoryView = {
  facts: ['Se llama Jame', 'Tiene un perro, Toby', 'Odia el café'],
  summary: 'Hablamos de su paseo.',
  enabled: true,
}

function setup(memory: MemoryView | null = MEMORY) {
  const onOpen = vi.fn()
  const onSave = vi.fn()
  const view = render(
    <MemoryPanel
      characterName="Mimi"
      memory={memory}
      disabled={false}
      onOpen={onOpen}
      onSave={onSave}
    />,
  )
  fireEvent.click(screen.getByText('🧠 Lo que recuerda de ti'))
  const rerender = (next: MemoryView | null) =>
    view.rerender(
      <MemoryPanel
        characterName="Mimi"
        memory={next}
        disabled={false}
        onOpen={onOpen}
        onSave={onSave}
      />,
    )
  return { onOpen, onSave, rerender }
}

describe('MemoryPanel', () => {
  it('asks for the memory when opened and shows it', () => {
    const { onOpen } = setup()
    expect(onOpen).toHaveBeenCalledOnce()
    expect(screen.getByLabelText<HTMLInputElement>('Dato 1').value).toBe('Se llama Jame')
    expect(screen.getByLabelText<HTMLTextAreaElement>('Resumen').value).toBe(
      'Hablamos de su paseo.',
    )
  })

  it('waits for the backend before showing anything', () => {
    const { rerender } = setup(null)
    expect(screen.getByText('Cargando…')).toBeTruthy()
    rerender(MEMORY)
    expect(screen.getByLabelText<HTMLInputElement>('Dato 3').value).toBe('Odia el café')
  })

  it('saves corrections, removals, additions and the new order', () => {
    const { onSave } = setup()
    expect(screen.getByText<HTMLButtonElement>('Guardar').disabled).toBe(true)

    fireEvent.change(screen.getByLabelText('Dato 1'), { target: { value: 'Se llama Jaime' } })
    fireEvent.click(screen.getByLabelText('Borrar dato 3'))
    fireEvent.click(screen.getByLabelText('Subir dato 2'))
    fireEvent.change(screen.getByLabelText('Nuevo dato'), { target: { value: '  Vive en Santiago ' } })
    fireEvent.click(screen.getByText('Añadir'))
    fireEvent.click(screen.getByText('Guardar'))

    expect(onSave).toHaveBeenCalledWith(
      ['Tiene un perro, Toby', 'Se llama Jaime', 'Vive en Santiago'],
      'Hablamos de su paseo.',
    )
  })

  it('forgets everything only after confirming', () => {
    const { onSave } = setup()
    fireEvent.click(screen.getByText('Olvidar todo lo que recuerda'))
    expect(onSave).not.toHaveBeenCalled()
    fireEvent.click(screen.getByText('Sí, olvidar todo'))
    expect(onSave).toHaveBeenCalledWith([], '')
  })

  it('follows automatic updates, but never over an edit in progress', () => {
    const { rerender } = setup()
    rerender({ ...MEMORY, facts: [...MEMORY.facts, 'Le gusta el té'] })
    expect(screen.getByLabelText<HTMLInputElement>('Dato 4').value).toBe('Le gusta el té')

    fireEvent.change(screen.getByLabelText('Dato 1'), { target: { value: 'Se llama Jaime' } })
    rerender({ ...MEMORY, facts: ['Algo nuevo'] })
    expect(screen.getByLabelText<HTMLInputElement>('Dato 1').value).toBe('Se llama Jaime')
    expect(screen.getByText(/actualizó sus recuerdos mientras editabas/)).toBeTruthy()
  })

  it('discarding closes without saving', () => {
    const { onSave } = setup()
    fireEvent.change(screen.getByLabelText('Dato 1'), { target: { value: 'otra cosa' } })
    fireEvent.click(screen.getByText('Descartar'))
    expect(onSave).not.toHaveBeenCalled()
    expect(screen.getByText('🧠 Lo que recuerda de ti')).toBeTruthy()
  })
})
