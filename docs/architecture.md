# Arquitectura

Estado: **Fase 2 en curso (avatar de sprites y varios personajes listos; Live2D pendiente)**. Este documento se actualiza cuando cambia la
arquitectura de forma significativa.

## Vista general

```mermaid
flowchart LR
    User((Usuario)) --> Desktop

    subgraph Desktop["apps/desktop (Electron + React)"]
        UI[Componentes React] --> Session[useCompanionSession]
        Session --> Client[BackendClient<br/>WS + backoff]
        Session --> Director[AvatarDirector]
        Session --> Speech[SpeechOutput]
        Director --> AvatarCtl[[AvatarController<br/>ObservableAvatarController]]
        AvatarCtl --> View{AvatarView}
        View --> Sprite[SpriteAvatar<br/>static o layered]
        View -->|sin sprites| Placeholder[PlaceholderAvatar SVG]
        View -.pendiente.-> Live2D[Live2DAvatar]
    end

    Client <-->|WebSocket JSON tipado| WS

    subgraph Backend["apps/backend (FastAPI)"]
        WS[api/websocket] --> Conv[ConversationService]
        Conv --> State[(CharacterStateStore)]
        Conv --> Char[CharacterRegistry<br/>CharacterService por personaje]
        Conv --> Store[(ConversationStore<br/>SQLite, por personaje)]
        Conv --> AI[[AIProvider]]
        AI --> Mock[MockAIProvider]
        AI --> Ollama[OllamaProvider]
        AI -.->|PRIVACY_CLOUD_AI_ENABLED| Hybrid[HybridProvider<br/>Ollama + AnthropicProvider]
        AI -.-> OpenAI[OpenAIProvider]
        Conv --> Parser[response_parser]
        Conv --> Speech[SpeechService]
        State -->|state_changed| Conn[ConnectionManager]
        Conv -->|assistant_message| Conn
        Speech -->|speech_audio / speech_end| Conn
    end

    subgraph TTS["apps/tts (FastAPI, entorno propio)"]
        Speak[POST /speak<br/>Qwen3-TTS 0.6B Q8_0 · qwentts.cpp]
    end

    Speech -->|texto + personaje → PCM en streaming| Speak
    Speak --- Voice[/characters/id/voice.wav + voice.txt/]

    Char --- Yaml[/characters/id/character.yaml + prompt.md/]
```

Las líneas punteadas son implementaciones planificadas (stubs o fases futuras).

## Flujo de un turno

```mermaid
sequenceDiagram
    participant UI as React
    participant WS as WebSocket
    participant Conv as ConversationService
    participant AI as AIProvider
    participant State as CharacterStateStore

    UI->>WS: user_message {text}
    WS->>Conv: handle_user_message
    Conv->>State: THINKING
    State-->>UI: state_changed thinking
    Conv->>AI: chat(ChatContext)
    AI-->>Conv: texto crudo (JSON esperado)
    Conv->>Conv: parse_assistant_reply → AssistantReply validado
    Conv-->>UI: assistant_message {text, emotion, gesture...}
    Conv->>State: SPEAKING
    State-->>UI: state_changed speaking
    UI->>UI: AvatarDirector → expresión/gesto; SpeechOutput "habla"
    UI->>WS: speech_finished
    WS->>Conv: finish_speaking
    Conv->>State: IDLE
    State-->>UI: state_changed idle
```

Si el proveedor falla o excede `AI_TIMEOUT_SECONDS`: `THINKING → ERROR`, se envía
`error {code, message}` y la UI muestra "AI connection error". El siguiente mensaje del
usuario sale de `ERROR` directamente a `THINKING`.

## Decisiones clave

