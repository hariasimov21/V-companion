# Virtual Companion 

Aplicación de escritorio con un personaje anime interactivo: mezcla de VTuber, asistente de
IA y personaje persistente. Diseñada de forma modular para crecer por fases: chat → avatar
Live2D → voz → cámara → memoria → comportamiento autónomo.

## Arquitectura

```
Electron / React  ──WebSocket (JSON tipado)──►  FastAPI
  avatar (AvatarController)                       ├── ConversationService
  chat + estado                                   ├── AIProvider (mock | openai | ollama)
                                                  ├── CharacterRegistry (characters/<id>/)
                                                  └── CharacterStateStore (máquina de estados)
```

- **El backend es el cerebro**: orquesta IA, personalidad, estado y (en el futuro) memoria,
  visión y eventos. Es la única fuente de verdad del estado del personaje.
- **El frontend es el cuerpo**: muestra el avatar, el chat y el estado. Nunca llama a una IA.
- Detalles, diagramas y decisiones: [docs/architecture.md](docs/architecture.md).
- Consumo de recursos y requisitos mínimos: [docs/rendimiento.md](docs/rendimiento.md).

```
.
├── apps/
│   ├── backend/              FastAPI (Python 3.12)
│   │   ├── app/
│   │   │   ├── ai/           AIProvider, proveedores, parser de respuestas
│   │   │   ├── api/          WebSocket + ConnectionManager
│   │   │   ├── character/    config YAML, CharacterService, CharacterStateStore
│   │   │   ├── config/       Settings (pydantic-settings)
│   │   │   ├── conversation/ ConversationService (un turno de chat)
│   │   │   ├── core/         errores y logging
│   │   │   ├── memory/       conversaciones por personaje (SQLite)
│   │   │   ├── models/       protocolo, emociones/gestos, estados
│   │   │   ├── container.py  composition root
│   │   │   └── main.py
│   │   └── tests/
│   └── desktop/              Electron + React + Vite + TypeScript
│       └── src/
│           ├── main/         proceso principal Electron
│           ├── preload/      puente mínimo (contextIsolation)
│           └── renderer/src/
│               ├── avatar/   AvatarController, AvatarDirector, sprites, placeholder SVG
│               ├── components/
│               ├── config/   AppConfig
│               ├── protocol/ tipos + validación del protocolo
│               ├── session/  hook que conecta todo
│               ├── speech/   SpeechOutput (texto hoy, TTS en Fase 3)
│               ├── state/    reducer de UI
│               └── websocket/ BackendClient con reconexión
├── characters/<id>/          un personaje por carpeta: personalidad y avatar
│   ├── character.yaml        nombre, idioma, rasgos
│   ├── prompt.md             personalidad completa (system prompt)
│   ├── avatar.yaml           cómo generar su avatar de sprites
│   └── art/                  imágenes fuente (gitignored)
├── shared/protocol-fixtures/ ejemplos de mensajes validados por ambos test suites
├── docs/architecture.md
├── docs/rendimiento.md       consumo medido y requisitos mínimos
├── .env.example
└── Makefile
```

¿Por qué esta estructura en lugar de la propuesta original? Es prácticamente la misma, con
tres cambios: `conversation/` separa la orquestación del turno de la capa WebSocket;
`shared/protocol-fixtures/` mantiene sincronizados los contratos TS/Python sin generar código;
y las carpetas `audio/`, `vision/`, `events/`, `behavior/` se crearán en su fase, para no
dejar módulos vacíos.

## Requisitos

- Python **3.12+**
- Node.js **22+** y npm
- Linux, macOS, Windows o WSL2 con WSLg (para mostrar la ventana de Electron)

## Instalación

```bash
cp .env.example .env     # ajusta si hace falta; por defecto usa el proveedor mock
make setup               # crea apps/backend/.venv e instala dependencias npm
```

Sin `make`:

```bash
cd apps/backend && python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cd apps/desktop && npm install
```

> npm 11 bloquea scripts de instalación por defecto. `esbuild` ya está aprobado en
> `apps/desktop/package.json` (`allowScripts`). Electron descarga su binario la primera vez
> que se ejecuta.

## Variables de entorno

Todas en `.env` en la raíz (ver `.env.example`). El backend las lee solo a través de
`Settings`; el frontend solo ve las que empiezan por `VITE_`.

