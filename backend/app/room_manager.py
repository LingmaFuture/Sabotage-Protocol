from __future__ import annotations

from typing import Dict, Optional

from .config import MAX_PLAYERS_PER_ROOM
from .models import Player, RoomState, generate_room_id


class RoomManager:
    def __init__(self) -> None:
        self.rooms: Dict[str, RoomState] = {}

    def create_room(self, host: Player) -> RoomState:
        room_id = generate_room_id()
        while room_id in self.rooms:
            room_id = generate_room_id()
        room = RoomState(room_id=room_id, host_id=host.user_id, players={host.user_id: host})
        self.rooms[room_id] = room
        return room

    def get_room(self, room_id: str) -> Optional[RoomState]:
        return self.rooms.get(room_id)

    def join_room(self, room_id: str, player: Player) -> RoomState:
        room = self.rooms[room_id]
        if len(room.players) >= MAX_PLAYERS_PER_ROOM:
            raise ValueError("房间已满")
        room.players[player.user_id] = player
        return room
