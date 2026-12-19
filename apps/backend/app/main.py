import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from app.ai.base import AIProvider
from app.api.websocket import router as websocket_router
from app.config.settings import Settings, get_settings
from app.container import build_container
from app.core.logging import configure_logging, get_logger
from app.web.search import WebSearch

log = get_logger("app")


async def _check_web_search(web_search: WebSearch) -> None:
    if await web_search.is_reachable():
        log.info("Web search enabled (SearXNG reachable)")
    else:
        log.warning("Web search is enabled but SearXNG is not reachable. Start it: make search")


def create_app(settings: Settings | None = None, provider: AIProvider | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        container = build_container(settings, provider)
        app.state.container = container
        log.info(
            "Backend ready",
            extra={
                "fields": {
                    "characters": len(container.characters.all()),
                    "provider": container.provider.name,
                }
            },
        )
        # Restore the saved model and load it in the background, so a slow model load never
        # blocks startup (clients see `ai_model_loading` meanwhile).
        warm_up = asyncio.create_task(container.conversation.restore_model())
        container.speech.start_monitor()
        container.initiative.start()
        if container.web_search is not None:
            asyncio.create_task(_check_web_search(container.web_search))  # noqa: RUF006
        try:
            yield
        finally:
            warm_up.cancel()
            await container.initiative.aclose()
            await container.speech.aclose()
            await container.conversation.aclose()
            await container.provider.aclose()
            if container.web_search is not None:
                await container.web_search.aclose()
            container.store.close()

    app = FastAPI(title="Virtual companion backend", lifespan=lifespan)
    app.include_router(websocket_router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


def run() -> None:
    settings = get_settings()
    uvicorn.run(
        create_app(settings),
        host=settings.backend_host,
        port=settings.backend_port,
        access_log=False,
    )


if __name__ == "__main__":
    run()
