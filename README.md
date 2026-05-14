# 🎙️ Real-Time Voice Assistant

A low-latency, real-time voice agent built with **FastAPI**, **Deepgram**, and **Gemini** — capable of streaming speech-to-text, intelligent turn detection, and LLM-powered responses.

> Built from scratch. Learned in public. Still being refined.

---

## 📍 Project Status

**Current Phase:** Core pipeline stable — turn detection working, memory layer in progress.

```
Audio Input ──► Deepgram STT ──► TurnManager ──► LLM Call
                                      │
                               (debounce + EOT)
```

---

## 🧠 What This Project Is

A voice agent that:

- Accepts real-time audio over WebSocket
- Transcribes speech using **Deepgram Nova (flux-general-en)**
- Detects when the user has finished speaking (not just silence — proper turn boundaries)
- Calls a **Gemini** LLM with the user's utterance
- Eventually: streams the response back, handles interruptions, and maintains conversation memory

The goal is to replicate the feel of **GPT-4o voice mode** — low latency, natural interruption, and coherent multi-turn memory — but built from the ground up with full control over every layer.

---

## 🏗️ Architecture

### Current (Working)

```
Client (Browser/Mic)
        │
        ▼ WebSocket (raw audio bytes)
FastAPI Server (/ws/audio)
        │
        ▼
Deepgram ASR (streaming)
        │  Update / EndOfTurn / TurnResumed events
        ▼
TurnManager
        │  debounce + silence confirmation
        ▼
LLM Call (Gemini)
```

### Target (What's Being Built)

```
Client (Browser/Mic)
        │
        ▼ WebSocket (raw audio bytes)
FastAPI Server
        │
        ▼
Deepgram ASR (streaming)
        │
        ▼
TurnManager          ◄──── interruption signal
        │
        ▼
SessionManager       ◄──── conversation memory (bounded)
        │
        ▼
Context Builder      ◄──── summary + last N turns
        │
        ▼
Gemini LLM (streaming response)
        │
        ▼
TTS Output (planned)
```

---

## ✅ What's Working

| Feature                                   | Status   |
| ----------------------------------------- | -------- |
| WebSocket audio ingestion                 | ✅ Done  |
| Deepgram streaming transcription          | ✅ Done  |
| Real-time partial updates (`[UPDATE]`)    | ✅ Done  |
| EndOfTurn + TurnResumed event handling    | ✅ Done  |
| Debounce-based turn detection             | ✅ Done  |
| Single LLM trigger per turn               | ✅ Done  |
| Correct transcript overwrite (not append) | ✅ Fixed |

---

## 🐛 Known Bugs (Active)

These are real, observed bugs — not theoretical:

### 1. Premature LLM trigger on micro-pauses

**Symptom:** LLM fires mid-sentence when user pauses to think or breathe.  
**Root cause:** Silence threshold too aggressive. No distinction between intra-sentence pause vs end-of-thought.

### 2. Context loss on speech resumption

**Symptom:** When user pauses and resumes, earlier speech is effectively disconnected from the new turn.  
**Root cause:** `self.transcript = ""` was being called too early, wiping in-progress state.

### 3. Short utterance false triggers

**Symptom:** Single words like `"and"`, `"because"`, `"okay"` become standalone LLM calls.  
**Root cause:** No minimum length gate before emitting final turn.

### 4. No session memory layer

**Symptom:** Every LLM call is stateless — no awareness of previous turns.  
**Root cause:** `SessionManager` not yet implemented. TurnManager is doing too many jobs.

### 5. Buffer pollution from ASR partials

**Symptom:** If `session_buffer` is appended during updates, it accumulates partial/repeated fragments.  
**Root cause:** Buffer writes must only happen inside `emit_final_turn()`, never during live updates.

### 6. Overlapping debounce tasks

**Symptom:** Multiple `[EOT received] scheduling check` logs stacking while speech continues.  
**Root cause:** New tasks created before old ones are fully cancelled (asyncio cancel is cooperative, not instant).

---

## 🔧 Bug Fix Plan (Priority Order)

```
Phase 1 — Stabilize turn detection
├── Increase debounce to 2000–2500ms
├── Add minimum word count gate (< 3 words → skip)
└── Add cooldown after emit (~1s)

Phase 2 — Fix memory writes
├── Remove all buffer appends from on_resume() and schedule_end_check()
└── Only write to session_buffer inside emit_final_turn()

Phase 3 — Introduce SessionManager
├── session.messages = [] (final turns only)
├── session.summary = "" (compressed old context)
└── Pass last 5–6 turns + summary to LLM

Phase 4 — Add summarization
├── When messages > 12, compress old ones
└── Keep context window bounded (cost control)

Phase 5 — Interruption handling
├── Detect new speech during LLM response
└── Cancel LLM mid-stream, restart turn
```

