import os
import asyncio
from google import genai
from google.genai import types
from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket
from deepgram import AsyncDeepgramClient
from deepgram.core.events import EventType
from app.core.turn_manager import TurnManager
load_dotenv()

app = FastAPI()
client = genai.Client(api_key=os.getenv("GEMINI_API"))

dg_client = AsyncDeepgramClient(api_key=os.getenv("DEEPGRAM_API"))

@app.get("/")
def root():
    return {"message": "Hello FastAPI 🚀"}

@app.websocket("/ws/audio")
async def websocket_audio(ws: WebSocket):
    """
    This Function takes the transcript
    """
    await ws.accept()
    manager = TurnManager(debounce_ms=2000)

    def handle_llm(text):
        print("CALLING LLM:", text)

    manager.set_callback(handle_llm)
    
    try:
        async with dg_client.listen.v2.connect(
            model="flux-general-en",
            eot_threshold=0.5,
            eot_timeout_ms=500
        ) as connection:
            def on_message(message):
                event = message.get("event", "")
                if not event:
                    return
                
                if event == "Update":
                    transcript = message.get("transcript", "")
                    if transcript:
                        manager.on_update(transcript)

                elif event == "EndOfTurn":
                    manager.on_end_of_turn()

                elif event == "TurnResumed":
                    manager.on_resume()

            connection.on(EventType.OPEN, lambda _: print("Connection opened"))
            connection.on(EventType.MESSAGE, on_message)
            connection.on(EventType.CLOSE, lambda _: print("Connection closed"))
            connection.on(EventType.ERROR, lambda error: print(f"Error: {error}"))

            # Start listening and send audio data
            listen_task = asyncio.create_task(connection.start_listening())
            try:
                while True:
                    data = await ws.receive_bytes()
                    await connection.send_media(data)
            except:
                pass
            finally:
                listen_task.cancel()

    except Exception as e:
        print("Error ❌", e)