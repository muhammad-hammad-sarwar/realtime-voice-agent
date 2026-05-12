# Real-Time Voice Assistant

A real-time speaking agent targeting **<1.5s latency** end-to-end.

## What's Implemented

- Basic VAD (Voice Activity Detection) using Deepgram Flux
- FastAPI WebSocket for audio streaming
- Event-based transcript processing (StartOfTurn, EndOfTurn, EagerEndOfTurn)

## Goal

Build a low-latency system that processes audio → text → LLM response in under 1.5 seconds.

## Setup

1. **Install dependencies**

   ```bash
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```

2. **Set environment variables**

   ```bash
   echo "DEEPGRAM_API=your_api_key" > .env
   ```

3. **Run the server**
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```

Server runs on `http://localhost:8000` with WebSocket at `ws://localhost:8000/ws/audio`
