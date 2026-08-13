"""Sentence-safe text segmentation without splitting words."""
from __future__ import annotations

import time

class SentenceBuffer:
    def __init__(self, *, character_cap: int = 240, time_cap_seconds: float = 0.75) -> None:
        self.character_cap = character_cap
        self.time_cap_seconds = time_cap_seconds
        self._buffer = ""
        self._last_emit = time.monotonic()

    def push(self, text: str, *, now: float | None = None) -> list[str]:
        if not text:
            return []
        self._buffer += text
        now = time.monotonic() if now is None else now
        emitted: list[str] = []
        while True:
            cut = self._sentence_cut()
            if cut is None:
                cut = self._safe_cut(now)
            if cut is None:
                break
            emitted.append(self._take(cut))
        return emitted

    def flush(self) -> list[str]:
        if not self._buffer:
            return []
        value, self._buffer = self._buffer, ""
        self._last_emit = time.monotonic()
        return [value]

    def _sentence_cut(self) -> int | None:
        # A terminator only completes after whitespace/end; protects decimals and common abbreviations.
        abbreviations = {"mr.", "mrs.", "ms.", "dr.", "prof.", "sr.", "jr.", "e.g.", "i.e.", "vs.", "etc."}
        for index, char in enumerate(self._buffer):
            if char not in ".!?":
                continue
            if index + 1 >= len(self._buffer) or not self._buffer[index + 1].isspace():
                continue
            prefix = self._buffer[:index + 1].lower().split()[-1]
            if char == "." and (prefix in abbreviations or (index > 0 and self._buffer[index - 1].isdigit() and self._buffer[index + 1:index + 2].isdigit())):
                continue
            return index + 1
        return None

    def _safe_cut(self, now: float) -> int | None:
        if len(self._buffer) < self.character_cap and now - self._last_emit < self.time_cap_seconds:
            return None
        upto = min(len(self._buffer), self.character_cap)
        # Prefer a clause, then any whitespace. No word is ever split.
        for index in range(upto - 1, -1, -1):
            if self._buffer[index] in ",;:" and index + 1 < len(self._buffer) and self._buffer[index + 1].isspace():
                return index + 1
        for index in range(upto - 1, -1, -1):
            if self._buffer[index].isspace():
                return index + 1
        return None

    def _take(self, cut: int) -> str:
        value, self._buffer = self._buffer[:cut], self._buffer[cut:]
        self._last_emit = time.monotonic()
        return value
