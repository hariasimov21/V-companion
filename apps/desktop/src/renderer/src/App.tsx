import { AvatarView } from './avatar/AvatarView'
import { CharacterPicker } from './components/CharacterPicker'
import { ChatPanel } from './components/ChatPanel'
import { ForgetConversationButton } from './components/ForgetConversationButton'
import { StatusBar } from './components/StatusBar'
import { useCompanionSession } from './session/useCompanionSession'
import {
  selectCanClearConversation,
  selectCanSend,
  selectCanTalk,
  selectCanSwitchCharacter,
  selectListenMode,
} from './state/appState'

export function App() {
  const {
    state,
    avatar,
    sendUserMessage,
    selectCharacter,
    clearConversation,
    selectModel,
    setVoice,
    setInitiative,
    noteDraft,
    voiceVolume,
    setVoiceVolume,
    startTalking,
    stopTalking,
    micDevice,
    setMicDevice,
    speakerDevice,
    setSpeakerDevice,
    setHandsFree,
    canInterrupt,
    setCanInterrupt,
  } = useCompanionSession()
  const { session } = state
  const characterName = session?.characterName ?? '…'

  return (
    <div className="app">
      <StatusBar
        state={state}
        onSelectModel={selectModel}
        onToggleVoice={setVoice}
        onToggleInitiative={setInitiative}
        voiceVolume={voiceVolume}
        onVoiceVolume={setVoiceVolume}
        micDevice={micDevice}
        onMicDevice={setMicDevice}
        speakerDevice={speakerDevice}
        onSpeakerDevice={setSpeakerDevice}
        canInterrupt={canInterrupt}
        onCanInterrupt={setCanInterrupt}
      />
      <main className="app__body">
        <section className="avatar-stage">
          <AvatarView controller={avatar} characterId={session?.characterId ?? null} />
          {session ? (
            <>
              <CharacterPicker
                characters={session.characters}
                currentId={session.characterId}
                disabled={!selectCanSwitchCharacter(state)}
                onSelect={selectCharacter}
              />
              <ForgetConversationButton
                key={session.characterId}
                characterName={session.characterName}
                disabled={!selectCanClearConversation(state)}
                onConfirm={clearConversation}
              />
            </>
          ) : (
            <h1 className="avatar-stage__name">{characterName}</h1>
          )}
        </section>
        <ChatPanel
          characterName={characterName}
          messages={state.messages}
          canSend={selectCanSend(state)}
          error={state.lastError}
          onSend={sendUserMessage}
          notice={state.notice}
          searching={state.searching}
          mic={state.mic}
          micAvailable={Boolean(session?.micAvailable)}
          canTalk={selectCanTalk(state)}
          onTalkStart={startTalking}
          onTalkStop={stopTalking}
          handsFree={state.handsFree}
          listenMode={selectListenMode(state, canInterrupt)}
          onHandsFree={setHandsFree}
          onDraft={noteDraft}
        />
      </main>
    </div>
  )
}
