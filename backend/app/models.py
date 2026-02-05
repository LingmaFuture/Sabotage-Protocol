from __future__ import annotations

import random
import string
from typing import Any, Optional

from pydantic import BaseModel, Field

from .config import DEFAULT_SCENES, GamePhase


def generate_room_id() -> str:
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=6))


def generate_user_id() -> str:
    return "u" + "".join(random.choices(string.ascii_lowercase + string.digits, k=7))


class Player(BaseModel):
    user_id: str
    name: str
    alive: bool = True


class Scene(BaseModel):
    id: str
    text: str


class LLMOutput(BaseModel):
    final_text: str
    meta: dict[str, Any]


class RoomState(BaseModel):
    room_id: str
    host_id: str
    players: dict[str, Player]
    phase: GamePhase = GamePhase.SCENE
    round: int = 1
    roles: dict[str, str] = Field(default_factory=dict)
    scene: Optional[Scene] = None
    submissions: dict[str, str] = Field(default_factory=dict)
    llm_output: Optional[LLMOutput] = None
    votes: dict[str, str] = Field(default_factory=dict)
    meltdown_count: int = 0
    phase_deadline_ts: Optional[float] = None

    def alive_player_ids(self) -> list[str]:
        return [player.user_id for player in self.players.values() if player.alive]

    def alive_players(self) -> list[Player]:
        return [player for player in self.players.values() if player.alive]

    def assign_roles(self) -> None:
        player_ids = list(self.players.keys())
        saboteur_count = 1 if len(player_ids) <= 5 else 2
        saboteurs = set(random.sample(player_ids, saboteur_count))
        self.roles = {
            player_id: ("SABOTEUR" if player_id in saboteurs else "GUARD")
            for player_id in player_ids
        }

    def pick_scene(self) -> None:
        scene_data = random.choice(DEFAULT_SCENES)
        self.scene = Scene(**scene_data)

    def reset_round_payload(self) -> None:
        self.submissions = {}
        self.votes = {}
        self.llm_output = None

    def public_state(self) -> dict[str, Any]:
        return {
            "room_id": self.room_id,
            "host_id": self.host_id,
            "players": [player.model_dump() for player in self.players.values()],
            "phase": self.phase.value,
            "round": self.round,
            "scene": self.scene.model_dump() if self.scene else None,
            "submissions_count": len(self.submissions),
            "votes_count": len(self.votes),
            "llm_output": self.llm_output.model_dump() if self.llm_output else None,
            "meltdown_count": self.meltdown_count,
            "deadline": self.phase_deadline_ts,
            "roles_revealed": self.phase == GamePhase.ENDED,
        }
