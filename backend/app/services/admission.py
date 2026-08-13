"""WebSocket origin validation and per-process admission control."""
from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass
from typing import Mapping

from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect

from app.core.config import Settings

CLOSE_ORIGIN_REJECTED = 4403
CLOSE_OVERLOADED = 4429
ERROR_ORIGIN_REJECTED = "origin_rejected"
ERROR_SESSION_OVERLOADED = "session_overloaded"

class AdmissionRejected(Exception):
    def __init__(self, code: int, error_code: str, detail: str) -> None:
        super().__init__(detail)
        self.code, self.error_code, self.detail = code, error_code, detail

@dataclass(frozen=True)
class AdmissionLease:
    controller: "AdmissionController"
    client_ip: str
    _released: bool = False

    async def release(self) -> None:
        await self.controller.release(self.client_ip)

class AdmissionController:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._lock = asyncio.Lock()
        self._active_total = 0
        self._active_ips: Counter[str] = Counter()
        self.accepting = True

    @property
    def active_total(self) -> int:
        return self._active_total

    def client_ip(self, websocket: WebSocket) -> str:
        headers: Mapping[str, str] = websocket.headers
        if self.settings.TRUST_PROXY_HEADERS:
            forwarded = headers.get("x-forwarded-for")
            if forwarded:
                return forwarded.split(",", 1)[0].strip()
        return websocket.client.host if websocket.client else "unknown"

    def validate_origin(self, origin: str | None) -> None:
        if origin is None:
            if self.settings.DEVELOPMENT_MODE and self.settings.ALLOW_MISSING_ORIGIN_IN_DEVELOPMENT:
                return
            raise AdmissionRejected(CLOSE_ORIGIN_REJECTED, ERROR_ORIGIN_REJECTED, "Origin header is required")
        if origin not in self.settings.ALLOWED_ORIGINS:
            raise AdmissionRejected(CLOSE_ORIGIN_REJECTED, ERROR_ORIGIN_REJECTED, "Origin is not allowed")

    async def acquire(self, websocket: WebSocket) -> AdmissionLease:
        self.validate_origin(websocket.headers.get("origin"))
        ip = self.client_ip(websocket)
        async with self._lock:
            if not self.accepting or self._active_total >= self.settings.MAX_ACTIVE_SESSIONS:
                raise AdmissionRejected(CLOSE_OVERLOADED, ERROR_SESSION_OVERLOADED, "Session capacity is exhausted")
            if self._active_ips[ip] >= self.settings.MAX_SESSIONS_PER_IP:
                raise AdmissionRejected(CLOSE_OVERLOADED, ERROR_SESSION_OVERLOADED, "Client capacity is exhausted")
            self._active_total += 1
            self._active_ips[ip] += 1
        return AdmissionLease(self, ip)

    async def release(self, client_ip: str) -> None:
        async with self._lock:
            if self._active_ips[client_ip] <= 0:
                return
            self._active_total -= 1
            self._active_ips[client_ip] -= 1
            if self._active_ips[client_ip] == 0:
                del self._active_ips[client_ip]

    async def reject_before_accept(self, websocket: WebSocket, error: AdmissionRejected) -> None:
        # Starlette permits closing a WebSocket before accept, which rejects its handshake.
        await websocket.close(code=error.code, reason=error.error_code)
