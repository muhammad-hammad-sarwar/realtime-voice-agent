"""Frame a PCM s16le mono stream into LiveKit's 10 ms 24 kHz frames."""
from __future__ import annotations

import logging

SAMPLE_RATE = 24_000
CHANNELS = 1
SAMPLES_PER_FRAME = 240
BYTES_PER_SAMPLE = 2
FRAME_BYTES = SAMPLES_PER_FRAME * BYTES_PER_SAMPLE

class PCMFramer:
    def __init__(self) -> None:
        self._pending = bytearray()

    @property
    def pending_bytes(self) -> int:
        return len(self._pending)

    def push(self, data: bytes) -> list[bytes]:
        self._pending.extend(data)
        frames: list[bytes] = []
        while len(self._pending) >= FRAME_BYTES:
            frames.append(bytes(self._pending[:FRAME_BYTES]))
            del self._pending[:FRAME_BYTES]
        return frames

    def finalize(self) -> list[bytes]:
        """Emit one padded even-byte final frame; discard only an impossible odd byte."""
        if not self._pending:
            return []
        odd = len(self._pending) % BYTES_PER_SAMPLE
        if odd:
            self._pending.pop()
            logging.getLogger("voice_agent").warning("pcm_odd_trailing_byte_dropped")
        if not self._pending:
            return []
        frame = bytes(self._pending).ljust(FRAME_BYTES, b"\0")
        self._pending.clear()
        return [frame]
