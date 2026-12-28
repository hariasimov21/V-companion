from enum import StrEnum
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[4]


class AIProviderName(StrEnum):
    MOCK = "mock"
    OPENAI = "openai"
    OLLAMA = "ollama"


class PrivacySettings(BaseModel):
    microphone_enabled: bool = False
    camera_enabled: bool = False
    remote_vision_enabled: bool = False
    # The character may search the internet (queries leave the PC via local SearXNG).
    web_search_enabled: bool = False
    # Claude models can be picked in the model selector. While one is selected, the whole
    # conversation, the character's prompt and its memories go to Anthropic's servers.
    cloud_ai_enabled: bool = False


class Settings(BaseSettings):
    """Single entry point for environment configuration. Nothing else reads os.environ."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    ai_provider: AIProviderName = AIProviderName.MOCK
    ai_timeout_seconds: float = Field(default=30.0, gt=0)

    openai_api_key: SecretStr | None = None
    openai_model: str = "gpt-4o-mini"

    # Optional cloud models (Claude), only with PRIVACY_CLOUD_AI_ENABLED=true.
    # Without a key here the SDK falls back to ANTHROPIC_API_KEY / `ant auth login`.
    anthropic_api_key: SecretStr | None = None
    # Comma-separated; the first one is selected when switching to the cloud.
    anthropic_models: str = "claude-opus-5-6,claude-sonnet-5-6,claude-haiku-5-5"
    # Thinking depth: low | medium | high. Low keeps a chat quick and cheap.
    anthropic_effort: str = "low"
    # Tokens each turn may send to the cloud (the models read far more; this caps cost).
    cloud_context_tokens: int = Field(default=32768, ge=8192, le=200000)

    ollama_url: str = "http://localhost:11434"
    ollama_model: str = ""
    # Reasoning effort for thinking models: "low" | "medium" | "high" | "true" | "false".
    # Empty = model default.
    ollama_think: str = ""
    # How long Ollama keeps the model in memory after a request (avoids cold starts).
    ollama_keep_alive: str = "30m"
    # Context window in tokens. Persona prompts are long (~6k tokens), and Ollama's
    # default window would silently cut the beginning of the conversation.
    ollama_num_ctx: int = Field(default=16384, ge=2048)

    backend_host: str = "127.0.0.1"
    backend_port: int = 8000
    log_level: str = "INFO"

    characters_dir: Path = Path("characters")
    default_character: str = "akari"
    # Most recent messages considered for each turn; fewer are sent when they do not fit
    # in OLLAMA_NUM_CTX (the rest is covered by long-term memory).
    short_term_memory_size: int = Field(default=30, ge=1, le=200)
    # Save conversations to disk (one history per character) so they survive restarts.
    memory_persist: bool = True
    memory_db: Path = Path("data/memory.sqlite3")
    # Local TTS service (apps/tts). Voice is skipped while it is not running.
    tts_url: str = "http://127.0.0.1:8010"
    # Initial state of the voice toggle; the user's choice in the app is remembered.
    voice_enabled: bool = True
    # Long-term memory: facts about the user + summary of what left the recent window.
    long_term_memory_enabled: bool = True
    # Minimum messages that left (or are about to leave) the prompt before long-term memory
    # is updated with them: one background model call each time.
    memory_batch_messages: int = Field(default=6, ge=2, le=100)
    # Most tokens long-term memory takes in the prompt (less if the window is tight).
    # A character can set its own with `memory: {max_tokens: N}` in character.yaml.
    long_term_memory_max_tokens: int = Field(default=1000, ge=100, le=4000)
    # Local SearXNG (make search) used when PRIVACY_WEB_SEARCH_ENABLED is on.
    searxng_url: str = "http://127.0.0.1:8888"

    privacy_microphone_enabled: bool = False
    privacy_camera_enabled: bool = False
    privacy_remote_vision_enabled: bool = False
    privacy_web_search_enabled: bool = False
    privacy_cloud_ai_enabled: bool = False

    @property
    def characters_path(self) -> Path:
        path = self.characters_dir
        return path if path.is_absolute() else REPO_ROOT / path

    @property
    def memory_db_path(self) -> Path:
        path = self.memory_db
        return path if path.is_absolute() else REPO_ROOT / path

    @property
    def privacy(self) -> PrivacySettings:
        return PrivacySettings(
            microphone_enabled=self.privacy_microphone_enabled,
            camera_enabled=self.privacy_camera_enabled,
            remote_vision_enabled=self.privacy_remote_vision_enabled,
            web_search_enabled=self.privacy_web_search_enabled,
            cloud_ai_enabled=self.privacy_cloud_ai_enabled,
        )

    @property
    def anthropic_model_list(self) -> list[str]:
        return [m.strip() for m in self.anthropic_models.split(",") if m.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
