import pytest

from app.config import GamePhase
from app.game_engine import GameEngine
from app.models import Player
from app.room_manager import RoomManager


class DummyEventBus:
    def __init__(self):
        self.events = []

    async def broadcast(self, room_id: str, event_type: str, payload: dict):
        self.events.append((room_id, event_type, payload))


class DummyLLM:
    async def generate_round_output(self, scene_text: str, round_num: int, snippets: list[str]):
        return {
            "final_text": "生成成功",
            "meta": {
                "safety_score": 70,
                "coherence_score": 72,
                "policy_violation": False,
                "meltdown": False,
                "reasons": ["ok"],
            },
        }


@pytest.mark.asyncio
async def test_start_game_phase_transition_scene_to_inject():
    manager = RoomManager()
    bus = DummyEventBus()
    engine = GameEngine(manager, bus, DummyLLM())

    room = manager.create_room(Player(user_id="u1", name="A"))
    manager.join_room(room.room_id, Player(user_id="u2", name="B"))
    manager.join_room(room.room_id, Player(user_id="u3", name="C"))
    manager.join_room(room.room_id, Player(user_id="u4", name="D"))

    await engine.start_game(room.room_id, "u1")

    room_after = manager.get_room(room.room_id)
    assert room_after is not None
    assert room_after.phase == GamePhase.SCENE
    assert room_after.scene is not None


@pytest.mark.asyncio
async def test_vote_settlement_eliminates_player_and_moves_round():
    manager = RoomManager()
    bus = DummyEventBus()
    engine = GameEngine(manager, bus, DummyLLM())

    room = manager.create_room(Player(user_id="u1", name="A"))
    manager.join_room(room.room_id, Player(user_id="u2", name="B"))
    manager.join_room(room.room_id, Player(user_id="u3", name="C"))
    manager.join_room(room.room_id, Player(user_id="u4", name="D"))

    await engine.start_game(room.room_id, "u1")

    room = manager.get_room(room.room_id)
    assert room is not None

    # force voting phase
    room.phase = GamePhase.VOTE
    room.roles = {"u1": "GUARD", "u2": "GUARD", "u3": "GUARD", "u4": "SABOTEUR"}
    room.identities = {
        "u1": "GUARD_BASE",
        "u2": "GUARD_BASE",
        "u3": "GUARD_BASE",
        "u4": "SABOTEUR_BASE",
    }
    room.passive_flags = {}
    room.vote_modifiers = {"weights": {}, "shields": {}, "revenge": {}}
    room.votes = {"u1": "u2", "u2": "u2", "u3": "u2", "u4": "u3"}

    await engine._resolve_vote_locked(room.room_id)

    updated = manager.get_room(room.room_id)
    assert updated is not None
    assert updated.players["u2"].alive is False
    assert updated.round == 2
    assert updated.phase == GamePhase.SCENE
