import os
import asyncio
from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket
from deepgram import AsyncDeepgramClient
from deepgram.core.events import EventType
from app.core.turn_manager import TurnManager
from groq import Groq
load_dotenv()

app = FastAPI()

client = Groq(api_key=os.getenv("GROQ_API"))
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

    # use Async Groq
    async def handle_llm(ws, text):
        try:
            stream = client.chat.completions.create(
                messages=[
                    {"role": "system", "content": "You are a helpful voice assistant. Please dont include words or characters that will sound weird in TTS. Only include. Dont include full stops '.' They will sound weird as well."},
                    {"role": "user", "content": text}
                ],
                model="llama-3.3-70b-versatile",
                temperature=0.5,
                max_completion_tokens=200,
                stream=True,
            )

            for chunk in stream:
                chunk_output = getattr(chunk.choices[0].delta, "content", None)
                if chunk_output:
                    await ws.send_text(chunk_output)
                    # print(chunk_output, end = " ")


        except Exception as e:
            print("LLM ERROR", e)

        
    manager.set_callback(lambda text: handle_llm(ws, text))
    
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