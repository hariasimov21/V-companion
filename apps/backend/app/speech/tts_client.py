"""Client for the local voice service (apps/tts): it speaks (streamed raw PCM back) and
listens (a recording in, its transcription out)."""

from collections.abc import AsyncIterator

import httpx

from app.core.errors import AppError, ErrorCode

# Generation streams for as long as the reply lasts; only connecting must be quick.
STREAM_TIMEOUT = httpx.Timeout(120.0, connect=3.0)
# A push-to-talk sentence transcribes in ~0.5 s; allow for a long one on a busy GPU.
TRANSCRIBE_TIMEOUT = httpx.Timeout(30.0, connect=3.0)


class TTSUnavailableError(AppError):
    code = ErrorCode.INTERNAL_ERROR


class TranscriptionError(AppError):
    code = ErrorCode.TRANSCRIPTION_FAILED


class TTSClient:
    def __init__(self, base_url: str, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._client = httpx.AsyncClient(
            base_url=base_url, timeout=httpx.Timeout(5.0, connect=2.0), transport=transport
        )

    async def health(self) -> tuple[bool, bool]:
        """(speaking ready, listening ready). Both False while the service is down."""
        try:
            response = await self._client.get("/health")
            data = response.json() if response.is_success else {}
        except (httpx.HTTPError, ValueError):
            return False, False
        return data.get("ready") is True, data.get("stt_ready") is True

    async def transcribe(self, recording: bytes, language: str) -> str:
        try:
            response = await self._client.post(
                "/transcribe",
                params={"language": language},
                content=recording,
                headers={"Content-Type": "application/octet-stream"},
                timeout=TRANSCRIBE_TIMEOUT,
            )
        except httpx.HTTPError as exc:
            raise TranscriptionError("The voice service is not reachable") from exc
        if response.is_error:
            raise TranscriptionError(f"Could not transcribe the recording ({response.status_code})")
        text = response.json().get("text")
        return text.strip() if isinstance(text, str) else ""

    async def stream(
        self, character_id: str, text: str, language: str
    ) -> AsyncIterator[tuple[int, bytes]]:
        """Yields (sample_rate, pcm16 chunk). Raises TTSUnavailableError on failure."""
        try:
            async with self._client.stream(
                "POST",
                "/speak",
                json={"character_id": character_id, "text": text, "language": language},
                timeout=STREAM_TIMEOUT,
            ) as response:
                if response.is_error:
                    await response.aread()
                    raise TTSUnavailableError(f"TTS error {response.status_code}")
                sample_rate = int(response.headers.get("X-Sample-Rate", "24000"))
                async for chunk in response.aiter_bytes():
                    if chunk:
                        yield sample_rate, chunk
        except httpx.HTTPError as exc:
            raise TTSUnavailableError(f"TTS service unreachable: {exc}") from exc

    async def aclose(self) -> None:
        await self._client.aclose()
