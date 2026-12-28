"""Local models plus optional cloud models behind one model selector.

The local provider (Ollama) is always the default. Cloud models only appear in the list
when the user turned PRIVACY_CLOUD_AI_ENABLED on, and only receive messages while one of
them is the selected model. Image analysis always stays local.
"""

from app.ai.base import AIProvider, ChatContext, ChatResult, ImageInput
from app.core.errors import AIProviderError
from app.core.logging import get_logger

log = get_logger("ai")


class HybridProvider(AIProvider):
    def __init__(self, local: AIProvider, cloud: AIProvider) -> None:
        self._local = local
        self._cloud = cloud
        self._active = local
        self._sync_identity()

    @property
    def context_window(self) -> int | None:
        return self._active.context_window

    @property
    def model(self) -> str | None:
        return self._active.model

    async def list_models(self) -> list[str]:
        cloud = await self._cloud.list_models()
        try:
            local = await self._local.list_models()
        except AIProviderError as exc:
            # Ollama down: the cloud models can still be chosen.
            log.warning("Could not list local models", extra={"fields": {"error": exc.message}})
            local = []
        return [*local, *cloud]

    async def set_model(self, model: str) -> None:
        if model in await self._cloud.list_models():
            await self._cloud.set_model(model)
            self._active = self._cloud
        else:
            await self._local.set_model(model)
            self._active = self._local
        self._sync_identity()

    async def unload(self, model: str) -> None:
        owner = self._cloud if model in await self._cloud.list_models() else self._local
        await owner.unload(model)

    async def chat(self, context: ChatContext) -> str:
        return await self._active.chat(context)

    async def chat_with_usage(self, context: ChatContext) -> ChatResult:
        return await self._active.chat_with_usage(context)

    async def analyze_image(self, image: ImageInput, prompt: str) -> str:
        return await self._local.analyze_image(image, prompt)

    async def warm_up(self) -> None:
        await self._active.warm_up()

    async def aclose(self) -> None:
        await self._local.aclose()
        await self._cloud.aclose()

    def _sync_identity(self) -> None:
        # Shown in the status bar: which provider reads the messages right now.
        self.name = self._active.name
        self.is_remote = self._active.is_remote
