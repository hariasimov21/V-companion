import { useState } from 'react'

import { AvatarView } from './avatar/AvatarView'
import { TouchLayer } from './avatar/touch/TouchLayer'
import { CharacterPicker } from './components/CharacterPicker'
import { ChatPanel } from './components/ChatPanel'
import { ForgetConversationButton } from './components/ForgetConversationButton'
import { MemoryPanel } from './components/MemoryPanel'
import { StatusBar } from './components/StatusBar'
import { loadSceneEffects, saveSceneEffects } from './scene/light'
import { hasScene, SceneBackground } from './scene/SceneBackground'
import { useCompanionSession } from './session/useCompanionSession'
import {
  selectCanClearConversation,
  selectCanSend,
  selectCanTalk,
  selectCanTouch,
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
    requestMemory,
    editMemory,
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
    touch,
  } = useCompanionSession()
  const { session } = state
  const characterName = session?.characterName ?? '…'
  const characterId = session?.characterId ?? null
  const [sceneEffects, setSceneEffects] = useState(loadSceneEffects)
  const withScene = hasScene(characterId)
  const toggleSceneEffects = (on: boolean) => {
    setSceneEffects(on)
    saveSceneEffects(on)
  }

  return (
    <div className={`app ${withScene ? 'app--scene' : ''}`}>
      <SceneBackground characterId={characterId} effects={sceneEffects} />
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
        sceneEffects={withScene ? sceneEffects : undefined}
        onSceneEffects={toggleSceneEffects}
      />
      <main className="app__body">
        <section className="avatar-stage">
          <AvatarView controller={avatar} characterId={characterId}>
            {state.touchZones.length > 0 && (
              <TouchLayer
                zones={state.touchZones}
                enabled={selectCanTouch(state)}
                bubble={state.touchBubble}
                onTouch={touch}
              />
            )}
          </AvatarView>
          {session ? (
            <>
              <CharacterPicker
                characters={session.characters}
                currentId={session.characterId}
                disabled={!selectCanSwitchCharacter(state)}
                onSelect={selectCharacter}
              />
              <MemoryPanel
                key={`memory-${session.characterId}`}
                characterName={session.characterName}
                memory={state.memory}
                disabled={state.connection !== 'connected'}
                onOpen={requestMemory}
                onSave={editMemory}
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
