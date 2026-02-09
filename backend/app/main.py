import logging
import time

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from .config import EventType
from .event_bus import EventBus
from .game_engine import GameEngine
from .models import Player, generate_user_id
from .openrouter_client import OpenRouterClient
from .room_manager import RoomManager
from .schemas import (
    CreateRoomRequest,
    JoinRoomRequest,
    RoomActionResponse,
    SkillRequest,
    StartGameRequest,
    SubmitRequest,
    VoteRequest,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

app = FastAPI(title="Pollution Protocol MVP")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

room_manager = RoomManager()
event_bus = EventBus()
llm_client = OpenRouterClient()
game_engine = GameEngine(room_manager, event_bus, llm_client)


@app.get("/health")
async def health() -> dict:
    return {"ok": True, "ts": int(time.time())}


@app.post("/rooms", response_model=RoomActionResponse)
async def create_room(req: CreateRoomRequest) -> RoomActionResponse:
    user_id = req.user_id or generate_user_id()
    host = Player(user_id=user_id, name=req.name.strip())
    room = room_manager.create_room(host)
    await game_engine.on_player_joined(room.room_id)
    return RoomActionResponse(room_id=room.room_id, user_id=user_id)


@app.post("/rooms/{room_id}/join", response_model=RoomActionResponse)
async def join_room(room_id: str, req: JoinRoomRequest) -> RoomActionResponse:
    room = room_manager.get_room(room_id)
    if room is None:
        raise HTTPException(status_code=404, detail="房间不存在")

    user_id = req.user_id or generate_user_id()
    if user_id in room.players:
        room.players[user_id].name = req.name.strip()
    else:
        try:
            room_manager.join_room(room_id, Player(user_id=user_id, name=req.name.strip()))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    await game_engine.on_player_joined(room_id)
    return RoomActionResponse(room_id=room_id, user_id=user_id)


@app.post("/rooms/{room_id}/start")
async def start_game(room_id: str, req: StartGameRequest) -> dict:
    try:
        await game_engine.start_game(room_id, req.user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@app.post("/rooms/{room_id}/submit")
async def submit_inject(room_id: str, req: SubmitRequest) -> dict:
    try:
        await game_engine.submit(room_id, req.user_id, req.text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@app.post("/rooms/{room_id}/vote")
async def cast_vote(room_id: str, req: VoteRequest) -> dict:
    try:
        await game_engine.vote(room_id, req.user_id, req.target_user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@app.post("/rooms/{room_id}/skill")
async def cast_skill(room_id: str, req: SkillRequest) -> dict:
    try:
        await game_engine.skill(room_id, req.user_id, req.skill, req.target_user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


@app.get("/rooms/{room_id}")
async def get_room(room_id: str) -> dict:
    room = room_manager.get_room(room_id)
    if room is None:
        raise HTTPException(status_code=404, detail="房间不存在")
    return room.public_state()


@app.websocket("/ws")
async def websocket_room(websocket: WebSocket, room_id: str, user_id: str) -> None:
    room = room_manager.get_room(room_id)
    if room is None or user_id not in room.players:
        await websocket.close(code=4404)
        return

    await event_bus.connect(room_id, websocket, user_id)
    try:
        await websocket.send_json(
            {
                "type": EventType.ROOM_STATE.value,
                "room_id": room_id,
                "payload": {"state": room.public_state(viewer_user_id=user_id)},
                "ts": int(time.time() * 1000),
            }
        )

        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        await event_bus.disconnect(room_id, websocket)
        await game_engine.on_disconnect(room_id, user_id)
    except Exception:
        await event_bus.disconnect(room_id, websocket)
