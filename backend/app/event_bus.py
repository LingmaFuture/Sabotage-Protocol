from __future__ import annotations

import asyncio
import time
from collections import defaultdict

from fastapi import WebSocket


class EventBus:
    def __init__(self) -> None:
        self.connections: dict[str, set[WebSocket]] = defaultdict(set)
        self._lock = asyncio.Lock()

    async def connect(self, room_id: str, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self._lock:
            self.connections[room_id].add(websocket)

    async def disconnect(self, room_id: str, websocket: WebSocket) -> None:
        async with self._lock:
            if room_id in self.connections and websocket in self.connections[room_id]:
                self.connections[room_id].remove(websocket)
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
        conns = list(self.connections.get(room_id, set()))
        for conn in conns:
            try:
                await conn.send_json(event)
            except Exception:
                stale.append(conn)
        if stale:
            async with self._lock:
                for conn in stale:
                    self.connections[room_id].discard(conn)