| Variable | Default | Descripción |
|---|---|---|
| `AI_PROVIDER` | `mock` | `mock`, `ollama` o `openai` (stub) |
| `AI_TIMEOUT_SECONDS` | `30` | Timeout de cada petición a la IA |
| `OPENAI_API_KEY` | — | Requerida si `AI_PROVIDER=openai` |
| `OPENAI_MODEL` | `gpt-4o-mini` | |
| `OLLAMA_URL` | `http://localhost:11434` | |
| `OLLAMA_MODEL` | — | Requerido si `AI_PROVIDER=ollama` (p. ej. `gpt-oss:latest`). Modelo inicial: el que elijas en la app lo sustituye y se recuerda |
| `OLLAMA_THINK` | vacío | Razonamiento en modelos "thinking": `low`, `medium`, `high`, `true`, `false`. Los niveles solo los entiende gpt-oss; en otros (qwen3) significan "sin razonar" |
| `OLLAMA_KEEP_ALIVE` | `30m` | Tiempo que el modelo queda en VRAM tras cada mensaje |
| `OLLAMA_NUM_CTX` | `16384` | Ventana de contexto en tokens. Las personalidades ocupan ~5–6k. Con voz en una GPU de 16 GB: `8192` (y `SHORT_TERM_MEMORY_SIZE=30`). Si el historial no cabe, el backend descarta los mensajes más antiguos |
| `BACKEND_HOST` / `BACKEND_PORT` | `127.0.0.1` / `8000` | |
| `LOG_LEVEL` | `INFO` | `DEBUG` muestra transiciones de estado |
| `CHARACTERS_DIR` | `characters` | Carpeta de personajes, relativa a la raíz del repo |
| `DEFAULT_CHARACTER` | `akari` | Personaje con el que arranca la app (nombre de su carpeta) |
| `SHORT_TERM_MEMORY_SIZE` | `30` | Máximo de mensajes recientes considerados en cada turno (van menos si no caben en `OLLAMA_NUM_CTX`) |
| `TTS_URL` | `http://127.0.0.1:8010` | Servicio de voz local (`make tts`). Sin él, solo texto |
| `VOICE_ENABLED` | `true` | Estado inicial del botón de voz; lo que elijas en la app se recuerda |
| `MEMORY_PERSIST` | `true` | Guarda las conversaciones en disco (`false` = solo en RAM) |
| `MEMORY_DB` | `data/memory.sqlite3` | Archivo SQLite de conversaciones (ignorado por git) |
| `LONG_TERM_MEMORY_ENABLED` | `true` | Memoria a largo plazo (datos tuyos + resumen) |
| `MEMORY_BATCH_MESSAGES` | `6` | Mínimo de mensajes que salieron (o están por salir) del prompt para actualizar esa memoria |
| `LONG_TERM_MEMORY_MAX_TOKENS` | `1000` | Tope de tokens de esa memoria en el prompt; baja sola si la ventana es justa. Por personaje: `memory: {max_tokens: N}` en `character.yaml` |
| `PRIVACY_MICROPHONE_ENABLED` | `false` | Permite hablarle por micrófono (pulsar para hablar). Apagado, el backend no transcribe nada |
| `PRIVACY_CAMERA_ENABLED` | `false` | |
| `PRIVACY_REMOTE_VISION_ENABLED` | `false` | |
| `PRIVACY_WEB_SEARCH_ENABLED` | `false` | Permite que el personaje busque en internet (ver *Búsqueda en internet*) |
| `SEARXNG_URL` | `http://127.0.0.1:8888` | Buscador local (`make search`) |
| `PRIVACY_CLOUD_AI_ENABLED` | `false` | Ofrece modelos Claude en el selector (ver *Modelos en la nube*) |
| `ANTHROPIC_API_KEY` | — | Clave de Claude; vacía = `ant auth login` o la variable de entorno |
| `ANTHROPIC_MODELS` | `claude-opus-5-6,claude-sonnet-5-6,claude-haiku-5-5` | Modelos Claude del selector |
| `ANTHROPIC_EFFORT` | `low` | Cuánto piensa: `low` (rápido y barato), `medium`, `high` |
| `CLOUD_CONTEXT_TOKENS` | `32768` | Tope de tokens por mensaje enviado a la nube (limita el costo) |
| `VITE_BACKEND_WS_URL` | `ws://127.0.0.1:8000/ws` | URL del backend para el frontend |
| `VITE_AVATAR_RENDERER` | `sprite` | `sprite` o `placeholder` (un personaje sin sprites usa el placeholder) |

