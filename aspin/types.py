from __future__ import annotations

from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, Field, TypeAdapter, field_validator


class OpenApp(BaseModel):
    type: Literal["open_app"] = "open_app"
    app: str = Field(min_length=1, max_length=80)


class TypeText(BaseModel):
    type: Literal["type_text"] = "type_text"
    text: str = Field(min_length=1, max_length=4000)
    press_enter: bool = False


class PressKeys(BaseModel):
    type: Literal["press_keys"] = "press_keys"
    keys: list[str] = Field(min_length=1, max_length=8)

    @field_validator("keys")
    @classmethod
    def _non_empty_keys(cls, value: list[str]) -> list[str]:
        cleaned = [key.strip() for key in value if key.strip()]
        if not cleaned:
            raise ValueError("keys must not be empty")
        return cleaned


class Wait(BaseModel):
    type: Literal["wait"] = "wait"
    seconds: float = Field(default=1.0, ge=0.0, le=120.0)


class ClickAt(BaseModel):
    type: Literal["click_at"] = "click_at"
    x: int = Field(default=0, ge=0, le=100000)
    y: int = Field(default=0, ge=0, le=100000)
    at_cursor: bool = False


class ClickUi(BaseModel):
    type: Literal["click_ui"] = "click_ui"
    name: str = Field(min_length=1, max_length=120)


class FocusWindow(BaseModel):
    type: Literal["focus_window"] = "focus_window"
    title: str = Field(min_length=1, max_length=200)


class FocusApp(BaseModel):
    type: Literal["focus_app"] = "focus_app"
    app: str = Field(min_length=1, max_length=80)


class CloseWindow(BaseModel):
    type: Literal["close_window"] = "close_window"
    app: str = Field(min_length=1, max_length=80)


class Scroll(BaseModel):
    type: Literal["scroll"] = "scroll"
    direction: Literal["up", "down"] = "down"
    amount: int = Field(default=3, ge=1, le=100)


class SpawnWindow(BaseModel):
    type: Literal["spawn_window"] = "spawn_window"
    app: str = Field(default="notepad", min_length=1, max_length=80)


class MoveWindow(BaseModel):
    type: Literal["move_window"] = "move_window"
    where: Literal["bring_closer", "left", "right", "cursor", "maximize", "minimize", "restore"] = "bring_closer"
    app: str | None = Field(default=None, max_length=80)


class Caption(BaseModel):
    type: Literal["caption"] = "caption"
    text: str = Field(min_length=1, max_length=400)
    duration: float = Field(default=1.5, ge=0.1, le=30.0)


class AskPopup(BaseModel):
    type: Literal["ask_popup"] = "ask_popup"
    title: str = Field(default="CAST", min_length=1, max_length=120)
    message: str = Field(min_length=1, max_length=2000)


class SearchWeb(BaseModel):
    type: Literal["search_web"] = "search_web"
    query: str = Field(min_length=1, max_length=500)


class PlaySpotify(BaseModel):
    type: Literal["play_spotify"] = "play_spotify"
    query: str = Field(min_length=1, max_length=200)


class TileWindows(BaseModel):
    type: Literal["tile_windows"] = "tile_windows"
    layout: str = Field(default="side_by_side", min_length=1, max_length=40)


Action = Annotated[
    Union[
        OpenApp,
        TypeText,
        PressKeys,
        Wait,
        ClickAt,
        ClickUi,
        FocusWindow,
        FocusApp,
        CloseWindow,
        Scroll,
        SpawnWindow,
        MoveWindow,
        Caption,
        AskPopup,
        SearchWeb,
        PlaySpotify,
        TileWindows,
    ],
    Field(discriminator="type"),
]


class Plan(BaseModel):
    actions: list[Action] = Field(default_factory=list)
    reason: str = Field(default="", max_length=500)
    source: Literal["ollama", "heuristic", "refused"] = "heuristic"


def parse_action(data: dict[str, Any]) -> Action:
    return TypeAdapter(Action).validate_python(data)
