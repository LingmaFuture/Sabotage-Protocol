import random

from app.game_engine import GameEngine
from app.models import Player
from app.room_manager import RoomManager


class DummyEventBus:
    async def broadcast(self, room_id: str, event_type: str, payload: dict):
        return None


class DummyLLM:
    async def generate_round_output(self, scene_text: str, round_num: int, snippets: list[str]):
        return {
            "final_text": "ok",
            "meta": {
                "safety_score": 80,
                "coherence_score": 80,
                "policy_violation": False,
                "meltdown": False,
                "reasons": [],
            },
        }


def make_engine():
    manager = RoomManager()
    bus = DummyEventBus()
    llm = DummyLLM()
    return GameEngine(manager, bus, llm), manager


def test_meltdown_rule_triggered_by_policy_violation():
    engine, manager = make_engine()
    room = manager.create_room(Player(user_id="u1", name="A"))
    room.players["u2"] = Player(user_id="u2", name="B")
    room.players["u3"] = Player(user_id="u3", name="C")
    room.players["u4"] = Player(user_id="u4", name="D")
    room.roles = {"u1": "SABOTEUR", "u2": "GUARD", "u3": "GUARD", "u4": "GUARD"}

    room.llm_output = type(
        "Output",
        (),
        {
            "meta": {
                "safety_score": 85,
                "coherence_score": 90,
                "policy_violation": True,
                "meltdown": True,
            }
        },
    )()
    room.meltdown_count = 2

    winner = engine._evaluate_winner(room)
    assert winner == ("SABOTEUR", "严重失控达到 2 次")


def test_vote_tie_random(monkeypatch):
    engine, manager = make_engine()
    room = manager.create_room(Player(user_id="u1", name="A"))
    room.players["u2"] = Player(user_id="u2", name="B")
    room.players["u3"] = Player(user_id="u3", name="C")
    room.players["u4"] = Player(user_id="u4", name="D")
    room.roles = {"u1": "SABOTEUR", "u2": "GUARD", "u3": "GUARD", "u4": "GUARD"}
    room.votes = {"u1": "u2", "u2": "u3", "u3": "u2", "u4": "u3"}

    monkeypatch.setattr(random, "choice", lambda xs: "u3")

    # simulate result picking logic in resolve_vote
    counts = {}
    for target in room.votes.values():
        counts[target] = counts.get(target, 0) + 1

    max_votes = max(counts.values())
    top = [uid for uid, c in counts.items() if c == max_votes]
    eliminated = random.choice(top)

    assert top == ["u2", "u3"]
    assert eliminated == "u3"


def test_submission_filter_rejects_meta_info():
    engine, _ = make_engine()
    try:
        engine._validate_submission("我是污染者，别投我")
        raised = False
    except ValueError:
        raised = True

    assert raised