## Arrancar todo (recomendado)

```bash
make dev              # voz (si está instalada) + backend + app, en una sola terminal
make dev NO_VOICE=1   # sin voz (libera ~3 GB de VRAM)
make dev WEB=1        # versión de navegador en vez de la ventana (recomendado en WSL)
make web              # solo la página, en http://127.0.0.1:5173
```

> **En WSL, usa la versión de navegador para oír la voz.** El sonido de la ventana de
> escritorio pasa por el canal de audio de WSLg (PulseAudio → RDP → Windows), que se
> entrecorta y llega a atascarse (comprobado: un clip de 9,5 s no terminaba de sonar). Un
> navegador de Windows reproduce la voz directamente. Abre **`http://127.0.0.1:5173`**: con
> la red "mirrored" de WSL, `localhost` puede quedarse colgado.

Cada línea lleva la etiqueta de su servicio (`[voz]`, `[backend]`, `[app]`) y **Ctrl+C
detiene los tres**. Si prefieres terminales separadas, siguen existiendo `make tts`,
`make backend` y `make desktop`.

## Cómo ejecutar el backend

```bash
make backend        # o: cd apps/backend && .venv/bin/python -m app.main
make backend-dev    # con autoreload
```

Comprobación: `curl http://127.0.0.1:8000/health` → `{"status":"ok"}`.

## Voz (opcional)

Cada personaje habla con su propia voz, generada en tu PC con **Qwen3-TTS** (clonando una
muestra de voz del personaje), cuantizado a 8 bits y ejecutado con **qwentts.cpp** (GGML +
CUDA, sin PyTorch). El audio se envía por partes mientras se genera: empieza a sonar ~0,2 s
después del texto, y la boca del avatar sigue el volumen real de la voz.

```bash
make setup-tts                # una vez: entorno propio (~300 MB; descarga ~1 GB de modelos)
make tts                      # servicio en 127.0.0.1:8010; listo en ~7 s
```

- Requiere GPU NVIDIA con drivers para CUDA 12.8+: el servicio usa ~3 GB de VRAM. Con 16 GB y un modelo de chat
  grande, usa `OLLAMA_NUM_CTX=8192` (ver [docs/rendimiento.md](docs/rendimiento.md)).
- El orden de arranque da igual: el backend detecta el servicio cuando está listo. Si no
  está, la app funciona solo con texto.
- Botón **Voz ON/OFF** en la barra de estado (se recuerda). Escribir mientras habla la
  interrumpe.

**Voz de cada personaje** (`characters/<id>/`, ignorado por git):

| Archivo | Qué es |
|---|---|
| `voice.yaml` | Descripción de la voz (en inglés) y una frase de muestra |
| `voice.wav` + `voice.txt` | La muestra que se clona y su transcripción exacta |
| `voice-candidates/` | Candidatas generadas por `make voice` |

```bash
make voice CHARACTER=mimi            # diseña 3 candidatas desde voice.yaml (~35 s)
make voice CHARACTER=mimi PICK=2     # usar la candidata 2; luego reinicia make tts
```

Si la GPU va justa al diseñar, detén antes `make tts` o libera el modelo de chat (`ollama stop <modelo>`).

### Hablarle por micrófono (pulsar para hablar)

1. Pon `PRIVACY_MICROPHONE_ENABLED=true` en tu `.env` y reinicia (`make dev WEB=1`).
2. Cuando el servicio de voz esté listo aparece el botón **🎤** junto a *Enviar*.
3. **Mantenlo pulsado** (o mantén la **barra espaciadora** cuando no estés escribiendo),
   habla y **suelta**. La primera vez el navegador pide permiso para el micrófono.