| Decisión | Motivo |
|---|---|
| **El backend es dueño del estado** (`CharacterStateStore`) | Única fuente de verdad. La UI solo refleja `state_changed`; la conexión (`offline`) es lo único que decide el frontend. |
| **Máquina de estados con transiciones permitidas** | Evita combinaciones de booleanos imposibles (`thinking && speaking`). Ver `ALLOWED_TRANSITIONS` en `app/character/state.py`. |
| **`speech_finished` lo envía el cliente** | Solo el cliente sabe cuándo terminó de reproducir. Hoy es una estimación por longitud de texto; en Fase 3 será el fin real del audio TTS. Mismo protocolo. |
| **El esquema de respuesta viaja en `ChatContext.response_schema`** | Los proveedores con salida estructurada (Ollama `format`, OpenAI `response_format`) lo aplican; el parser sigue validando por si acaso. |
| **El historial guarda la respuesta del asistente como JSON completo** | Los modelos imitan el historial. Con turnos previos en texto plano, gpt-oss devolvía respuestas vacías bajo un esquema JSON (2/5 correctas); con JSON, 5/5. |
| **Hooks opcionales `warm_up()` / `aclose()` en `AIProvider`** | Precargar el modelo al iniciar (en segundo plano, sin bloquear el arranque) y cerrar clientes HTTP al apagar. |
| **El proveedor devuelve texto crudo; el parser valida** | Toda salida del modelo pasa por la misma validación campo a campo con valores seguros por defecto, sin importar el proveedor. |
| **Fixtures de protocolo compartidas** (`shared/protocol-fixtures`) | Los tipos TS y Pydantic están duplicados a mano; ambos test suites validan los mismos JSON, así que cualquier divergencia rompe un test. Se evitó generar código para no añadir tooling en el MVP. |
| **`AvatarController` + `AvatarDirector`** | El director traduce eventos del agente a comandos semánticos; el controller los traduce al motor gráfico. Live2D/VRM solo implementan `AvatarController`. |
| **Estado del avatar separado de la vista** (`ObservableAvatarController`) | Un único estado observable (expresión, gesto, parpadeo, boca); cada renderer (sprites, SVG) solo decide cómo dibujarlo. |
| **Sprites por capas (cuerpo + ojos + boca)** | Con imágenes alineadas, ojos y boca de imágenes distintas se combinan (p. ej. ojos tristes + boca abierta al hablar). Las capas tienen bordes difuminados que solapan en la nariz. |
| **Assets de sprites empaquetados por Vite** (`import.meta.glob`) | Funcionan igual en desarrollo y en el build (sin `fetch` de `file://`). Si la carpeta está vacía, se usa el placeholder. |
| **Preparación de assets offline** (`tools/avatar/`) | Quitar el fondo requiere un modelo de ML (rembg); se hace una vez al generar, no en la app. La herramienta valida que las imágenes estén alineadas. |
| **Un personaje por carpeta** (`characters/<id>/`) | Personalidad, prompt y avatar viajan juntos; añadir un personaje es crear una carpeta. El `id` es el nombre de la carpeta y también el del set de sprites, así el frontend no necesita otra tabla. |
| **Una conversación por personaje** | Con el historial de otro, el nuevo personaje respondería como el viejo (los modelos imitan el historial). Cada personaje lee y escribe solo la suya; `character_changed` y `session_ready` llevan su `history` para que el cliente la muestre. Cambiar se rechaza (`busy`) mientras hay un turno en curso. |
| **`prompt.md` + contexto de la app al final** | Las personalidades escritas a mano mencionan cámara, micrófono y acciones entre asteriscos. Una sección final "CURRENT APP CONTEXT" dice qué existe hoy, sin editar el texto del personaje. |
| **`OLLAMA_NUM_CTX=16384`** | Los prompts de personalidad ocupan ~5k tokens; con la ventana por defecto de Ollama, el inicio de la conversación se cortaría sin avisar. Se envía igual en la precarga y en cada mensaje, para que Ollama no recargue el modelo. |
| **Sprites static y layered** | Un personaje puede tener una sola imagen mientras se generan sus variantes de cara; pasar a layered es solo regenerar assets. |
| **Composition root** (`app/container.py`) | Único lugar donde se instancian servicios concretos; facilita tests y cambiar implementaciones. |
| **Turnos como tareas asyncio** | El socket sigue leyendo mientras la IA piensa (permite responder `busy` y, a futuro, interrupciones). |
| **Memoria a largo plazo por consolidación** | `MemoryConsolidator` (`app/memory/long_term.py`) pide al mismo modelo, con esquema JSON, una lista de hechos sobre el usuario y un resumen, fusionando la memoria anterior con los mensajes que el *próximo* prompt dejará fuera según el presupuesto real de tokens (con un intercambio de margen), en trozos que caben en la ventana. Corre como tarea en segundo plano tras el turno, una a la vez. `covered_until` (último id consolidado, tabla `long_term_memory`) es la marca: lo que está por encima está pendiente. Se guarda con comprobación previa (`commit_consolidation`: si la marca cambió, la actualización se descarta) y cada intento queda en `memory_consolidations` (`done`/`failed`/`stale`). Si falla, la marca no se mueve y se reintenta con espera creciente (30 s … 10 min). Mientras tanto, los mensajes fuera del prompt y aún sin consolidar van en una sección corta «JUST BEFORE THE MESSAGES BELOW» al final del prompt de sistema. La memoria va después de la personalidad para no romper la caché del prefijo, con un presupuesto (`LONG_TERM_MEMORY_MAX_TOKENS`, o `memory.max_tokens` del personaje) que se reduce si persona + turno + respuesta dejan poco espacio; los hechos se guardan completos (hasta 40, los importantes primero) y solo se recortan al mostrarlos. Una respuesta con `facts: []` no borra la memoria. Olvidar la conversación invalida una consolidación en curso (contador de generación). Sin embeddings: con decenas de hechos no hace falta búsqueda. |
| **Recordatorio de personaje dentro del último mensaje** | El prompt de personalidad (~4.700 tokens) queda lejos de la respuesta y gpt-oss acababa sonando a asistente genérico y muy breve. `CharacterService.build_reminder()` se añade entre corchetes al final del último mensaje del usuario en cada turno (no se guarda). No va como mensaje `system`: las plantillas de Ollama mueven los `system` al inicio (gpt-oss, qwen3) o, en mistral-nemo, los descartan si el último mensaje no es del usuario — con eso mistral-nemo perdía la personalidad entera. Con él las respuestas pasaron de 9–25 a 35–65 palabras sin coste de latencia. Longitud configurable con `reply_length`. |
| **Voz en un servicio aparte (`apps/tts`)** | Necesita una librería nativa con CUDA (qwentts.cpp) que no pinta nada en el entorno del backend, y la generación vive en un único hilo, una petición a la vez. El backend lo consume por HTTP local (`/speak` devuelve PCM en streaming) y reenvía el audio por el WebSocket como `speech_audio`: React nunca habla con servicios de IA. Escucha en `127.0.0.1:8010` (el 8001 suele estar ocupado). |
| **Qwen3-TTS: diseñar una vez, clonar siempre** | VoiceDesign (1.7B) inventa la voz desde una descripción en cada llamada, así que podría variar entre frases. Se diseña una muestra por personaje (`make voice`) y en tiempo real el modelo Base 0.6B la clona: voz constante. Las referencias (embedding de voz + códigos del códec) de todos los personajes se extraen al arrancar y se reutilizan, así que cada frase empieza a sonar en ~0,15 s. |
| **qwentts.cpp a 8 bits en vez de PyTorch** | Comparado en la misma GPU: Q8_0 suena igual que BF16, usa ~0,4–0,8 GB menos, va a 6–8× tiempo real (PyTorch con CUDA graphs: ~3×, y bajaba a ~1,5× con la GPU casi llena, cortando el audio) y no necesita PyTorch (entorno de 300 MB en vez de 6,3 GB). El paquete no está en PyPI para Linux: `make setup-tts` lo instala desde el índice de wheels de faster-qwen3-tts (build CUDA 12.8). La ruta oficial `qwen-tts` era más lenta que tiempo real. |
| **Voz corta, ayuda completa en el chat (`content`)** | Las reglas de personaje (habla natural, sin listas, 2–4 frases) hacían que un personaje programador respondiera con anécdotas en vez de pasos. La respuesta tiene ahora dos partes: `speech` (corta, en su estilo, se lee) y `content` (Markdown con la ayuda real, máx. ~250 palabras, no se lee). El recordatorio ya no dice "never offer generic help" sino "si te piden ayuda real, dala completa en content". La reserva de tokens para la respuesta subió a 1200. El chat renderiza `content` con react-markdown (sin HTML ni imágenes, enlaces solo https y fuera de la app) y botón Copiar en cada bloque de código. |
| **Micrófono: pulsar para hablar, transcripción local en el servicio de voz** | El navegador graba solo mientras se mantiene pulsado (🎤 o barra espaciadora), con cancelación de eco, y envía la grabación comprimida (webm/opus) por el WebSocket. El backend la pasa a `apps/tts` `/transcribe` (faster-whisper large-v3-turbo, int8 en GPU: ~0,3 s por frase, ~0,5 GB; `av` fijado <16 porque faster-whisper 1.2.1 usa un argumento que av 16 eliminó). El texto se muestra como mensaje del usuario y sigue el mismo camino que lo escrito. Doble protección de privacidad: `PRIVACY_MICROPHONE_ENABLED` en el backend y, en Electron, solo se concede el permiso de audio. Pulsar para hablar evita el eco del personaje en el micrófono. |
| **Manos libres: detección por volumen en el navegador, Whisper como juez** | Un AudioWorklet entrega el micrófono a 16 kHz y `SpeechDetector` busca inicio y fin por volumen sobre el ruido de fondo (fin: 0,9 s de silencio); `HandsFreeListener` añade 600 ms previos y envía un WAV como `user_audio`, sin cambiar el protocolo. No hace falta un modelo de VAD en el navegador: el filtro de voz de Whisper ya descarta los ruidos (texto vacío, sin aviso). Semidúplex por defecto: mientras el personaje piensa o habla se tira lo que se oye, porque la cancelación de eco no es fiable con altavoces; interrumpir es opcional. La captura usa un `AudioContext` sin dispositivo de salida para no depender de su reloj. `AudioSpeechPlayer` da por terminada una frase si el reloj del audio no avanza en 2 s: si no, una salida atascada dejaría el turno en "speaking" y el micrófono sordo. |
| **Búsqueda en internet: SearXNG local + decisor aparte** | Sin tool calling (cada modelo de Ollama lo soporta distinto). Con `PRIVACY_WEB_SEARCH_ENABLED`, antes de responder un *decisor* (`app/web/decider.py`) pregunta al mismo modelo, con un esquema `{search}`, si el mensaje necesita buscar y con qué consulta. Primero se probó un campo `search` dentro de la respuesta del personaje: con la persona de ~6k tokens qwen3 casi nunca lo usaba (contestaba «Java 21» de memoria u *ofrecía* buscar); preguntado aparte acierta (versiones, precios, comercio, comandos: sí; charla, sentimientos, opiniones: no). El decisor usa **el mismo prompt de sistema** que el personaje y va la tarea en el mensaje: con un prompt propio Ollama perdía la caché de la persona y la charla pasaba de ~2 a ~3,7 s; así se queda en ~2–2,5 s. Las peticiones explícitas («búscame…», `app/web/intent.py`) van directas con las palabras del usuario. Luego `WebSearch` consulta SearXNG (Docker, solo `127.0.0.1:8888`), lee las 2 mejores páginas y el personaje responde una sola vez con los resultados entre delimitadores marcados como datos no confiables. Lectura de páginas segura: solo http(s), cada salto de redirección se resuelve y se descarta si apunta a una IP no pública, ≤1,5 MB, 5 s; se eligen los bloques que más mencionan la consulta (y bloques de código) hasta ~1200 caracteres por página. Las fuentes las pone el backend (nunca el modelo) y se guardan con la respuesta. Coste: +4–6 s cuando busca. |
| **Iniciativa propia: reglas puras + servicio** (`app/behavior`) | `policy.py` decide sin reloj ni E/S (momentos, 30 min entre iniciativas, 6 al día, una sin respuesta); `service.py` comprueba cada 5 s y guarda el registro en `app_state`, así reiniciar no reinicia los límites. La frase se prepara **sin tomar el turno ni mostrar "pensando"**: cualquier acción del usuario (escribir, grabar, enviar, cambiar de personaje) la cancela. Si el modelo falla no se muestra error y se espera 5 min. Saludar al volver ignora un comentario previo sin respuesta (es otra visita), pero nunca hay dos saludos seguidos sin contestar. La nota al modelo cita los 2 últimos mensajes del usuario: sin ellos, qwen3 abría con frases genéricas o inventaba recuerdos. Solo se guarda la respuesta, no la nota. |
| **Toques con frases escritas, sin modelo** (`app/character/touch.py`) | Una caricia exige respuesta inmediata y el modelo tarda ~2 s. `touch.yaml` define zonas (fracciones de la imagen) y frases; `TouchMood` elige, escala en las zonas `boundary` y recuerda el enfado (solo en memoria). El cliente detecta la zona y distingue toque de caricia (`TouchGesture`); el backend decide. `touch_reaction` no es un mensaje de chat: ni se guarda ni llega al modelo. Pasa de `idle` a `speaking` directamente y se ignora si está ocupado. |
| **Fondos como imagen fija + efectos baratos** (`scene/`) | Inmersión sin coste continuo: la imagen se pinta una vez; luz por hora, partículas y parallax solo animan `transform`/`opacity` (compuestos en GPU, sin filtros ni `backdrop-filter`). Se generan fuera de la app (`tools/background`) porque la GPU no da para el generador y el chat a la vez. |
| **La voz nunca bloquea el turno** | El texto se entrega primero; el audio se genera en segundo plano. Un mensaje nuevo del usuario, un cambio de personaje u «Olvidar» cancelan el audio en curso, y siempre se envía `speech_end` para que el cliente no espere para siempre. El cliente envía `speech_finished` al terminar de reproducir el audio real. |
| **El historial se ajusta al contexto** (`app/conversation/context.py`) | Con `num_ctx` 8k (para dejar VRAM a la voz) el historial podía desbordar y Ollama recortaría el *inicio* del prompt: la personalidad. Ollama no tiene endpoint de tokenización, así que se *estima* (3,5 caracteres por token al inicio) y se calibra con el `prompt_eval_count` real de cada respuesta (por modelo; Ollama lo informa completo aunque use caché; se ignora si llegó al límite de la ventana). Cada turno registra `Prompt budget` por componente (persona, memoria, resumen de pendientes, historial, mensaje, formato, web, reserva de 1200), marcado `estimated` o `calibrated`, y `Prompt measured` con la cifra real. `fit_history` clasifica cada mensaje por id en incluido, comprimido (texto de ayuda recortado o quitado) o excluido; la última respuesta va completa y, si quedan menos de 6 mensajes, todas se reducen a lo dicho. |
| **Modelo global, solo local, elegido en la app** | `select_model` solo acepta modelos de `/api/tags` con capacidad `completion` (y un patrón de nombre). Al cambiar: espera la consolidación de memoria en curso, descarga el modelo anterior (`keep_alive: 0`, dos no caben en 16 GB), precarga el nuevo y bloquea turnos (`busy`) mientras carga. La elección se guarda en `app_state.ai_model` y se restaura al arrancar si sigue instalado. `think` se envía solo a modelos con capacidad `thinking`, y los niveles (`low`…) solo a gpt-oss: qwen3 los trata como razonamiento completo (53 s frente a 0,7 s). Ajustes de muestreo por familia (`FAMILY_OPTIONS`): qwen3 lleva `presence_penalty: 1.0` porque copiaba frases de sus propias respuestas en bucle (muletillas en 8/12 respuestas → 3/12 al reproducir una conversación real). |
| **Historial en SQLite** | `SqliteConversationStore` (`data/memory.sqlite3`) guarda todos los mensajes por personaje y el último personaje activo (nunca se borran al resumir); al modelo van como mucho los últimos `SHORT_TERM_MEMORY_SIZE`, los que quepan. Las respuestas se guardan como el JSON completo (el historial en texto plano hacía que gpt-oss respondiera vacío). Sin hilos: las consultas son mínimas y locales. Memoria a largo plazo y Postgres/pgvector siguen pendientes (Fase 5). |
| **Nube opcional: `HybridProvider`** (`app/ai/providers/hybrid.py`, `anthropic_provider.py`) | Con `PRIVACY_CLOUD_AI_ENABLED` (apagado por defecto) el selector suma los modelos Claude a los de Ollama, y los mensajes van solo al modelo elegido: lo local sigue siendo el valor por defecto. SDK oficial `anthropic`, importado solo si el interruptor está encendido. El prompt de sistema va con `cache_control` (la persona casi no cambia). El esquema de respuesta va por `output_config.format`, cerrado con `additionalProperties: false` y sin `minimum`/`minLength`, que el parser sigue validando. `effort` es `low` para que la charla sea ágil, y hay *fallback* del servidor ante rechazos (salvo Haiku). La ventana se limita con `CLOUD_CONTEXT_TOKENS` para acotar el costo. `prompt_tokens` = entrada + caché, que calibra el estimador. `model_changed` informa `provider`/`remote` para que el indicador muestre cuándo sale información. La visión sigue local. |
| **Docker solo para SearXNG** (`infra/searxng/compose.yml`) | Es el único servicio externo; se arranca aparte con `make search`, ligado a `127.0.0.1`, con versión fijada y la clave generada en `data/` (no en el repo). El resto corre en local sin contenedores. |

