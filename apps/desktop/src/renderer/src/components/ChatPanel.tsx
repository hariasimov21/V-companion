import { type FormEvent, useEffect, useRef, useState } from 'react'

import type { ChatEntry, MicState } from '../state/appState'
import type { ListenMode } from '../speech/HandsFreeListener'
import { HandsFreeButton } from './HandsFreeButton'
import { MessageContent, MessageSources } from './MessageContent'
import { PushToTalkButton } from './PushToTalkButton'

interface ChatPanelProps {
  characterName: string
  messages: ChatEntry[]
  canSend: boolean
  error: string | null
  onSend: (text: string) => boolean
  notice?: string | null
  /** Query being looked up on the internet right now. */
  searching?: string | null
  /** Push-to-talk; the button is hidden when the microphone is not available. */
  mic?: MicState
  micAvailable?: boolean
  canTalk?: boolean
  onTalkStart?: () => void
  onTalkStop?: () => void
  /** Hands-free: the microphone stays open and sentences are sent on their own. */
  handsFree?: boolean
  listenMode?: ListenMode
  onHandsFree?: (on: boolean) => void
  /** Called on every edit of the draft (`empty`: nothing left written). */
  onDraft?: (empty: boolean) => void
}

export function ChatPanel({
  characterName,
  messages,
  canSend,
  error,
  onSend,
  notice = null,
  searching = null,
  mic = 'idle',
  micAvailable = false,
  canTalk = false,
  onTalkStart = () => undefined,
  onTalkStop = () => undefined,
  handsFree = false,
  listenMode = 'listen',
  onHandsFree = () => undefined,
  onDraft = () => undefined,
}: ChatPanelProps) {
  const [draft, setDraft] = useState('')
  const listEnd = useRef<HTMLDivElement>(null)

  useEffect(() => {
    listEnd.current?.scrollIntoView?.({ behavior: 'smooth' })
  }, [messages.length, searching])

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (canSend && onSend(draft)) setDraft('')
  }

  return (
    <section className="chat-panel">
      <div className="chat-panel__messages">
        {messages.length === 0 && <p className="chat-panel__empty">Escribe algo para empezar.</p>}
        {messages.map((message) => (
          <div key={message.id} className={`chat-message chat-message--${message.role}`}>
            <span className="chat-message__author">
              {message.role === 'user' ? 'Tú' : characterName}
              {message.role === 'assistant' && (
                <span className="chat-message__meta"> · {message.emotion}</span>
              )}
            </span>
            <p>{message.text}</p>
            {message.role === 'assistant' && message.content && (
              <MessageContent markdown={message.content} />
            )}
            {message.role === 'assistant' && message.sources.length > 0 && (
              <MessageSources sources={message.sources} />
            )}
          </div>
        ))}
        {searching && (
          <p className="chat-panel__searching" role="status">
            🔎 Buscando en internet: «{searching}»…
          </p>
        )}
        <div ref={listEnd} />
      </div>
      {error && (
        <div className="chat-panel__error" role="alert">
          {error}
        </div>
      )}
      {notice && !error && (
        <div className="chat-panel__notice" role="status">
          {notice}
        </div>
      )}
      <form className="chat-panel__form" onSubmit={submit}>
        <input
          value={draft}
          onChange={(event) => {
            setDraft(event.target.value)
            onDraft(!event.target.value.trim())
          }}
          placeholder={canSend ? 'Mensaje…' : 'Esperando…'}
          maxLength={4000}
          aria-label="Mensaje"
        />
        <button type="submit" disabled={!canSend || !draft.trim()}>
          Enviar
        </button>
        {micAvailable && (
          <HandsFreeButton on={handsFree} mic={mic} mode={listenMode} onToggle={onHandsFree} />
        )}
        {micAvailable && !handsFree && (
          <PushToTalkButton
            mic={mic}
            canTalk={canTalk}
            onStart={onTalkStart}
            onStop={onTalkStop}
          />
        )}
      </form>
    </section>
  )
}