Lo que dices se transcribe **en tu PC** con Whisper (large-v3-turbo en la GPU, ~0,3 s por
frase, ~0,5 GB de VRAM), aparece en el chat como tu mensaje y el personaje responde. El
micrófono solo está abierto mientras mantienes pulsado (indicador **Mic ON**), el audio no se
guarda y hablar mientras el personaje habla lo interrumpe. Si Whisper no entendió nada, la
app te lo dice y no se envía nada. Para usar la CPU en vez de la GPU: `STT_DEVICE=cpu` al
lanzar el servicio de voz (más lento, ver [docs/rendimiento.md](docs/rendimiento.md)).

#### Manos libres

Pulsa **👂** (junto a 🎤) y habla sin mantener nada pulsado: la frase se envía sola tras
~0,9 s de silencio. El botón dice qué está haciendo (*Escuchando*, *Te oigo…*, *En pausa*) y
se vuelve a pulsar para cerrar el micrófono.

- Está **apagado cada vez que abres la página**: el micrófono nunca se abre solo. Mientras
  está encendido verás **Mic ON**.
- El navegador solo detecta cuándo hay voz; el audio sale hacia tu propio backend cuando hay
  una frase, y un ruido sin palabras se descarta sin responder.
- Mientras el personaje piensa o habla **no escucha**, para no contestarse a sí mismo. Con
  auriculares puedes activar **🎧 Audio → Interrumpirle hablando en manos libres**.
- Responde a cualquiera que hable cerca (o a la tele): no distingue voces.

## Búsqueda en internet (opcional)

El personaje puede buscar en internet para dar respuestas actuales y exactas (comandos,
paquetes, versiones, noticias). Usa **SearXNG**, un metabuscador que corre en Docker en tu
PC: sin cuentas ni claves, y solo escucha en `127.0.0.1`.

1. `make search` (la primera vez descarga la imagen y genera una clave en `data/`).
2. Pon `PRIVACY_WEB_SEARCH_ENABLED=true` en tu `.env` y reinicia (`make dev WEB=1`).

Busca **cuando se lo pides** ("búscame…", "busca en internet…", "investiga…") o cuando la
pregunta lo necesita (versiones, precios, noticias, comandos exactos…): antes de responder, el
mismo modelo decide si hace falta buscar (~0,3 s). Mientras busca, el chat muestra «🔎 Buscando en internet» y el
indicador **Web ON**; las fuentes aparecen como enlaces bajo la respuesta. Tus consultas sí
salen a internet (a Google, Bing, DuckDuckGo… a través de SearXNG), pero solo cuando busca.

Seguridad: el texto de las páginas se trata como datos, nunca como instrucciones, y nada de
lo que traen se ejecuta. El backend solo lee páginas públicas: nunca direcciones de tu PC ni
de tu red local (ni siquiera tras una redirección). Para pararlo: `make search-stop`.

## Modelos en la nube (opcional)

Todo funciona en local por defecto. Si quieres comparar con Claude, puedes sumar sus modelos
al selector de modelos, junto a los de Ollama:

1. Consigue acceso: `ant auth login` (inicio de sesión en el navegador con tu cuenta de
   Claude Console) o una clave de API de https://platform.claude.com en `ANTHROPIC_API_KEY`
   de tu `.env` (nunca en el código).
2. Pon `PRIVACY_CLOUD_AI_ENABLED=true` en tu `.env` y reinicia (`make dev WEB=1`).
3. Elige un modelo `claude-…` en el selector. El indicador pasa a **AI: anthropic (remote)**.

Mientras un modelo Claude está elegido, **la conversación, el prompt del personaje y sus
recuerdos se envían a Anthropic**, y cada mensaje se cobra por tokens. Eso incluye las
actualizaciones de memoria y los mensajes por iniciativa propia. El prompt del personaje se
guarda en la caché de Anthropic para abaratar los mensajes siguientes. Al volver a un modelo
local no se envía nada más. Al elegir Claude, el modelo local se descarga de la GPU. Si Claude
rechaza un mensaje, Anthropic lo reintenta con otro modelo suyo (*fallback*), y si también lo
rechaza, ves un error. La visión de imágenes siempre se queda en local.

## Tocar al personaje

Como en los juegos gacha: un **toque corto** o **mantener pulsado / acariciar** una zona del
avatar hace reaccionar al personaje al instante, con su cara, un gesto, un bocadillo y su voz.
No pasa por el modelo de IA ni se guarda en la conversación.

Se define en `characters/<id>/touch.yaml` (opcional; sin él, el personaje no reacciona):

