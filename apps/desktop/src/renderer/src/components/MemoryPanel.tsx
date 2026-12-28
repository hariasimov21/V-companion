import { useState } from 'react'

import { MEMORY_LIMITS } from '../protocol/types'
import type { MemoryView } from '../state/appState'

interface MemoryPanelProps {
  characterName: string
  /** What the backend says the character remembers; null until it answers. */
  memory: MemoryView | null
  disabled: boolean
  /** Asks the backend for the current memory (each time the panel opens). */
  onOpen: () => void
  onSave: (facts: string[], summary: string) => void
}

interface Draft {
  facts: string[]
  summary: string
}

const sameMemory = (a: Draft, b: Draft) =>
  a.summary === b.summary &&
  a.facts.length === b.facts.length &&
  a.facts.every((fact, i) => fact === b.facts[i])

/** "What I remember about you": read and correct the character's long-term memory. */
export function MemoryPanel({ characterName, memory, disabled, onOpen, onSave }: MemoryPanelProps) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState<Draft | null>(null)
  const [dirty, setDirty] = useState(false)
  const [changedMeanwhile, setChangedMeanwhile] = useState(false)
  const [newFact, setNewFact] = useState('')
  const [confirmingForget, setConfirmingForget] = useState(false)
  // Last memory received from the backend, to notice a new one during render.
  const [received, setReceived] = useState<MemoryView | null>(null)

  // Follow the backend (e.g. an automatic memory update) unless the user is editing.
  if (open && memory !== null && memory !== received) {
    const incoming = { facts: memory.facts, summary: memory.summary }
    const changed = received === null || !sameMemory(received, incoming)
    setReceived(memory)
    if (!dirty) {
      setDraft(incoming)
    } else if (changed) {
      setChangedMeanwhile(true)
    }
  }

  const openPanel = () => {
    setReceived(null)
    setDraft(null)
    setDirty(false)
    setChangedMeanwhile(false)
    setConfirmingForget(false)
    setNewFact('')
    setOpen(true)
    onOpen()
  }

  const close = () => setOpen(false)

  const change = (next: Draft) => {
    setDraft(next)
    setDirty(true)
  }

  const save = (facts: string[], summary: string) => {
    onSave(
      facts.map((f) => f.trim()).filter(Boolean),
      summary.trim(),
    )
    // The backend answers with the saved memory, which then replaces the draft.
    setDirty(false)
    setChangedMeanwhile(false)
  }

  if (!open) {
    return (
      <button
        type="button"
        className="memory-open"
        disabled={disabled}
        title={`Mira y corrige lo que ${characterName} recuerda de ti`}
        onClick={openPanel}
      >
        🧠 Lo que recuerda de ti
      </button>
    )
  }

  const addFact = () => {
    const text = newFact.trim()
    if (!draft || !text || draft.facts.length >= MEMORY_LIMITS.facts) return
    change({ ...draft, facts: [...draft.facts, text] })
    setNewFact('')
  }

  const moveUp = (index: number) => {
    if (!draft || index === 0) return
    const facts = [...draft.facts]
    facts.splice(index - 1, 0, ...facts.splice(index, 1))
    change({ ...draft, facts })
  }

  return (
    <div className="memory-overlay" onClick={close}>
      <div
        className="memory-panel"
        role="dialog"
        aria-label={`Lo que ${characterName} recuerda de ti`}
        onClick={(event) => event.stopPropagation()}
        onKeyDown={(event) => event.key === 'Escape' && close()}
      >
        <header className="memory-panel__header">
          <h2>Lo que {characterName} recuerda de ti</h2>
          <button type="button" className="memory-panel__close" onClick={close} aria-label="Cerrar">
            ✕
          </button>
        </header>

        {draft === null ? (
          <p className="memory-panel__note">Cargando…</p>
        ) : (
          <>
            {memory && !memory.enabled && (
              <p className="memory-panel__note memory-panel__note--warn">
                La memoria a largo plazo está apagada (LONG_TERM_MEMORY_ENABLED): no aprenderá
                nada nuevo.
              </p>
            )}
            {changedMeanwhile && (
              <p className="memory-panel__note memory-panel__note--warn">
                {characterName} actualizó sus recuerdos mientras editabas. Si guardas, tu versión
                los reemplaza.
              </p>
            )}

            <section>
              <h3>Datos sobre ti</h3>
              <p className="memory-panel__hint">
                Los primeros son los más importantes: si falta espacio, solo se usan esos.
              </p>
              {draft.facts.length === 0 ? (
                <p className="memory-panel__note">Todavía no recuerda ningún dato.</p>
              ) : (
                <ol className="memory-panel__facts">
                  {draft.facts.map((fact, index) => (
                    <li key={index}>
                      <input
                        value={fact}
                        maxLength={MEMORY_LIMITS.factChars}
                        aria-label={`Dato ${index + 1}`}
                        onChange={(event) => {
                          const facts = [...draft.facts]
                          facts[index] = event.target.value
                          change({ ...draft, facts })
                        }}
                      />
                      <button
                        type="button"
                        title="Subir (más importante)"
                        aria-label={`Subir dato ${index + 1}`}
                        disabled={index === 0}
                        onClick={() => moveUp(index)}
                      >
                        ↑
                      </button>
                      <button
                        type="button"
                        title="Olvidar este dato"
                        aria-label={`Borrar dato ${index + 1}`}
                        onClick={() =>
                          change({ ...draft, facts: draft.facts.filter((_, i) => i !== index) })
                        }
                      >
                        ✕
                      </button>
                    </li>
                  ))}
                </ol>
              )}
              <div className="memory-panel__add">
                <input
                  value={newFact}
                  maxLength={MEMORY_LIMITS.factChars}
                  placeholder="Añadir un dato (p. ej. «Mi perro se llama Toby»)"
                  aria-label="Nuevo dato"
                  disabled={draft.facts.length >= MEMORY_LIMITS.facts}
                  onChange={(event) => setNewFact(event.target.value)}
                  onKeyDown={(event) => event.key === 'Enter' && addFact()}
                />
                <button type="button" onClick={addFact} disabled={!newFact.trim()}>
                  Añadir
                </button>
              </div>
            </section>

            <section>
              <h3>Resumen de conversaciones anteriores</h3>
              <textarea
                value={draft.summary}
                maxLength={MEMORY_LIMITS.summaryChars}
                rows={5}
                aria-label="Resumen"
                placeholder="Aún no hay resumen."
                onChange={(event) => change({ ...draft, summary: event.target.value })}
              />
            </section>

            <footer className="memory-panel__footer">
              {confirmingForget ? (
                <div className="memory-panel__confirm" role="alertdialog">
                  <span>¿Borrar todos sus recuerdos? La conversación se mantiene.</span>
                  <button
                    type="button"
                    className="memory-panel__danger"
                    onClick={() => {
                      setConfirmingForget(false)
                      save([], '')
                    }}
                  >
                    Sí, olvidar todo
                  </button>
                  <button type="button" onClick={() => setConfirmingForget(false)}>
                    Cancelar
                  </button>
                </div>
              ) : (
                <>
                  <button
                    type="button"
                    className="memory-panel__forget"
                    onClick={() => setConfirmingForget(true)}
                  >
                    Olvidar todo lo que recuerda
                  </button>
                  <span className="memory-panel__spacer" />
                  <button type="button" onClick={close}>
                    {dirty ? 'Descartar' : 'Cerrar'}
                  </button>
                  <button
                    type="button"
                    className="memory-panel__save"
                    disabled={!dirty}
                    onClick={() => save(draft.facts, draft.summary)}
                  >
                    Guardar
                  </button>
                </>
              )}
            </footer>
          </>
        )}
      </div>
    </div>
  )
}
