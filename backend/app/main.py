"""FastAPI application and lifespan-owned shared clients."""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from deepgram import AsyncDeepgramClient
from fastapi import FastAPI
from groq import AsyncGroq
from livekit import api

from app.api.audio_ws import router
from app.core.config import Settings, get_settings
from app.providers.deepgram import DeepgramFlux
from app.providers.elevenlabs import ElevenLabsOptions, ElevenLabsStream
from app.providers.groq import GroqProvider
from app.services.admission import AdmissionController

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    app.state.settings = settings
    app.state.admission = AdmissionController(settings)
    app.state.sessions = set()
    app.state.livekit_api = api.LiveKitAPI(settings.LIVEKIT_URL, settings.LIVEKIT_API_KEY.get_secret_value(),
                                           settings.LIVEKIT_API_SECRET.get_secret_value())
    groq_client = AsyncGroq(api_key=settings.GROQ_API_KEY.get_secret_value())
    deepgram_client = AsyncDeepgramClient(api_key=settings.DEEPGRAM_API_KEY.get_secret_value())
    app.state.groq_factory = lambda: GroqProvider(groq_client, settings.MODEL_NAME)
    app.state.elevenlabs_factory = lambda: ElevenLabsStream(ElevenLabsOptions(
        api_key=settings.ELEVENLABS_API_KEY.get_secret_value(), voice_id=settings.ELEVENLABS_VOICE_ID,
        max_queue=settings.ELEVENLABS_MAX_QUEUE, max_size=settings.ELEVENLABS_MAX_SIZE_BYTES,
        first_audio_timeout=settings.ELEVENLABS_FIRST_AUDIO_TIMEOUT_SECONDS,
        message_timeout=settings.ELEVENLABS_MESSAGE_TIMEOUT_SECONDS,
        inactivity_timeout=settings.ELEVENLABS_INACTIVITY_TIMEOUT_SECONDS))
    flux = DeepgramFlux(deepgram_client)
    app.state.deepgram_factory = flux.connect
    try:
        yield
    finally:
        app.state.admission.accepting = False
        # Existing sessions own provider/RTC cleanup; reject new work before closing them.
        if app.state.sessions:
            await asyncio.gather(*(session.close() for session in tuple(app.state.sessions)), return_exceptions=True)
        await app.state.livekit_api.aclose()
        close = getattr(groq_client, "close", None)
        if close:
            await close()

def create_app() -> FastAPI:
    voice_logger = logging.getLogger("voice_agent")
    if not voice_logger.handlers:
        voice_logger.addHandler(logging.StreamHandler())
    app = FastAPI(lifespan=lifespan)
    @app.get("/")
    def root() -> dict[str, str]:
        return {"message": "Hello FastAPI 🚀"}
    app.include_router(router)
    return app

app = create_app()