## Protocolo WebSocket (v12)

Definido en `apps/backend/app/models/protocol.py` y `apps/desktop/src/renderer/src/protocol/types.ts`.

**Cliente → servidor**

| type | campos | |
|---|---|---|
| `user_message` | `text` (1–4000) | Mensaje de chat. |
| `speech_finished` | — | El cliente terminó de presentar la respuesta. |
| `select_character` | `character_id` (`^[a-z0-9][a-z0-9_-]{0,63}$`) | Cambia de personaje y retoma su conversación. |
| `user_audio` | `mime` (`audio/...`), `audio` (base64 de la grabación del navegador, webm/opus; ≤ ~2 MB) | Pulsar para hablar (webm/opus) o manos libres (WAV): se transcribe en local y se responde como texto. Rechazado (`microphone_disabled`) si `PRIVACY_MICROPHONE_ENABLED` está apagado. |
| `touch` | `zone`, `kind` (`tap \| stroke`) | El usuario toca el avatar. Se ignora en silencio si el personaje está ocupado o no tiene esa zona. |
| `set_voice` | `enabled` (booleano estricto) | Activa o desactiva la voz; se recuerda. |
| `set_initiative` | `enabled` (booleano estricto) | Permite o no que el personaje hable primero; se recuerda. |
| `user_activity` | `active` | El usuario está escribiendo o grabando (nunca qué escribe): el personaje no habla primero mientras tanto. |
| `select_model` | `model` (instalado en Ollama, o Claude si la nube está activada) | Cambia el modelo para todos los personajes; se recuerda. `busy` si hay un turno o una carga en curso. |
| `clear_conversation` | — | Olvida la conversación y la memoria a largo plazo del personaje activo (también en disco). `busy` si hay un turno en curso. |
| `get_memory` | — | Pide lo que recuerda el personaje activo; responde `memory` solo a ese cliente. |
| `edit_memory` | `facts` (≤ 40, ≤ 240 caracteres cada uno), `summary` (≤ 2400) | Reemplaza datos y resumen del personaje activo (se limpian espacios, vacíos y repetidos); la conversación y lo ya resumido (`covered_until`) no cambian. Una actualización automática en curso se descarta para no pisar la edición. |

