from __future__ import annotations

import re

from aspin.types import (
    AskPopup,
    Caption,
    MoveWindow,
    OpenApp,
    Plan,
    PlaySpotify,
    SearchWeb,
    SpawnWindow,
    TileWindows,
    TypeText,
    Wait,
)

_DEMO = re.compile(
    r"\b("
    r"cast demo|aspin demo|aspen demo|full demo|video demo|do the demo|run the demo|"
    r"gawin mo yung demo|gawin mo ang demo|same as the video|like the video|"
    r"computer use demo|demo na|i-demo|paki-?demo"
    r")\b",
    re.IGNORECASE,
)

RAM_MESSAGE = (
    "RAM is Random Access Memory - short-term working memory. "
    "Dito naka-store yung open apps para mabilis ma-access ng CPU. "
    "Nawawala siya pag na-off ang computer."
)

PRESIDENT_MESSAGE = (
    "Ang Presidente ng Pilipinas ay si Ferdinand \"Bongbong\" Marcos Jr. "
    "Nanungkulan siya simula Hunyo 30, 2022. "
    "The President of the Philippines is the head of state and government."
)


def is_demo_command(text: str) -> bool:
    lowered = text.lower().strip()
    if _DEMO.search(lowered):
        return True
    compact = re.sub(r"[^a-z0-9]+", "", lowered)
    if "demo" in lowered and any(
        name in compact for name in ("cast", "castdemo", "aspin", "aspen", "aspindemo", "aspendemo")
    ):
        return True
    return lowered in {"demo", "the demo", "do demo", "run demo", "the video"}


def video_demo_plan() -> Plan:
    beat = 1.8
    return Plan(
        actions=[
            Caption(text="SA KANYA NA", duration=beat),
            Caption(text="EVERYTHING HAPPENS ON DEVICE", duration=beat),
            Caption(text="SIYANG UTUSAN NA", duration=beat),
            Wait(seconds=0.4),
            OpenApp(app="terminal"),
            Wait(seconds=1.4),
            TypeText(text="echo Hello world!", press_enter=True),
            Wait(seconds=0.8),
            Caption(text="CAN ASK IT", duration=beat),
            Caption(text="Sino ang president ng Pilipinas?", duration=beat),
            AskPopup(title="CAST", message=PRESIDENT_MESSAGE),
            Wait(seconds=0.6),
            Caption(text="Ano ang RAM?", duration=beat),
            AskPopup(title="CAST", message=RAM_MESSAGE),
            Wait(seconds=0.5),
            SearchWeb(query="photos of dogs"),
            Wait(seconds=1.3),
            PlaySpotify(query="Back in Black"),
            Wait(seconds=1.5),
            Caption(text="AND THEN NILALAPIT", duration=beat),
            MoveWindow(where="bring_closer"),
            TileWindows(layout="side_by_side"),
            Wait(seconds=0.5),
            Caption(text="NAG SPAWN", duration=beat),
            SpawnWindow(app="notepad"),
            Wait(seconds=0.7),
        ],
        reason="video-demo",
        source="heuristic",
    )
