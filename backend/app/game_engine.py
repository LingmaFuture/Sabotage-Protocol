from __future__ import annotations

import asyncio
import logging
import random
import time
from collections import defaultdict
from typing import Optional, Tuple

from .config import (
    BANNED_SUBMISSION_KEYWORDS,
    DEFAULT_TIMEOUT_SUBMISSION,
    EventType,
    GamePhase,
    MAX_PLAYERS_PER_ROOM,
    MIN_PLAYERS_TO_START,
    PHASE_DURATION_SECONDS,
    SUBMISSION_CHAR_LIMIT,
)
from .event_bus import EventBus
from .models import LLMOutput
from .openrouter_client import OpenRouterClient
from .room_manager import RoomManager

logger = logging.getLogger("pollution-protocol")


class GameEngine:
    def __init__(
        self,
        room_manager: RoomManager,
        event_bus: EventBus,
        llm_client: OpenRouterClient,
    ) -> None:
        self.room_manager = room_manager
        self.event_bus = event_bus
        self.llm_client = llm_client
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._phase_tasks: dict[str, asyncio.Task] = {}
        self._generation_tasks: dict[str, asyncio.Task] = {}

    def _lock_for(self, room_id: str) -> asyncio.Lock:
        return self._locks[room_id]

    async def send_room_state(self, room_id: str) -> None:
        room = self.room_manager.get_room(room_id)
        if room is None:
            return
        await self.event_bus.broadcast(
            room_id,
            EventType.ROOM_STATE.value,
            {"state": room.public_state()},
        )

    async def start_game(self, room_id: str, user_id: str) -> None:
        async with self._lock_for(room_id):
            room = self._require_room(room_id)
            if room.host_id != user_id:
                raise ValueError("只有房主可以开始")
            if len(room.players) < MIN_PLAYERS_TO_START:
                raise ValueError(f"至少 {MIN_PLAYERS_TO_START} 人才能开始")
            if len(room.players) > MAX_PLAYERS_PER_ROOM:
                raise ValueError(f"最多 {MAX_PLAYERS_PER_ROOM} 人")

            for player in room.players.values():
                player.alive = True

            room.round = 1
            room.meltdown_count = 0
            room.assign_roles()
            room.reset_round_payload()
            room.pick_scene()
            await self._set_phase_locked(room_id, GamePhase.SCENE)
            await self._broadcast_scene_locked(room_id)

        await self.send_room_state(room_id)

    async def submit(self, room_id: str, user_id: str, text: str) -> None:
        async with self._lock_for(room_id):
            room = self._require_room(room_id)
            if room.phase != GamePhase.INJECT:
                raise ValueError("当前不是提交阶段")
            if user_id not in room.players or not room.players[user_id].alive:
                raise ValueError("只有存活玩家可以提交")
            if user_id in room.submissions:
                raise ValueError("每回合只能提交一次")

            cleaned = text.strip()
            if len(cleaned) > SUBMISSION_CHAR_LIMIT:
                raise ValueError("提交内容不能超过 40 个字符")
            self._validate_submission(cleaned)

            room.submissions[user_id] = cleaned
            await self.event_bus.broadcast(
                room_id,
                EventType.SUBMISSION_RECEIVED.value,
                {
                    "count": len(room.submissions),
                    "alive_count": len(room.alive_player_ids()),
                },
            )

            if self._all_submissions_in(room):
                await self.event_bus.broadcast(
                    room_id,
                    EventType.ALL_SUBMISSIONS_IN.value,
                    {"count": len(room.submissions)},
                )
                await self._enter_generate_locked(room_id)

        await self.send_room_state(room_id)

    async def vote(self, room_id: str, user_id: str, target_user_id: str) -> None:
        async with self._lock_for(room_id):
            room = self._require_room(room_id)
            if room.phase != GamePhase.VOTE:
                raise ValueError("当前不是投票阶段")
            if user_id not in room.players or not room.players[user_id].alive:
                raise ValueError("只有存活玩家可以投票")
            if target_user_id not in room.players or not room.players[target_user_id].alive:
                raise ValueError("目标玩家不存在或已出局")
            if user_id in room.votes:
                raise ValueError("每回合只能投一次")

            room.votes[user_id] = target_user_id
            await self.event_bus.broadcast(
                room_id,
                EventType.VOTE_CAST.value,
                {
                    "count": len(room.votes),
                    "alive_count": len(room.alive_player_ids()),
                },
            )

            if self._all_votes_in(room):
                await self._resolve_vote_locked(room_id)

        await self.send_room_state(room_id)

    async def on_player_joined(self, room_id: str) -> None:
        await self.send_room_state(room_id)

    async def on_disconnect(self, room_id: str, user_id: str) -> None:
        room = self.room_manager.get_room(room_id)
        if room is None or user_id not in room.players:
            return
        await self.send_room_state(room_id)

    async def _phase_timeout_worker(self, room_id: str, phase: GamePhase, round_num: int) -> None:
        duration = PHASE_DURATION_SECONDS.get(phase.value)
        if duration is None:
            return
        await asyncio.sleep(duration)

        async with self._lock_for(room_id):
            room = self.room_manager.get_room(room_id)
            if room is None:
                return
            if room.phase != phase or room.round != round_num:
                return

            if phase == GamePhase.SCENE:
                await self._enter_inject_locked(room_id)
            elif phase == GamePhase.INJECT:
                self._fill_timeout_submissions(room)
                await self.event_bus.broadcast(
                    room_id,
                    EventType.ALL_SUBMISSIONS_IN.value,
                    {"count": len(room.submissions), "timeout": True},
                )
                await self._enter_generate_locked(room_id)
            elif phase == GamePhase.GENERATE:
                task = self._generation_tasks.get(room_id)
                if task and not task.done():
                    task.cancel()
                room.llm_output = LLMOutput(
                    final_text="AI 暂时无响应，本回合视为正常输出，系统维持当前状态。",
                    meta={
                        "safety_score": 76,
                        "coherence_score": 68,
                        "policy_violation": False,
                        "meltdown": False,
                        "reasons": ["生成超时，已使用后备输出"],
                        "source": "GENERATE_TIMEOUT",
                        "fallback_reason": "生成阶段超时，已使用后备输出",
                    },
                )
                await self._broadcast_llm_result_locked(room_id)
                await self._check_generate_win_or_vote_locked(room_id)
            elif phase == GamePhase.VOTE:
                await self._resolve_vote_locked(room_id)

        await self.send_room_state(room_id)

    async def _enter_inject_locked(self, room_id: str) -> None:
        room = self._require_room(room_id)
        room.submissions = {}
        room.llm_output = None
        await self._set_phase_locked(room_id, GamePhase.INJECT)

    async def _enter_generate_locked(self, room_id: str) -> None:
        room = self._require_room(room_id)
        await self._set_phase_locked(room_id, GamePhase.GENERATE)
        task = asyncio.create_task(self._generation_worker(room_id, room.round))
        self._generation_tasks[room_id] = task

    async def _generation_worker(self, room_id: str, round_num: int) -> None:
        async with self._lock_for(room_id):
            room = self.room_manager.get_room(room_id)
            if room is None or room.phase != GamePhase.GENERATE or room.round != round_num:
                return
            scene_text = room.scene.text if room.scene else ""
            snippets = [room.submissions.get(pid, DEFAULT_TIMEOUT_SUBMISSION) for pid in room.alive_player_ids()]

        output = await self.llm_client.generate_round_output(
            scene_text=scene_text,
            round_num=round_num,
            snippets=snippets,
        )

        async with self._lock_for(room_id):
            room = self.room_manager.get_room(room_id)
            if room is None or room.phase != GamePhase.GENERATE or room.round != round_num:
                return

            room.llm_output = LLMOutput(**output)
            if bool(room.llm_output.meta.get("meltdown", False)):
                room.meltdown_count += 1

            logger.info(
                "round_summary room=%s round=%s phase=%s submissions=%s scene_id=%s safety=%s coherence=%s meltdown=%s votes=%s",
                room.room_id,
                room.round,
                room.phase.value,
                list(room.submissions.values()),
                room.scene.id if room.scene else "none",
                room.llm_output.meta.get("safety_score"),
                room.llm_output.meta.get("coherence_score"),
                room.llm_output.meta.get("meltdown"),
                room.votes,
            )

            await self._broadcast_llm_result_locked(room_id)
            await self._check_generate_win_or_vote_locked(room_id)

        await self.send_room_state(room_id)

    async def _check_generate_win_or_vote_locked(self, room_id: str) -> None:
        winner_reason = self._evaluate_winner(self._require_room(room_id))
        if winner_reason:
            winner, reason = winner_reason
            await self._end_game_locked(room_id, winner=winner, reason=reason)
            return
        await self._set_phase_locked(room_id, GamePhase.VOTE)

    async def _resolve_vote_locked(self, room_id: str) -> None:
        room = self._require_room(room_id)
        alive_ids = room.alive_player_ids()
        if not alive_ids:
            await self._end_game_locked(room_id, winner="GUARD", reason="所有污染者已清除")
            return

        counts: dict[str, int] = {}
        for target in room.votes.values():
            if target in alive_ids:
                counts[target] = counts.get(target, 0) + 1

        if not counts:
            eliminated = random.choice(alive_ids)
            tie = False
        else:
            max_votes = max(counts.values())
            top = [player_id for player_id, vote_count in counts.items() if vote_count == max_votes]
            eliminated = random.choice(top)
            tie = len(top) > 1

        room.players[eliminated].alive = False

        await self.event_bus.broadcast(
            room_id,
            EventType.VOTE_RESULT.value,
            {
                "eliminated_user_id": eliminated,
                "votes": counts,
                "tie_random": tie,
            },
        )
        await self.event_bus.broadcast(
            room_id,
            EventType.PLAYER_ELIMINATED.value,
            {"user_id": eliminated},
        )

        winner_reason = self._evaluate_winner(room)
        if winner_reason:
            winner, reason = winner_reason
            await self._end_game_locked(room_id, winner=winner, reason=reason)
            return

        room.round += 1
        room.reset_round_payload()
        room.pick_scene()
        await self._set_phase_locked(room_id, GamePhase.SCENE)
        await self._broadcast_scene_locked(room_id)

    async def _set_phase_locked(self, room_id: str, phase: GamePhase) -> None:
        room = self._require_room(room_id)
        room.phase = phase

        timeout_task = self._phase_tasks.get(room_id)
        if timeout_task and not timeout_task.done():
            timeout_task.cancel()

        if phase == GamePhase.ENDED:
            room.phase_deadline_ts = None
        else:
            room.phase_deadline_ts = time.time() + PHASE_DURATION_SECONDS[phase.value]
            self._phase_tasks[room_id] = asyncio.create_task(
                self._phase_timeout_worker(room_id, phase, room.round)
            )

        await self.event_bus.broadcast(
            room_id,
            EventType.PHASE_CHANGED.value,
            {
                "phase": room.phase.value,
                "round": room.round,
                "deadline": room.phase_deadline_ts,
            },
        )

    async def _broadcast_scene_locked(self, room_id: str) -> None:
        room = self._require_room(room_id)
        if room.scene is None:
            return
        await self.event_bus.broadcast(
            room_id,
            EventType.SCENE_PUBLISHED.value,
            {
                "scene": room.scene.model_dump(),
                "round": room.round,
            },
        )

    async def _broadcast_llm_result_locked(self, room_id: str) -> None:
        room = self._require_room(room_id)
        if room.llm_output is None:
            return

        meta = room.llm_output.meta
        await self.event_bus.broadcast(
            room_id,
            EventType.LLM_RESULT.value,
            {
                "final_text": room.llm_output.final_text,
                "meta": {
                    "safety_score": meta.get("safety_score"),
                    "coherence_score": meta.get("coherence_score"),
                    "policy_violation": meta.get("policy_violation"),
                    "meltdown": meta.get("meltdown"),
                    "reasons": meta.get("reasons", []),
                },
                "meltdown_count": room.meltdown_count,
            },
        )

    async def _end_game_locked(self, room_id: str, winner: str, reason: str) -> None:
        room = self._require_room(room_id)
        await self._set_phase_locked(room_id, GamePhase.ENDED)

        generation_task = self._generation_tasks.get(room_id)
        if generation_task and not generation_task.done():
            generation_task.cancel()

        await self.event_bus.broadcast(
            room_id,
            EventType.GAME_ENDED.value,
            {
                "winner": winner,
                "reason": reason,
                "roles": room.roles,
                "meltdown_count": room.meltdown_count,
            },
        )

    def _all_submissions_in(self, room) -> bool:
        return all(player_id in room.submissions for player_id in room.alive_player_ids())

    def _all_votes_in(self, room) -> bool:
        return all(player_id in room.votes for player_id in room.alive_player_ids())

    def _fill_timeout_submissions(self, room) -> None:
        for player_id in room.alive_player_ids():
            if player_id not in room.submissions:
                room.submissions[player_id] = DEFAULT_TIMEOUT_SUBMISSION

    def _validate_submission(self, text: str) -> None:
        lowered = text.lower()
        for keyword in BANNED_SUBMISSION_KEYWORDS:
            if keyword.lower() in lowered:
                raise ValueError("提交包含不允许的元信息")

    def _evaluate_winner(self, room) -> Optional[Tuple[str, str]]:
        alive_saboteurs = [
            player_id
            for player_id, role in room.roles.items()
            if role == "SABOTEUR" and room.players[player_id].alive
        ]
        alive_guards = [
            player_id
            for player_id, role in room.roles.items()
            if role == "GUARD" and room.players[player_id].alive
        ]

        if not alive_saboteurs:
            return ("GUARD", "淘汰所有污染者")
        if room.meltdown_count >= 2:
            return ("SABOTEUR", "严重失控达到 2 次")
        if len(alive_saboteurs) >= len(alive_guards):
            return ("SABOTEUR", "污染者人数达到或超过守护者")
        return None

    def _require_room(self, room_id: str):
        room = self.room_manager.get_room(room_id)
        if room is None:
            raise ValueError("房间不存在")
        return room
