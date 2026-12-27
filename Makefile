BACKEND := apps/backend
DESKTOP := apps/desktop
TTS := apps/tts
PY := $(BACKEND)/.venv/bin
AVATAR_PY := tools/avatar/.venv/bin

.PHONY: dev web search search-stop setupsetup-backend setup-desktop setup-tts setup-avatar-tool setup-background-tool avatar background voice tts backend backend-dev desktop test lint build check

setup: setup-backend setup-desktop

setup-backend:
	cd $(BACKEND) && python3.12 -m venv .venv && .venv/bin/pip install -e ".[dev]"

setup-desktop:
	cd $(DESKTOP) && npm install

# Optional: the character's spoken voice (NVIDIA GPU with CUDA 12.8+ drivers; ~250 MB).
QWENTTS_WHEELS := https://huggingface.co/datasets/andito/qwentts-cpp-python-wheels/tree/main/whl/cu128
setup-tts:
	rm -rf $(TTS)/.venv
	cd $(TTS) && python3.12 -m venv .venv && .venv/bin/pip install -f $(QWENTTS_WHEELS) -e ".[dev]"

# Optional: only needed to (re)generate sprite avatar assets.
setup-avatar-tool:
	python3.12 -m venv tools/avatar/.venv && $(AVATAR_PY)/pip install -r tools/avatar/requirements.txt

# Optional: only needed to (re)generate background images (~3 GB env + 6.5 GB model).
setup-background-tool:
	python3.12 -m venv tools/background/.venv
	tools/background/.venv/bin/pip install torch --index-url https://download.pytorch.org/whl/cu128
	tools/background/.venv/bin/pip install -r tools/background/requirements.txt

# Background per character from characters/<id>/background.yaml (close the app first: it needs
# the GPU). 4 candidates: make background CHARACTER=akari · keep one: ... PICK=2
# Re-export picked images (e.g. after changing focus/ambience): make background EXPORT=1
BG_PY := tools/background/.venv/bin/python
COUNT ?= 4
background:
	$(BG_PY) tools/background/generate_backgrounds.py $(if $(filter-out *,$(CHARACTER)),$(CHARACTER)) \
		$(if $(PICK),--pick $(PICK)) $(if $(EXPORT),--export) --count $(COUNT)

# Regenerates sprite assets from characters/*/avatar.yaml (first run downloads a model).
# One character only: make avatar CHARACTER=mimi
CHARACTER ?= *
avatar:
	$(AVATAR_PY)/python tools/avatar/prepare_sprites.py characters/$(CHARACTER)/avatar.yaml

# Designs a character's voice from characters/<id>/voice.yaml (3 candidates).
# Pick another candidate with: make voice CHARACTER=mimi PICK=2
PICK ?=
voice:
	cd $(TTS) && .venv/bin/python -m tts_service.design $(CHARACTER) $(if $(PICK),--pick $(PICK))

# Local TTS service on 127.0.0.1:8010 (the backend works without it, text-only).
tts:
	cd $(TTS) && .venv/bin/python -m tts_service.server

# Everything in one terminal (voice if installed, backend, app). Ctrl+C stops all.
# Without voice: make dev NO_VOICE=1 · Browser instead of the window: make dev WEB=1
dev:
	NO_VOICE=$(NO_VOICE) WEB=$(WEB) ./scripts/dev.sh

# The UI as a web page on http://127.0.0.1:5173 (no Electron window).
web:
	cd $(DESKTOP) && npm run web

# Local web search (SearXNG in Docker on 127.0.0.1:8888) for PRIVACY_WEB_SEARCH_ENABLED.
# The secret key is generated once into data/ (gitignored).
SEARCH_COMPOSE := docker compose -f infra/searxng/compose.yml
search:
	@mkdir -p data && test -s data/searxng.secret || openssl rand -hex 32 > data/searxng.secret
	SEARXNG_SECRET=$$(cat data/searxng.secret) $(SEARCH_COMPOSE) up -d

search-stop:
	SEARXNG_SECRET=unused $(SEARCH_COMPOSE) down

backend:
	cd $(BACKEND) && .venv/bin/python -m app.main

backend-dev:
	cd $(BACKEND) && .venv/bin/uvicorn app.main:create_app --factory --reload --no-access-log --host 127.0.0.1 --port 8000

desktop:
	cd $(DESKTOP) && npm run dev

test:
	cd $(BACKEND) && .venv/bin/pytest
	if [ -d $(TTS)/.venv ]; then cd $(TTS) && .venv/bin/pytest; fi
	cd $(DESKTOP) && npm test

lint:
	cd $(BACKEND) && .venv/bin/ruff check . && .venv/bin/ruff format --check . && .venv/bin/mypy app tests
	$(PY)/ruff check --config $(BACKEND)/pyproject.toml tools && $(PY)/ruff format --check --config $(BACKEND)/pyproject.toml tools
	$(PY)/ruff check --config $(TTS)/pyproject.toml $(TTS) && $(PY)/ruff format --check --config $(TTS)/pyproject.toml $(TTS)
	cd $(DESKTOP) && npm run lint && npm run typecheck

build:
	cd $(DESKTOP) && npm run build

check: lint test build
