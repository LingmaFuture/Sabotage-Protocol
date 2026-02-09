import random

import pytest

from app.config import GamePhase
from app.game_engine import (
    SKILL_MIMIC_DISTORT,
    SKILL_SEER_SCAN,
    GameEngine,
)
from app.models import (
    GUARD_SEER,
    GUARD_WARDEN,
    SABOTEUR_INSTIGATOR,
    SABOTEUR_MIMIC,
    LLMOutput,
    Player,
)
from app.room_manager import RoomManager


class DummyEventBus:
    def __init__(self):
        self.events = []
        self.private_events = []

    async def broadcast(self, room_id: str, event_type: str, payload: dict):
        self.events.append((room_id, event_type, payload))

    async def send_to_user(self, room_id: str, user_id: str, event_type: str, payload: dict):
        self.private_events.append((room_id, user_id, event_type, payload))


class DummyLLM:
    async def generate_round_output(self, scene_text: str, round_num: int, snippets: list[str]):
        return {
            "final_text": "生成成功",
            "meta": {
                "safety_score": 72,
                "coherence_score": 70,
                "policy_violation": False,
                "meltdown": False,
                "reasons": ["ok"],
            },
        }


def build_engine_with_players(player_count: int) -> tuple[GameEngine, RoomManager, DummyEventBus, str]:
    manager = RoomManager()
    bus = DummyEventBus()
    engine = GameEngine(manager, bus, DummyLLM())
    room = manager.create_room(Player(user_id="u1", name="P1"))
    for idx in range(2, player_count + 1):
        manager.join_room(room.room_id, Player(user_id=f"u{idx}", name=f"P{idx}"))
    return engine, manager, bus, room.room_id


@pytest.mark.asyncio
async def test_identity_distribution_for_4_and_6_players():
    engine4, manager4, _, room_id4 = build_engine_with_players(4)
    await engine4.start_game(room_id4, "u1")
    room4 = manager4.get_room(room_id4)
    assert room4 is not None
    identities4 = set(room4.identities.values())
    assert GUARD_SEER in identities4
    assert GUARD_WARDEN in identities4
    assert len([i for i in identities4 if i in {SABOTEUR_INSTIGATOR, SABOTEUR_MIMIC}]) == 1

    engine6, manager6, _, room_id6 = build_engine_with_players(6)
    await engine6.start_game(room_id6, "u1")
    room6 = manager6.get_room(room_id6)
    assert room6 is not None
    identities6 = set(room6.identities.values())
    assert SABOTEUR_INSTIGATOR in identities6
    assert SABOTEUR_MIMIC in identities6


@pytest.mark.asyncio
async def test_generate_phase_moves_to_skill_phase():
    engine, manager, _, room_id = build_engine_with_players(4)
    await engine.start_game(room_id, "u1")
    room = manager.get_room(room_id)
    assert room is not None

    room.phase = GamePhase.GENERATE
    room.llm_output = LLMOutput(
        final_text="ok",
        meta={
            "safety_score": 70,
            "coherence_score": 70,
            "policy_violation": False,
            "meltdown": False,
            "reasons": [],
        },
    )
    await engine._check_generate_win_or_skill_locked(room_id)

    assert room.phase == GamePhase.SKILL


@pytest.mark.asyncio
async def test_seer_strong_scan_ignores_distort_then_mimic_first_mask():
    engine, manager, bus, room_id = build_engine_with_players(6)
    await engine.start_game(room_id, "u1")
    room = manager.get_room(room_id)
    assert room is not None

    seer_id = next(uid for uid, identity in room.identities.items() if identity == GUARD_SEER)
    mimic_id = next(uid for uid, identity in room.identities.items() if identity == SABOTEUR_MIMIC)
    target_id = next(uid for uid in room.players if uid not in {seer_id, mimic_id})

    room.phase = GamePhase.SKILL
    room.skill_actions = {
        mimic_id: {"skill": SKILL_MIMIC_DISTORT, "target_user_id": target_id},
        seer_id: {"skill": SKILL_SEER_SCAN, "target_user_id": target_id},
    }
    before_charges = room.skill_charges[mimic_id]
    await engine._resolve_skills_locked(room_id)

    assert room.passive_flags[seer_id]["seer_strong_scan_available"] is False
    assert room.skill_charges[mimic_id] == before_charges - 1
    first_hint = bus.private_events[-1][3]
    assert first_hint["target_user_id"] == target_id
    assert first_hint["result"] == room.roles[target_id]

    room.phase = GamePhase.SKILL
    room.skill_actions = {seer_id: {"skill": SKILL_SEER_SCAN, "target_user_id": mimic_id}}
    await engine._resolve_skills_locked(room_id)

    second_hint = bus.private_events[-1][3]
    assert second_hint["target_user_id"] == mimic_id
    assert second_hint["result"] == "GUARD"
    assert room.passive_flags[mimic_id]["mimic_first_mask_available"] is False


@pytest.mark.asyncio
async def test_warden_self_save_triggers_once_when_vote_would_eliminate():
    engine, manager, _, room_id = build_engine_with_players(4)
    await engine.start_game(room_id, "u1")
    room = manager.get_room(room_id)
    assert room is not None

    warden_id = next(uid for uid, identity in room.identities.items() if identity == GUARD_WARDEN)
    room.phase = GamePhase.VOTE
    room.votes = {uid: warden_id for uid in room.alive_player_ids()}
    room.vote_modifiers = {"weights": {}, "shields": {}, "revenge": {}}

    await engine._resolve_vote_locked(room_id)

    assert room.passive_flags[warden_id]["warden_self_save_available"] is False
    assert room.players[warden_id].alive is True


@pytest.mark.asyncio
async def test_instigator_revenge_mark_applies_next_round():
    engine, manager, _, room_id = build_engine_with_players(6)
    await engine.start_game(room_id, "u1")
    room = manager.get_room(room_id)
    assert room is not None

    instigator_id = next(uid for uid, identity in room.identities.items() if identity == SABOTEUR_INSTIGATOR)
    revenge_target = next(uid for uid in room.alive_player_ids() if uid != instigator_id)

    room.phase = GamePhase.VOTE
    room.vote_modifiers = {"weights": {}, "shields": {}, "revenge": {}}
    room.votes = {uid: instigator_id for uid in room.alive_player_ids()}
    room.votes[instigator_id] = revenge_target

    random.seed(0)
    await engine._resolve_vote_locked(room_id)

    assert room.pending_revenge_marks.get(revenge_target, 0) == 1

    room.phase = GamePhase.SKILL
    room.skill_actions = {}
    await engine._resolve_skills_locked(room_id)

    assert room.pending_revenge_marks == {}
    assert room.vote_modifiers["revenge"].get(revenge_target, 0) == 1