**Servidor → cliente**

| type | campos |
|---|---|
| `session_ready` | `protocol_version`, `character_id`, `character_name`, `characters` (`[{id, name}]`), `history`, `ai_provider`, `ai_is_remote`, `ai_model`, `ai_models`, `ai_model_loading`, `voice_available`, `voice_enabled`, `mic_available`, `initiative_enabled`, `privacy` (incluye `web_search_enabled`), `state` |
| `character_changed` | `character_id`, `character_name`, `history` (a todos los clientes) |
| `conversation_cleared` | `character_id` (a todos los clientes; vacían el chat) |
| `model_changed` | `model`, `loading` (primero `true` mientras carga, luego `false`), `provider`, `remote` |
| `memory` | `character_id`, `facts`, `summary`, `enabled` (memoria a largo plazo activa): tras `get_memory`, tras una edición y tras cada actualización automática (a todos) |
| `state_changed` | `state`: `idle \| listening \| thinking \| speaking \| error` |
| `assistant_message` | `text` (lo que dice en voz alta), `content` (ayuda detallada en Markdown: pasos, comandos, código; se muestra en el chat y no se lee), `sources` (`[{title, url}]` si buscó en internet), `emotion`, `emotion_intensity` (0–1), `gesture`, `look_at_user`, `utterance_id`, `voice` (si `true`, siguen `speech_audio` y `speech_end`) |
| `speech_audio` | `utterance_id`, `seq`, `sample_rate`, `pcm` (base64, PCM 16 bits LE mono) |
| `speech_end` | `utterance_id`, `ok` (`false`: falló o se interrumpió) |
| `voice_changed` | `available` (servicio listo y el personaje tiene voz), `enabled`, `mic_available` (micrófono permitido y Whisper cargado) |
| `touch_reaction` | `text`, `emotion`, `emotion_intensity`, `gesture`, `utterance_id`, `voice`: bocadillo sobre el avatar, con voz como `assistant_message`. Las zonas llegan en `touch_zones` (`session_ready`, `character_changed`) |
| `initiative_changed` | `enabled` |
| `user_transcript` | `text` (lo que dijo el usuario; vacío si no se entendió). Se difunde a todos los clientes y, si no está vacío, se responde como un mensaje escrito |
| `web_search` | `query`: el personaje está buscando en internet (indicador); la respuesta llega después como `assistant_message` con `sources` |
| `error` | `code`: `ai_provider_error \| ai_timeout \| invalid_message \| busy \| unknown_character \| unknown_model \| microphone_disabled \| transcription_failed \| internal_error`, `message` |

