"""Small structured logging helpers; values are never serialized from Settings."""
from __future__ import annotations

import json
import logging
import time
from typing import Any

LOGGER = logging.getLogger("voice_agent")
LOGGER.setLevel(logging.INFO)


def log_event(event: str, *, level: int = logging.INFO, **fields: Any) -> None:
    """Write a one-line JSON record with a stable event name and safe fields."""
    safe = {key: value for key, value in fields.items() if "key" not in key.lower() and "secret" not in key.lower()}
    LOGGER.log(level, json.dumps({"event": event, **safe}, default=str, separators=(",", ":")))


def monotonic_ms() -> int:
    return int(time.monotonic() * 1000)
