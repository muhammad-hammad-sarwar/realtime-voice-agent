import time
import asyncio


class TurnManager:
    def __init__(self, debounce_ms=2000):
        self.session_buffer = list()
        self.transcript = ""
        self.last_voice_time = 0
        self.debounce_ms = debounce_ms / 1000  # convert to seconds

        self.pending_task = None
        self.turn_active = False

        # callback hook (LLM or print)
        self.on_final_turn = None

    def set_callback(self, fn):
        """Attach LLM / handler here"""
        self.on_final_turn = fn

    def on_update(self, text: str):
        self.transcript = text.strip()
        self.last_voice_time = time.time()
        self.turn_active = True

        print("[UPDATE]", text)

        # user still speaking → cancel pending decision
        self.cancel_end_check()
        self.schedule_end_check()

    def on_resume(self):
        print("[RESUME]")
        self.cancel_end_check()

    def on_end_of_turn(self):
        print("[EOT received] scheduling check")
        self.schedule_end_check()

    def schedule_end_check(self):
        self.cancel_end_check()

        async def waiter():
            await asyncio.sleep(self.debounce_ms)

            silence_duration = time.time() - self.last_voice_time
            # print(f"[CHECK] silence={silence_duration:.2f}s transcript='{self.transcript}'")

            if silence_duration >= self.debounce_ms and self.transcript.strip():
                self.emit_final_turn()
        
        self.pending_task = asyncio.create_task(waiter())

    def cancel_end_check(self):
        if self.pending_task:
            self.pending_task.cancel()
            self.pending_task = None

    def emit_final_turn(self):
        # print("[FINAL TURN]", self.transcript)
        self.session_buffer.append(self.transcript)

        if self.on_final_turn:
            print("Why not coming in this turn?")
            self.on_final_turn(" ".join(self.session_buffer))

        # reset state
        print("COMING BEFORE OR AFTER?")
        self.transcript = ""
        self.turn_active = False
        self.pending_task = None