```yaml
zones:
  - id: head
    areas: [{ x: 0.32, y: 0.11, width: 0.22, height: 0.07 }] # fracciones de la imagen
    calms: true # acariciar aquí la contenta si está enfadada
    tap: [{ text: "¿Sí?", emotion: curious, gesture: nod }]
    stroke: [{ text: "Qué agradable...", emotion: happy }]
  - id: skirt
    areas: [{ x: 0.14, y: 0.43, width: 0.6, height: 0.13 }]
    boundary: true # límite: frases en orden y, tras la última, enfado de ~1 minuto
    tap:
      - { text: "¡Oye! Eso no se toca.", emotion: surprised }
      - { text: "¡Ya basta!", emotion: annoyed, gesture: shake_head }
upset: [{ text: "Estoy enfadada.", emotion: annoyed }]
forgive: [{ text: "Está bien, te perdono.", emotion: happy }]
```

Necesita avatar de sprites. Mientras el personaje piensa o habla, los toques se ignoran.

## Iniciativa propia (opcional)

Con el botón **💬 Iniciativa** de la barra superior (apagado al principio; se recuerda), el
personaje puede hablarte primero:

- **al volver:** abres la app y hace más de 4 h que no habláis;
- **tras un silencio** de 10 a 20 min (al azar) en una conversación reciente;
- **de madrugada** (de 1:00 a 5:00), si habéis hablado en la última hora.

Límites: al menos 30 min entre una vez y otra, 6 al día, una sola vez por noche, y si no le
contestas se calla hasta que le hables (la única excepción es saludarte cuando vuelves). Nunca
habla mientras escribes, grabas o esperas una respuesta, ni busca en internet por su cuenta.
Usa la voz si está activada; justo al abrir la página el navegador puede bloquear el sonido
hasta tu primer clic, y entonces el saludo queda solo como texto.

En `character.yaml`, cada personaje puede no tomar la iniciativa nunca o hacerlo menos a
menudo (el intervalo solo puede alargar los 30 min):

```yaml
proactivity:
  enabled: true
  minimum_interval_seconds: 3600
```

## Cómo ejecutar el frontend

En otra terminal, con el backend corriendo:

```bash
make desktop        # o: cd apps/desktop && npm run dev
```

Se abre la ventana de Electron. Si el backend no está activo, la UI muestra **Offline** y
reintenta la conexión automáticamente con backoff exponencial.

> **WSL**: la app desactiva la aceleración gráfica de la ventana (con ella, maximizar la
> ventana la colgaba y dejaba WSLg sin poder mostrar ventanas hasta `wsl --shutdown`). La IA y
> la voz siguen usando la GPU en sus propios procesos. Para volver a activarla:
> `MALFOID_GPU=1 make desktop`. Si WSLg queda roto (la app aparece en la barra de tareas pero
> no se ve), usa la versión de navegador: `make dev WEB=1` y `http://127.0.0.1:5173`.

> **VS Code**: su terminal integrada exporta `ELECTRON_RUN_AS_NODE=1`, lo que rompe Electron.
> `npm run dev` / `npm run preview` ya lo eliminan (`scripts/electron-vite.mjs`). Si lanzas
> `electron` a mano, usa `env -u ELECTRON_RUN_AS_NODE`.

### Usar un modelo local con Ollama (recomendado)