---

## 🧩 Core Module: TurnManager

**Responsibility:** Detect when the user has finished speaking. Nothing else.

```
on_update(text)      → overwrite transcript, reset debounce timer
on_end_of_turn()     → schedule silence check
on_resume()          → cancel pending check
emit_final_turn()    → push to session buffer, trigger callback
```

**Rules TurnManager must follow:**

- Never store long-term memory
- Never call LLM directly
- Never append during streaming updates
- Only fire callback when turn is confirmed complete

---

## 🧩 Planned Module: SessionManager

**Responsibility:** Maintain bounded conversation memory across turns.

```python
session = {
    "messages": [],   # last 5–6 final turns
    "summary": ""     # compressed older context
}
```

**LLM receives:**

```
system prompt
+ compressed summary (old context)
+ last N user/assistant turns
```

**Never receives:**

- Raw streaming updates
- Partial ASR fragments
- Full unbounded history

---

## 💡 Key Lessons Learned (The Hard Way)

**1. Silence ≠ end of thought**  
Humans pause mid-sentence constantly. A 0.5s gap doesn't mean the user is done. GPT voice mode uses state + confidence gating, not just timing.

**2. Deepgram sends evolving guesses, not final text**  
Each `[UPDATE]` is Deepgram's current best guess — it gets revised. Only the transcript at `EndOfTurn` should be treated as stable. Never append updates.

**3. asyncio cancel is cooperative**  
`task.cancel()` sends a signal — it doesn't stop execution instantly. The task will only stop at the next `await` point. Logs can make it look like old tasks ran after cancellation.

**4. TurnManager should be stateless about memory**  
It knows about timing. It knows about silence. It does not know about users, sessions, or LLMs. Mixing these responsibilities is what caused most of the bugs in this project.

**5. Token cost compounds fast**  
Sending full transcript history on every turn is not memory — it's a bill. Sliding window + summary is how real systems stay bounded.

---

## 🚀 Roadmap

### Now (In Progress)

- [ ] Fix session buffer — only write in `emit_final_turn()`
- [ ] Add minimum utterance length filter
- [ ] Implement real Gemini call (non-streaming first)

### Next

- [ ] Build `SessionManager` with bounded message window
- [ ] Add compressed summary for older context
- [ ] Pass structured history to Gemini

### Later

- [ ] Interruption handling — cancel LLM if user speaks mid-response
- [ ] Streaming LLM output back to client
- [ ] TTS layer for voice responses
- [ ] State machine: `USER_SPEAKING → USER_PAUSED → LLM_SPEAKING → INTERRUPTED`

### Eventually

- [ ] VAD (Voice Activity Detection) as pre-filter
- [ ] Semantic endpointing (not just silence-based)
- [ ] Multi-turn memory with long-term user context

---

## 🛠️ Tech Stack

| Layer         | Technology                        |
| ------------- | --------------------------------- |
| Backend       | FastAPI (Python)                  |
| ASR           | Deepgram Nova (`flux-general-en`) |
| LLM           | Google Gemini                     |
| Transport     | WebSocket                         |
| Async runtime | asyncio                           |
| Environment   | dotenv                            |

---

## 📁 Project Structure

```
backend/
├── app/
│   ├── main.py              # FastAPI app + WebSocket handler
│   └── core/
│       ├── turn_manager.py  # Speech turn detection logic
│       └── session.py       # (planned) Conversation memory
├── .env
└── requirements.txt
```

---

## ⚙️ Setup

```bash
# Clone and install
cd backend
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# Set env vars
cp .env.example .env
# Add DEEPGRAM_API and GEMINI_API keys

# Run
uvicorn app.main:app --reload
```

---

## 📊 Latency Target

| Stage                         | Current   | Target   |
| ----------------------------- | --------- | -------- |
| STT (Deepgram)                | ~200ms    | ~200ms   |
| Turn detection                | ~1.5–2s   | ~1.2s    |
| LLM first token               | TBD       | < 500ms  |
| **Total (speech → response)** | **~2–3s** | **< 2s** |

---

## 🧭 Mental Model (Keep This Handy)

```
Speech  →  unstable, partial, disposable
Turn    →  clean, atomic, committed
Session →  bounded, compressed, structured
LLM     →  receives summary + recent turns only
```

---

_This project is being built incrementally. Every bug is documented. Every fix is intentional._
