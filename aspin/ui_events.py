"""Typed HUD events emitted to the desktop shell."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class Heard:
    text: str
    raw: str = ""


@dataclass(frozen=True)
class WillDo:
    text: str
    sticky: bool = True


@dataclass(frozen=True)
class Caption:
    text: str
    duration: float = 1.5


@dataclass(frozen=True)
class CaptionDelta:
    text: str
    done: bool = False


@dataclass(frozen=True)
class OverlayAsk:
    title: str
    message: str


@dataclass(frozen=True)
class Status:
    value: str
    presentation_mode: bool = False
    queue_depth: int = 0


@dataclass(frozen=True)
class EngineError:
    text: str
    code: str = "error"
    hint: str = ""
    lang: str = ""


UiEvent = Heard | WillDo | Caption | CaptionDelta | OverlayAsk | Status | EngineError


def ui_event_kind(event: UiEvent) -> str:
    if isinstance(event, Heard):
        return "heard"
    if isinstance(event, WillDo):
        return "will_do"
    if isinstance(event, Caption):
        return "caption"
    if isinstance(event, CaptionDelta):
        return "caption_delta"
    if isinstance(event, OverlayAsk):
        return "overlay"
    if isinstance(event, Status):
        return "status"
    if isinstance(event, EngineError):
        return "error"
    raise TypeError(f"unknown UiEvent: {type(event)!r}")


def ui_event_payload(event: UiEvent) -> dict[str, Any]:
    kind = ui_event_kind(event)
    data = asdict(event)
    if isinstance(event, Status):
        return {
            "type": kind,
            "value": data["value"],
            "presentation_mode": data["presentation_mode"],
            "queue_depth": data["queue_depth"],
        }
    if isinstance(event, EngineError):
        return {
            "type": kind,
            "text": data["text"],
            "message": data["text"],
            "code": data["code"],
            "hint": data["hint"],
            "lang": data["lang"],
        }
    if isinstance(event, Heard):
        payload: dict[str, Any] = {"type": kind, "text": data["text"]}
        if data["raw"]:
            payload["raw"] = data["raw"]
        return payload
    if isinstance(event, WillDo):
        return {"type": kind, "text": data["text"], "sticky": data["sticky"]}
    if isinstance(event, Caption):
        return {"type": kind, "text": data["text"], "duration": data["duration"]}
    if isinstance(event, CaptionDelta):
        return {"type": kind, "text": data["text"], "done": data["done"]}
    if isinstance(event, OverlayAsk):
        return {"type": kind, "title": data["title"], "message": data["message"]}
    raise TypeError(f"unknown UiEvent: {type(event)!r}")