Con [Ollama](https://ollama.com) instalado y corriendo:

```env
AI_PROVIDER=ollama
OLLAMA_MODEL=gpt-oss:latest
OLLAMA_THINK=low
```

Al arrancar, el backend precarga el modelo en segundo plano (`[AI] Model loaded`); la
primera carga tarda unos segundos (~20 s para gpt-oss en una RTX 5080) y después cada
respuesta toma ~1 s. Se usan *structured outputs* de Ollama: el esquema JSON de la
respuesta se envía en cada petición, así que el modelo siempre devuelve `speech`,
`emotion`, `gesture`, etc.

**Cambiar de modelo desde la app.** La barra de estado tiene un selector con los modelos de
chat instalados en Ollama (solo locales; los de embeddings se ocultan). El modelo es el mismo
para todos los personajes y la elección se guarda para el próximo arranque. Al cambiar, el
backend saca el modelo anterior de la GPU y carga el nuevo; mientras tanto la app muestra
*Cargando modelo…* y no deja enviar mensajes (10–30 s). Conversaciones y memoria no se
pierden: son texto en `data/memory.sqlite3` y el nuevo modelo las lee en su siguiente turno.
Para añadir modelos: `ollama pull <modelo>` y reconecta la app.

Comparativa en una RTX 5080 (16 GB) con los 5 personajes (2 preguntas cada uno):

| Modelo | VRAM | Latencia | Comentario |
|---|---|---|---|
| `gpt-oss:latest` (think `low`) | 12,7 GB | 2–4 s | Recomendado: el más marcado en personalidad y respuestas de 35–65 palabras. |
| `qwen3:14b` (sin razonar) | 11,7 GB | 2–6 s | Muy cerca: buen personaje, algo más contenido. Con razonamiento tarda ~50 s. Tiende a repetir muletillas de su propio historial (la app le aplica `presence_penalty` 1.0, que lo reduce sin eliminarlo). |
| `mistral-nemo:latest` | 9,6 GB | 1–7 s | En personaje pero más breve (12–57 palabras) y más suave (Mimi pierde sarcasmo). |
| `qwen2.5-coder:14b` | ~9 GB | ~1 s | JSON correcto pero respuestas planas (modelo para código). |
| `glm-4.7-flash` | 19 GB | >5 min | No cabe en 16 GB de VRAM. |

Errores típicos que verás en la UI: Ollama apagado (`Cannot reach Ollama…`) o modelo no
descargado (`…Run: ollama pull <modelo>`).

### Probar el mock

El `MockAIProvider` responde `"Hola, estoy funcionando."` (happy + nod). Algunas palabras
clave permiten ver otras emociones: `triste`, `sorpresa`, `enoja`, `piensa`, `sueño`,
`vergüenza`, `chiste`, `pregunta`, `hola`. Escribe exactamente `/error` para simular un fallo
de la IA y ver el manejo de errores.

## Personajes

Cada carpeta de `characters/` es un personaje; la app los lista en un selector bajo el
avatar. Cuando le pides ayuda concreta (cómo hacer algo, comandos, código), el personaje lo
dice brevemente en voz y muestra la explicación completa en el chat, con bloques de código y
un botón **Copiar**. **Cada personaje tiene su propia conversación**: al cambiar, el nuevo personaje
retoma la suya donde la dejaste y nunca ve la de los demás. Las conversaciones y el
último personaje elegido se guardan en `data/memory.sqlite3`, así que sobreviven a
reinicios.

**Memoria a largo plazo.** Al modelo le llegan los mensajes recientes que caben en la
ventana de contexto (como mucho `SHORT_TERM_MEMORY_SIZE`). Lo que el próximo turno ya no va a
poder enviar se resume antes de que salga: el backend pide al modelo (en segundo plano, sin
hacerte esperar) que actualice la memoria del personaje, una lista de datos tuyos que vale la
pena recordar (nombre, mascotas, trabajo, planes…) y un resumen de lo hablado. Mientras esa
actualización no llega, las últimas líneas que quedaron fuera van resumidas en el prompt, así
que no hay un hueco entre lo que ve y lo que recuerda. La memoria va en cada turno junto a la
personalidad, con un tamaño que se adapta a la ventana y al largo de la personalidad. Si una
actualización falla no se pierde nada: esos mensajes quedan pendientes y se reintenta más
tarde. Cada personaje tiene la suya.

El botón **🧠 Lo que recuerda de ti** (bajo el selector) abre un panel con lo que el
personaje activo sabe de ti: los datos (los primeros pesan más; si falta espacio, solo se
usan esos) y el resumen de lo hablado. Puedes corregir un dato, borrarlo, subirlo o añadir
otro, editar el resumen u **olvidar todo lo que recuerda** sin borrar la conversación. Si
editas mientras se está actualizando su memoria en segundo plano, gana tu versión: esa
actualización se descarta y sus mensajes se vuelven a resumir encima de lo que corregiste.
El panel se refresca solo cuando la memoria se actualiza.

El botón **Olvidar conversación** (bajo el selector, pide confirmación) borra
la del personaje activo y su memoria a largo plazo; para borrar todas, cierra el backend y elimina ese archivo.

`characters/` es **personal y está ignorada por git** (personalidades e imágenes no se
suben). En un clon nuevo hay que crear al menos un personaje (ver abajo) y apuntar
`DEFAULT_CHARACTER` a él; si no, el backend no arranca. Un personaje genérico de ejemplo
llegará más adelante.

Avatar según lo que tenga cada personaje: sprites por capas (expresiones, parpadeo, boca),
imagen fija (respira, hace gestos y se mueve al hablar) o placeholder SVG si no tiene imagen.

### Añadir un personaje

1. Crea `characters/<id>/` (`id` en minúsculas: letras, números, `-`, `_`).
2. `character.yaml`:
   ```yaml
   character:
     name: Nombre
     language: es
     prompt_file: prompt.md   # opcional: personalidad completa en Markdown
     description: Una línea.  # esencia del personaje (se repite en cada turno)
     reply_length: medium     # short | medium | long (por defecto medium)
   personality: { affectionate: 0.5, sarcasm: 0.2 }  # 0..1
   ```
   Si hay `prompt_file`, ese texto es la personalidad. El backend añade al final el
   contexto de la app (cámara y micrófono apagados, sin acciones entre asteriscos) y el
   formato JSON de respuesta. Además, en cada turno manda justo después de tu mensaje un
   recordatorio corto (nombre, `description`, mantenerse en personaje, longitud) para que
   la personalidad no se diluya en conversaciones largas; no se guarda en el historial.
3. Avatar (opcional): pon la imagen en `characters/<id>/art/base.png`, crea
   `characters/<id>/avatar.yaml` con `base: base` y ejecuta `make avatar CHARACTER=<id>`.
4. Reinicia backend y frontend.

## Avatar

La app tiene dos renderers detrás de la misma interfaz `AvatarController`. El set de
sprites de cada personaje se llama igual que su carpeta.

- **Sprites**:
  - *static*: una sola imagen. Respira, hace gestos y se mueve mientras habla.
  - *layered*: cuerpo + ojos + boca por capas. Parpadea, cambia de expresión según la
    emoción y abre la boca al hablar.
- **Placeholder SVG**: para personajes sin sprites (o un clon nuevo del repo).

### Generar los sprites

`characters/<id>/avatar.yaml` describe el avatar; las imágenes van en
`characters/<id>/art/`.

- **Modo static**: basta con `base: base` (lee `art/base.png`). La herramienta quita el
  fondo, recorta al personaje y reduce el tamaño. Las imágenes con transparencia se
  aplanan sobre blanco antes de quitar el fondo. Para arte muy alto (cuerpo entero),
  `max_aspect: 2.0` recorta por abajo.
- **Encuadre** (cualquier modo): `visible_height: 0.68` muestra solo la parte de arriba de la
  figura (aquí, hasta los muslos), con un difuminado abajo. La imagen no se recorta: las capas
  de la cara y las zonas de toque siguen en su sitio.
- **Modo layered** (ver `characters/akari/avatar.yaml`): además `blink`, `mouth_open`,
  `expressions` y `regions`. Todas las imágenes deben tener el mismo tamaño y pose; solo
  cambia la cara. Genéralas con *inpainting* sobre la imagen base (máscara solo en la
  cara). La herramienta rechaza imágenes que cambien fuera de la cara.

```bash
make setup-avatar-tool        # una vez (instala rembg en tools/avatar/.venv)
make avatar                   # todos los personajes
make avatar CHARACTER=<id>    # solo uno
```

Los resultados van a `apps/desktop/src/renderer/src/avatar/sprite/assets/<id>/` y se
empaquetan con la app.

> Las imágenes fuente y los assets generados están en `.gitignore`: son arte personal y
> pueden incluir propiedad intelectual de terceros. No se suben al repositorio público.

## Fondos

Cada personaje puede tener un fondo que cubre toda la ventana, sin deformarse, a cualquier
tamaño. Encima se dibuja una luz según la hora real (amanecer, día, atardecer, noche) y, con
**✨ Efectos** encendido, partículas ligeras y un leve movimiento al mover el ratón. Sin fondo,
la app se ve con el tema liso de siempre.

`characters/<id>/background.yaml` describe el lugar:

```yaml
prompt: >-          # etiquetas en inglés (estilo Animagine); sin personas
  indoors, gothic library, candles, full moon, night, detailed background
focus: { x: 0.35, y: 0.5 }  # punto de la imagen (0..1) que se mantiene a la vista
ambience: magic     # none | motes | magic | rain | glow
```

Las imágenes se generan en local con Animagine XL 4.0 (SDXL, ~7 GB de VRAM: **cierra la app
antes**, para que Ollama y la voz liberen la GPU). Unos 16 s por imagen en una RTX 5080.

```bash
make setup-background-tool              # una vez (~3 GB de entorno; el modelo baja al usarlo, 6,5 GB)
make background CHARACTER=<id>          # 4 candidatas en characters/<id>/background-candidates/
make background CHARACTER=<id> PICK=2   # usa la 2 (copia a characters/<id>/background.png)
make background EXPORT=1                # reexporta tras cambiar focus o ambience
```

Los resultados van a `apps/desktop/src/renderer/src/scene/assets/<id>/` (WebP de ~150 KB +
`scene.json`). Como los sprites, están en `.gitignore`.

## Tests, linters y build

```bash
make test     # pytest + vitest
make lint     # ruff + mypy --strict + eslint + tsc
make build    # build de producción de Electron (apps/desktop/out)
make check    # todo lo anterior
```

## Estado de implementación

**Fases 0 y 1 completadas**, con IA local real vía Ollama. **Fase 2 en curso:** avatar de
sprites y varios personajes listos; Live2D pendiente. **Fase 3 completada:** voz de
los personajes, micrófono y manos libres.

- [x] Electron + React + Vite + TypeScript estricto
- [x] FastAPI + WebSocket con protocolo tipado (Pydantic ↔ TypeScript) y fixtures compartidas
- [x] `AIProvider` + `MockAIProvider`; selección por `.env`
- [x] `OllamaProvider` (modelos locales): structured outputs, historial de conversación, precarga del modelo, reintento ante respuestas vacías, errores claros
- [x] Panel «Lo que recuerda de ti»: ver y corregir la memoria a largo plazo
- [x] Claude en la nube opcional (`PRIVACY_CLOUD_AI_ENABLED`, apagado por defecto), elegible en el selector de modelos
- [ ] `OpenAIProvider` (stub por ahora)
- [x] Respuestas estructuradas validadas con valores seguros por defecto
- [x] `CharacterService`: system prompt generado desde `character.yaml`
- [x] Máquina de estados `idle → thinking → speaking → idle` / `error`, con el backend como fuente de verdad
- [x] Avatar placeholder SVG tras la interfaz `AvatarController` (expresiones, gestos, parpadeo, boca al hablar)
- [x] Avatar de sprites: capas de ojos/boca, parpadeo, boca al hablar, transiciones, gestos y respiración
- [x] Herramienta `tools/avatar/prepare_sprites.py`: modos static y layered, validación de alineación, quitado de fondo y exportación
- [x] Varios personajes (`characters/<id>/`), personalidad completa en `prompt.md` y selector en la app
- [ ] Live2D
- [x] Voz por personaje (Qwen3-TTS local, clonación de una voz diseñada), audio en streaming, lip sync por volumen y botón Voz ON/OFF
- [x] Indicadores: estado, conexión, emoción, proveedor local/remoto, Mic OFF, Camera OFF
- [x] Reconexión WebSocket con backoff, errores de IA mostrados en la UI
- [x] Logging estructurado con etiquetas (`[AI]`, `[WS]`, `[STATE]`…)

## Roadmap

| Fase | Contenido | Estado |
|---|---|---|
| 0 | Análisis y estructura | ✅ |
| 1 | Chat de texto + avatar placeholder + mock | ✅ |
| 2 | Avatar real: sprites ✅, Live2D (expresiones y motions mapeadas por configuración) | 🚧 en curso |
| 3 | Voz del personaje (TTS) y lip sync ✅, micrófono (pulsar para hablar y manos libres) ✅ | ✅ |
| 4 | Cámara, captura de frames, visión | |
| 5 | Memoria persistente: historial por personaje en SQLite ✅, memoria a largo plazo (datos + resumen) ✅; embeddings y recuperación semántica | 🚧 |
| 6 | Iniciativa propia con límites | Hecho: al volver, tras un silencio y de madrugada |
