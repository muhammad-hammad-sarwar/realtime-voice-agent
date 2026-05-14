# Real-Time Voice Assistant

A low-latency, real-time voice agent built with FastAPI, Deepgram, and Gemini.  
It handles streaming speech-to-text, turn detection, and LLM-based responses with a modular pipeline design.

---

## Project Status

**Current Phase:** Core pipeline stable. Turn detection working. Memory layer in progress.

```
Audio Input → Deepgram STT → TurnManager → LLM Call
```

---

## System Overview

The system processes real-time voice input into LLM responses using a streaming architecture:

- WebSocket-based audio ingestion
- Deepgram streaming transcription (Nova / flux-general-en)
- Debounce-based turn detection (TurnManager)
- Gemini LLM for response generation

Goal: replicate GPT-4o style voice interaction with low latency and controlled state transitions.

---

## Architecture

### Current Flow

```
Client (Browser / Microphone)
        ↓
WebSocket Server (FastAPI)
        ↓
Deepgram Streaming ASR
        ↓
TurnManager (debounce + EOT detection)
        ↓
Gemini LLM
```

### Target Flow

```
Client
  ↓
WebSocket Server
  ↓
Deepgram ASR
  ↓
TurnManager ← interruption signals
  ↓
SessionManager ← conversation memory
  ↓
Context Builder ← summarization + windowing
  ↓
Gemini LLM (streaming)
  ↓
TTS Layer (planned)
```

---

## Completed Features

| Feature                          | Status |
| -------------------------------- | ------ |
| WebSocket audio ingestion        | Done   |
| Deepgram streaming transcription | Done   |
| Real-time partial updates        | Done   |
| EndOfTurn / Resume handling      | Done   |
| Debounce-based turn detection    | Done   |
| Single LLM call per turn         | Done   |
| Transcript overwrite correctness | Fixed  |

---

## Known Issues

### 1. Premature LLM Triggering

LLM fires during short pauses instead of true turn completion.

Root cause: Silence threshold treats hesitation as completion.

---

### 2. Context Loss on Resume

Paused speech is treated as a new turn.

Root cause: Transcript state reset happens too early.

---

### 3. Short Utterance Triggers

Single words trigger unnecessary LLM calls.

Root cause: No minimum word/token threshold.

---

### 4. Missing Session Memory

Each LLM call is stateless.

Root cause: SessionManager not implemented; TurnManager handles too much logic.

---

### 5. ASR Buffer Pollution

Partial transcription updates accumulate incorrectly.

Root cause: Streaming updates are appended instead of overwritten.

---

### 6. Overlapping Debounce Tasks

Multiple debounce timers execute concurrently.

Root cause: Async cancellation is not fully synchronized.

---

## Fix Plan

### Phase 1: Turn Stability

- Increase debounce window to 2–2.5 seconds
- Add minimum word threshold (< 3 words ignored)
- Add cooldown after each finalized turn

---

### Phase 2: Buffer Correction

- Store only final transcripts
- Remove all intermediate buffer mutations
- Write only in final emit function

---

### Phase 3: Session Layer

- Introduce SessionManager
- Maintain bounded message history (last 5–6 turns)
- Add optional summary of older context

---

### Phase 4: Context Control

- Summarize old messages when threshold exceeded
- Prevent unbounded token growth

---

### Phase 5: Interruption Handling

- Detect speech during LLM streaming
- Cancel active generation
- Restart turn processing

---

## Core Modules

### TurnManager

Responsible only for detecting turn boundaries.

Responsibilities:

- Handle debounce logic
- Detect end-of-speech
- Emit finalized transcript

Must NOT:

- Store long-term memory
- Call LLM directly
- Append streaming updates

---

### SessionManager (Planned)

Responsible for conversation state.

Structure:

```python
session = {
    "messages": [],  # last N turns
    "summary": ""    # compressed older context
}
```

LLM input:

- System prompt
- Summary (compressed history)
- Last N turns

---

## Key Lessons

### 1. Silence is not intent

Pauses do not equal completion. Turn detection must combine timing + state.

### 2. ASR output is unstable

Streaming transcripts are guesses. Only final events are reliable.

### 3. Async cancellation is cooperative

Tasks are not instantly killed; they stop at await points.

### 4. Separation of concerns matters

Turn detection, memory, and LLM logic must remain isolated.

### 5. Token usage scales quickly

Full history per request is not scalable; compression is required.

---

## Roadmap

### Now

- Fix buffer write logic
- Add minimum utterance filter
- Stabilize Gemini call

### Next

- Implement SessionManager
- Add bounded memory window
- Introduce summarization layer

### Later

- Streaming LLM responses
- Interrupt-driven cancellation
- TTS integration

### Future

- Voice activity detection (VAD)
- Semantic turn detection
- Long-term user memory

---

## Tech Stack

- FastAPI (backend)
- Deepgram Nova (ASR)
- Gemini (LLM)
- WebSockets (transport)
- asyncio (concurrency)
- dotenv (configuration)

---

## Project Structure

```
backend/
├── app/
│   ├── main.py
│   └── core/
│       ├── turn_manager.py
│       └── session.py
├── .env
└── requirements.txt
```

---

## Setup

```bash
cd backend
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# Add DEEPGRAM_API_KEY and GEMINI_API_KEY

uvicorn app.main:app --reload
```

---

## Latency Targets

| Stage           | Current | Target |
| --------------- | ------- | ------ |
| STT             | ~200ms  | ~200ms |
| Turn detection  | ~1.5–2s | ~1.2s  |
| LLM first token | TBD     | <500ms |
| End-to-end      | ~2–3s   | <2s    |

---

## Mental Model

```
Speech  → unstable, partial, disposable
Turn    → stable, atomic, committed
Session → bounded, compressed, structured
LLM     → context-aware, not history-heavy
```
