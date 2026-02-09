from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class CreateRoomRequest(BaseModel):
    name: str = Field(min_length=1, max_length=20)
    user_id: Optional[str] = Field(default=None, max_length=32)


class JoinRoomRequest(BaseModel):
    name: str = Field(min_length=1, max_length=20)
    user_id: Optional[str] = Field(default=None, max_length=32)


class StartGameRequest(BaseModel):
    user_id: str


class SubmitRequest(BaseModel):
    user_id: str
    text: str


class VoteRequest(BaseModel):
    user_id: str
    target_user_id: str


class SkillRequest(BaseModel):
    user_id: str
    skill: str = Field(min_length=1, max_length=64)
    target_user_id: Optional[str] = None


class RoomActionResponse(BaseModel):
    room_id: str
    user_id: str
