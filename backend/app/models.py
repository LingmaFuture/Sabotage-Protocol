from __future__ import annotations

import random
import string
from typing import Any, Optional

from pydantic import BaseModel, Field

from .config import DEFAULT_SCENES, GamePhase

GUARD_BASE = "GUARD_BASE"
GUARD_SEER = "GUARD_SEER"
GUARD_WARDEN = "GUARD_WARDEN"
SABOTEUR_BASE = "SABOTEUR_BASE"
SABOTEUR_INSTIGATOR = "SABOTEUR_INSTIGATOR"
SABOTEUR_MIMIC = "SABOTEUR_MIMIC"

ACTIVE_SKILL_BY_IDENTITY = {
    GUARD_SEER: "SEER_SCAN",
    GUARD_WARDEN: "WARDEN_SHIELD",
    SABOTEUR_INSTIGATOR: "INSTIGATOR_RALLY",
    SABOTEUR_MIMIC: "MIMIC_DISTORT",
}
IDENTITIES_WITH_CHARGES = {GUARD_WARDEN, SABOTEUR_MIMIC}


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
    identities: dict[str, str] = Field(default_factory=dict)
    scene: Optional[Scene] = None
    submissions: dict[str, str] = Field(default_factory=dict)
    llm_output: Optional[LLMOutput] = None
    votes: dict[str, str] = Field(default_factory=dict)
    skill_actions: dict[str, dict[str, Any]] = Field(default_factory=dict)
    skill_charges: dict[str, int] = Field(default_factory=dict)
    passive_flags: dict[str, dict[str, bool]] = Field(default_factory=dict)
    vote_modifiers: dict[str, dict[str, int]] = Field(
        default_factory=lambda: {"weights": {}, "shields": {}, "revenge": {}}
    )
    pending_revenge_marks: dict[str, int] = Field(default_factory=dict)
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

    def assign_identities(self) -> None:
        guards = [user_id for user_id, role in self.roles.items() if role == "GUARD"]
        saboteurs = [user_id for user_id, role in self.roles.items() if role == "SABOTEUR"]
        self.identities = {}

        random.shuffle(guards)
        random.shuffle(saboteurs)

        if len(guards) >= 1:
            self.identities[guards[0]] = GUARD_SEER
        if len(guards) >= 2:
            self.identities[guards[1]] = GUARD_WARDEN
        for user_id in guards[2:]:
            self.identities[user_id] = GUARD_BASE
        if len(guards) == 1:
            # 2-player compatibility path for local debug modes.
            self.identities[guards[0]] = GUARD_SEER

        if len(saboteurs) >= 2:
            self.identities[saboteurs[0]] = SABOTEUR_INSTIGATOR
            self.identities[saboteurs[1]] = SABOTEUR_MIMIC
            for user_id in saboteurs[2:]:
                self.identities[user_id] = SABOTEUR_BASE
        elif len(saboteurs) == 1:
            self.identities[saboteurs[0]] = random.choice([SABOTEUR_INSTIGATOR, SABOTEUR_MIMIC])

        for user_id in self.players:
            self.identities.setdefault(
                user_id,
                GUARD_BASE if self.roles.get(user_id) == "GUARD" else SABOTEUR_BASE,
            )

    def init_identity_state(self) -> None:
        self.skill_charges = {}
        self.passive_flags = {}
        self.pending_revenge_marks = {}
        self.skill_actions = {}
        self.vote_modifiers = {"weights": {}, "shields": {}, "revenge": {}}

        for user_id, identity in self.identities.items():
            if identity == GUARD_WARDEN:
                self.skill_charges[user_id] = 2
                self.passive_flags[user_id] = {"warden_self_save_available": True}
            elif identity == SABOTEUR_MIMIC:
                self.skill_charges[user_id] = 2
                self.passive_flags[user_id] = {"mimic_first_mask_available": True}
            elif identity == GUARD_SEER:
                self.passive_flags[user_id] = {"seer_strong_scan_available": True}
            else:
                self.passive_flags[user_id] = {}

    def pick_scene(self) -> None:
        scene_data = random.choice(DEFAULT_SCENES)
        self.scene = Scene(**scene_data)

    def reset_round_payload(self) -> None:
        self.submissions = {}
        self.votes = {}
        self.llm_output = None
        self.skill_actions = {}
        self.vote_modifiers = {"weights": {}, "shields": {}, "revenge": {}}

    def active_skill_name(self, user_id: str) -> Optional[str]:
        identity = self.identities.get(user_id)
        return ACTIVE_SKILL_BY_IDENTITY.get(identity)

    def can_use_active_skill(self, user_id: str) -> bool:
        identity = self.identities.get(user_id)
        if identity not in ACTIVE_SKILL_BY_IDENTITY:
            return False
        if identity in IDENTITIES_WITH_CHARGES:
            return self.skill_charges.get(user_id, 0) > 0
        return True

    def skill_eligible_player_ids(self) -> list[str]:
        alive = set(self.alive_player_ids())
        return [user_id for user_id in alive if self.can_use_active_skill(user_id)]

    def _viewer_skill_state(self, viewer_user_id: Optional[str]) -> Optional[dict[str, Any]]:
        if not viewer_user_id or viewer_user_id not in self.players:
            return None
        identity = self.identities.get(viewer_user_id)
        if identity is None:
            return None
        charges_left: Optional[int] = None
        if identity in IDENTITIES_WITH_CHARGES:
            charges_left = self.skill_charges.get(viewer_user_id, 0)
        return {
            "active_skill": self.active_skill_name(viewer_user_id),
            "can_use_active_skill": self.can_use_active_skill(viewer_user_id),
            "charges_left": charges_left,
            "has_acted": viewer_user_id in self.skill_actions,
            "passive_flags": self.passive_flags.get(viewer_user_id, {}),
        }

    def public_state(self, viewer_user_id: Optional[str] = None) -> dict[str, Any]:
        roles_revealed = self.phase == GamePhase.ENDED
        my_role = self.roles.get(viewer_user_id) if viewer_user_id else None
        my_identity = self.identities.get(viewer_user_id) if viewer_user_id else None
        return {
            "room_id": self.room_id,
            "host_id": self.host_id,
            "players": [player.model_dump() for player in self.players.values()],
            "phase": self.phase.value,
            "round": self.round,
            "scene": self.scene.model_dump() if self.scene else None,
            "submissions_count": len(self.submissions),
            "votes_count": len(self.votes),
            "skill_actions_count": len(self.skill_actions),
            "skill_eligible_count": len(self.skill_eligible_player_ids()),
            "llm_output": self.llm_output.model_dump() if self.llm_output else None,
            "meltdown_count": self.meltdown_count,
            "deadline": self.phase_deadline_ts,
            "roles_revealed": roles_revealed,
            "my_role": my_role,
            "my_identity": my_identity,
            "my_skill_state": self._viewer_skill_state(viewer_user_id),
            "revealed_roles": self.roles if roles_revealed else None,
            "revealed_identities": self.identities if roles_revealed else None,
        }
