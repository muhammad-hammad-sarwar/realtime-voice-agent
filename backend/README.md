# Backend voice pipeline

The browser continues to send WebM/Opus microphone chunks to `/ws/audio` for Deepgram Flux. Assistant PCM is published only as a native LiveKit remote audio track. Groq remains `llama-3.3-70b-versatile` and each request contains only the current utterance.

## Setup

```bash
cd backend
python -m pip install -r requirements-dev.txt
cp .env.example .env
# Set the required provider keys and ElevenLabs voice ID
# Start a local LiveKit server (Linux host networking):
docker compose -f docker-compose.livekit.yml up
uvicorn app.main:app --host 0.0.0.0 --port 3300

cd ../frontend
cp .env.example .env.local
npm install
npm run dev -- --port 3301
```

`NEXT_PUBLIC_WS_URL` is the optional browser-to-FastAPI URL and must include `/ws/audio` (for this example, `ws://localhost:3300/ws/audio`). It is compiled into the Next.js client, so restart/rebuild Next after changing it. The browser-visible LiveKit URL comes separately from backend `LIVEKIT_URL` in `session.ready`.

The local server exposes HTTP/WebSocket signaling at `ws://localhost:7880`, TCP RTC on 7881, and UDP RTC ports 50000–50100. In Docker/remote deployments configure an advertised/reachable host and expose these UDP ports; browsers must be able to reach the URL in `LIVEKIT_URL`.

For LiveKit Cloud, create a project, set `LIVEKIT_URL` to its browser-reachable `wss://` project URL, and set its API key/secret in `LIVEKIT_API_KEY`/`LIVEKIT_API_SECRET`. Production requires HTTPS/WSS.

## Required settings

`DEEPGRAM_API_KEY`, `GROQ_API_KEY`, `ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID`, `LIVEKIT_URL`, `LIVEKIT_API_KEY`, and `LIVEKIT_API_SECRET` are required. Replace every placeholder before startup. The former `DEEPGRAM_API` and `GROQ_API` names are not supported. `ALLOWED_ORIGINS` is an exact comma-separated allowlist. Missing Origin is rejected unless both development switches explicitly enable it.

Admission defaults are 100 sessions per process and 3 per client IP. Forwarded headers are ignored unless `TRUST_PROXY_HEADERS=true`. These controls are not authentication: public multi-instance deployments need upstream/application WebSocket authentication and a shared distributed limiter.

## Pipeline limits and behavior

- Media: 16 chunks, 256 KiB each, one-second no-progress policy.
- Priority control: 32 events, 200 ms send deadline.
- Browser text: 64 KiB/generation, coalesces then emits one truncation marker without blocking Groq or TTS.
- TTS: 32 segments / 32 KiB, two-second no-progress deadline.
- ElevenLabs: `eleven_flash_v2_5`, PCM 24 kHz, auto mode, 20-second inactivity, receive queue 8, max message 2 MiB; first audio five seconds and later message ten seconds.
- PCM: 2,500 10-ms 24 kHz mono frames (1,200,000 bytes); LiveKit source queue is 100 ms and capture deadline is two seconds.

A qualified barge-in is Deepgram `StartOfTurn` or `TurnResumed` followed by a non-empty `Update` in 750 ms. It immediately advances the session epoch and clears the LiveKit source queue before its priority browser control event and background teardown. WebRTC already rendered packets cannot be recalled. The target from qualification to browser acknowledgement is 250 ms, not a guaranteed service-level agreement. Use microphone echo processing and headphones if echo still triggers the gate.

Structured logs record lifecycle, queue, provider, stale-drop, and timing fields. Prometheus and `/metrics` are intentionally deferred.

## Tests

```bash
python -m pytest tests/unit
python -m pytest tests/integration -m 'not external'
```

Provider and local-LiveKit smoke tests should be opt-in; they require real services and credentials and never print secret values.
