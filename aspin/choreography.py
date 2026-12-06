from __future__ import annotations

import re

from aspin.types import (
    AskPopup,
    Caption,
    MoveWindow,
    OpenApp,
    Plan,
    PlaySpotify,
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

RAM_MESSAGE_EN = (
    "RAM is Random Access Memory — the short-term working memory of your PC. "
    "Open apps live there so the CPU can reach them quickly, and that contents clears "
    "when you shut the computer down. More RAM usually means smoother multitasking."
)

RAM_MESSAGE_TL = (
    "Ang RAM ay Random Access Memory — short-term working memory ng PC. "
    "Dito naka-store ang open apps para mabilis ma-access ng CPU, at nawawala ito "
    "kapag na-off ang computer. Mas maraming RAM, mas smooth kadalasan ang multitasking."
)

# Demo captions keep a clear spoken line (Tagalog-leaning Taglish OK for video demo).
RAM_MESSAGE = RAM_MESSAGE_TL

PRESIDENT_MESSAGE_EN = (
    "The President of the Philippines is Ferdinand \"Bongbong\" Marcos Jr. "
    "He has been in office since June 30, 2022. "
    "The President is the head of state and government."
)

PRESIDENT_MESSAGE_TL = (
    "Ang Presidente ng Pilipinas ay si Ferdinand \"Bongbong\" Marcos Jr. "
    "Nanungkulan siya simula Hunyo 30, 2022. "
    "Siya ang pinuno ng estado at ng gobyerno."
)

PRESIDENT_MESSAGE = PRESIDENT_MESSAGE_TL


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
    beat = 1.35
    return Plan(
        actions=[
            Caption(text="SA KANYA NA", duration=beat),
            Caption(text="EVERYTHING HAPPENS ON DEVICE", duration=beat),
            Caption(text="SIYANG UTUSAN NA", duration=beat),
            Wait(seconds=0.25),
            OpenApp(app="terminal"),
            Wait(seconds=1.0),
            TypeText(text="echo Hello world!", press_enter=True),
            Wait(seconds=0.55),
            Caption(text="CAN ASK IT", duration=beat),
            Caption(text="Sino ang president ng Pilipinas?", duration=beat),
            AskPopup(title="CAST", message=PRESIDENT_MESSAGE),
            Wait(seconds=0.4),
            Caption(text="Ano ang RAM?", duration=beat),
            AskPopup(title="CAST", message=RAM_MESSAGE),
            Wait(seconds=0.35),
            Caption(text="Ano ang black hole?", duration=beat),
            AskPopup(
                title="CAST",
                message=(
                    "Ang black hole ay rehiyon ng spacetime kung saan sobrang lakas ng gravity "
                    "kaya walang makakatakas — kahit liwanag — kapag nalampasan na ang event horizon."
                ),
            ),
            Wait(seconds=0.45),
            PlaySpotify(query="Back in Black"),
            Wait(seconds=1.1),
            Caption(text="AND THEN NILALAPIT", duration=beat),
            MoveWindow(where="bring_closer"),
            TileWindows(layout="side_by_side"),
            Wait(seconds=0.35),
            Caption(text="NAG SPAWN", duration=beat),
            SpawnWindow(app="notepad"),
            Wait(seconds=0.5),
        ],
        reason="video-demo",
        source="heuristic",
    )