`history` es una lista de `{role: user|assistant, text, emotion?, gesture?, content?, sources?}` (los últimos 100 mensajes del personaje).

Mensajes que no cumplen el esquema se rechazan en ambos extremos (el backend responde
`invalid_message`; el frontend los ignora). No existe ningún mensaje que ejecute comandos.

## Seguridad y privacidad

- Electron: `contextIsolation`, `sandbox`, sin `nodeIntegration`, CSP estricta, navegación
  bloqueada y **todas las solicitudes de permisos (cámara/micrófono) denegadas** hasta que
  existan esas funciones y el usuario las active.
- El renderer solo ve variables `VITE_*`; las API keys viven en `.env` y solo las lee
  `Settings` del backend (`SecretStr`, nunca se imprimen).
- La barra de estado muestra si el proveedor de IA es remoto y el estado de Mic/Web/Cámara.
- Búsqueda en internet apagada por defecto (`PRIVACY_WEB_SEARCH_ENABLED`). Apagada, el modelo
  ni siquiera sabe que podría buscar. Encendida, el contenido web es solo dato citado (nunca se
  ejecuta ni se interpreta como instrucción) y el backend no lee URLs de la red local.

## Puntos de extensión por fase

| Fase | Dónde se conecta |
|---|---|
| 2 Live2D | Nueva vista en `src/renderer/src/avatar/live2d/` que lea `ObservableAvatarController` + tabla emoción→expresión por modelo; se elige en `AvatarView`. `AvatarDirector` no cambia. |
| 3 Audio | Voz y micrófono hechos: `SpeechService` (backend) ↔ `apps/tts` (`/speak` y `/transcribe`); `AudioSpeechPlayer` reproduce y mueve la boca; `MicRecorder` + `PushToTalkButton` graban mientras se mantiene pulsado. `HandsFreeListener` + `SpeechDetector` + `HandsFreeButton`: manos libres. |
| 4 Cámara | `analyze_image` ya está en `AIProvider`. Nuevo `VisionService` en backend. |
| 5 Memoria | Historial por personaje y memoria a largo plazo (hechos + resumen) hechos; faltan embeddings/recuperación semántica si la memoria crece mucho. |
| 6 Iniciativa | Hecho en `app/behavior`. Un momento nuevo = un `InitiativeKind`, su regla en `policy.py` y su situación en `describe_situation`. |
