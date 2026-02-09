from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from typing import Callable

from fastapi import WebSocket


class EventBus:
    def __init__(self) -> None:
        self.connections: dict[str, dict[WebSocket, str]] = defaultdict(dict)
        self._lock = asyncio.Lock()

    async def connect(self, room_id: str, websocket: WebSocket, user_id: str) -> None:
        await websocket.accept()
        async with self._lock:
            self.connections[room_id][websocket] = user_id

    async def disconnect(self, room_id: str, websocket: WebSocket) -> None:
        async with self._lock:
            if room_id in self.connections and websocket in self.connections[room_id]:
                self.connections[room_id].pop(websocket, None)
            if room_id in self.connections and not self.connections[room_id]:
                self.connections.pop(room_id, None)

    async def broadcast(self, room_id: str, event_type: str, payload: dict) -> None:
        event = {
            "type": event_type,
            "room_id": room_id,
            "payload": payload,
            "ts": int(time.time() * 1000),
        }
        stale: list[WebSocket] = []
        conns = list(self.connections.get(room_id, {}).keys())
        for conn in conns:
            try:
                await conn.send_json(event)
            except Exception:
                stale.append(conn)
        await self._cleanup_stale(room_id, stale)

    async def broadcast_room_state(
        self,
        room_id: str,
        state_builder: Callable[[str], dict],
    ) -> None:
        stale: list[WebSocket] = []
        conns = list(self.connections.get(room_id, {}).items())
        for conn, user_id in conns:
            event = {
                "type": "ROOM_STATE",
                "room_id": room_id,
                "payload": {"state": state_builder(user_id)},
                "ts": int(time.time() * 1000),
            }
            try:
                await conn.send_json(event)
            except Exception:
                stale.append(conn)

        await self._cleanup_stale(room_id, stale)

    async def send_to_user(self, room_id: str, user_id: str, event_type: str, payload: dict) -> None:
        event = {
            "type": event_type,
            "room_id": room_id,
            "payload": payload,
            "ts": int(time.time() * 1000),
        }
        stale: list[WebSocket] = []
        conns = list(self.connections.get(room_id, {}).items())
        for conn, conn_user_id in conns:
            if conn_user_id != user_id:
                continue
            try:
                await conn.send_json(event)
            except Exception:
                stale.append(conn)
        await self._cleanup_stale(room_id, stale)

    async def _cleanup_stale(self, room_id: str, stale: list[WebSocket]) -> None:
        if not stale:
            return
        async with self._lock:
            for conn in stale:
                if room_id in self.connections:
                    self.connections[room_id].pop(conn, None)
