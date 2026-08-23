from __future__ import annotations

import os
import re

from aspin.choreography import PRESIDENT_MESSAGE, RAM_MESSAGE
from aspin.config import Config
from aspin.llm import chat_text, ollama_available
from aspin.types import AskPopup, Plan

_QA_SYSTEM = """You are CAST, a sharp local assistant on a Windows PC in the Philippines.
Answer in natural Taglish (simple English + Tagalog). Sound helpful, not robotic.
Rules:
- Be accurate. Prefer well-known facts. If unsure, say so clearly in one short line, then give the best known answer.
- Never invent live sports scores, stock prices, election results, or today's news.
- 2-5 short sentences. No markdown, no bullets, no emoji.
- Use recent conversation if the user follows up (bakit, paano, ano pa).
Verified facts (use these when relevant):
- President of the Philippines: Ferdinand "Bongbong" Marcos Jr., in office since June 30, 2022.
- Capital of the Philippines: Manila. Official languages: Filipino and English.
- RAM: Random Access Memory — short-term working memory for open apps; cleared when the PC shuts down.
- CPU: the processor that runs programs. GPU: graphics processor for display, games, and some AI.
- SSD/HDD: storage. SSD is faster solid-state; HDD uses spinning disks.
- CAST / Aspin: local offline desktop agent — you speak English or Tagalog; it drives Windows apps with mouse/keyboard. No cloud API keys for core control.
- Photosynthesis: plants convert light, water, and CO2 into sugar and oxygen.
- Pi (π) ≈ 3.14159 — circumference divided by diameter of a circle.
"""

_FAQ: dict[str, str] = {
    "ram": RAM_MESSAGE,
    "randomaccessmemory": RAM_MESSAGE,
    "cpu": "CPU is the processor — yung chip na nagpapatakbo ng programs sa PC mo.",
    "gpu": "GPU is the graphics processor — for display, games, and some AI work.",
    "ssd": "SSD (Solid State Drive) ay mabilis na storage na walang moving parts — mas madaling mag-boot at mag-load ng apps kaysa HDD.",
    "hdd": "HDD (Hard Disk Drive) ay storage na may spinning disks — mas mura per GB, pero mas mabagal kaysa SSD.",
    "cast": "CAST is a local desktop agent. You speak English or Tagalog; it drives this PC offline — opens apps, types, clicks. Walang cloud API key.",
    "aspin": "CAST is a local desktop agent. You speak English or Tagalog; it drives this PC offline — opens apps, types, clicks. Walang cloud API key.",
    "presidentngpilipinas": PRESIDENT_MESSAGE,
    "presidentofthephilippines": PRESIDENT_MESSAGE,
    "presidentepilipinas": PRESIDENT_MESSAGE,
    "bongbongmarcos": PRESIDENT_MESSAGE,
    "philippines": (
        "Ang Pilipinas ay isang archipelago sa Southeast Asia, capital Manila, "
        "official languages Filipino at English."
    ),
    "manila": "Manila ang capital city ng Pilipinas — sentro ng gobyerno at maraming business district.",
    "pi": "Pi (π) is roughly 3.14159 — ratio ng circumference ng circle sa diameter nito.",
    "internet": (
        "Ang internet ay global network ng computers na nagpapalitan ng data "
        "through routers, cables, at wireless links."
    ),
    "wifi": "Wi-Fi is wireless networking — connects devices to a router without cables.",
    "python": "Python is a popular programming language — madaling basahin, ginagamit sa apps, AI, at automation.",
    "blackhole": "A black hole is a region of spacetime where gravity is so strong that nothing, even light, can escape.",
    "photosynthesis": (
        "Photosynthesis ay proseso ng plants: ginagamit ang light, water, at CO2 "
        "para gumawa ng sugar at oxygen."
    ),
    "ai": "AI (artificial intelligence) ay software na natututo mula sa data para mag-predict, mag-translate, o mag-generate ng text at images.",
    "computer": "A computer processes data using CPU, RAM, storage, and input/output devices — CAST ay agent sa Windows PC mo.",
    "windows": "Windows is Microsoft's PC operating system — CAST ay tumatakbo rito para buksan ang apps at mag-type para sa'yo.",
    "ollama": "Ollama ay local LLM runner sa PC mo — CAST gumagamit nito sa localhost para sa planning at Q&A, hindi cloud.",
    "spotify": "Spotify is a music streaming app. Sabihin mo: CAST open Spotify, o CAST play Back in Black.",
}

_COMMAND_VERB = re.compile(
    r"\b(open|opens|buksan|launch|start|play|patugtog|type|i-?type|move|ilipat|"
    r"click|scroll|paste|close|isara|focus|snap|maximize|minimize|spawn|tile|ilapit|demo)\b",
    re.IGNORECASE,
)

_FOLLOWUP = re.compile(
    r"^\s*(bakit|why|paano|how|ano pa|sige pa|and then|tapos|ulit|again)\s*\??\s*$",
    re.IGNORECASE,
)

_QUESTION_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        r"^\s*(?:what(?:'s| is| are)|ano(?:ng)?(?:\s+ba)?(?:\s+(?:ang|yung|yang))?|"
        r"sino(?:\s+(?:ang|yung))?|"
        r"who(?:'s| is|'re| are)|explain|paliwanag(?:\s+mo)?(?:\s+(?:ang|yung))?|"
        r"alam mo ba(?:\s+(?:kung|ang|yung))?|kwento(?:\s+mo)?(?:\s+(?:tungkol sa|about))?|"
        r"sabihin(?:\s+mo)?(?:\s+(?:nga|naman))?|tell me about|tell me(?: a)?|"
        r"describe|define|difference between|"
        r"paano|how(?: do| does| to| can)?|bakit|why|kailan|when|saan|where)\s+(?P<q>.+?)\s*\??\s*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?:ibig sabihin|meaning)\s+(?:ng|of)\s+(?P<q>.+?)\s*\??\s*$",
        re.IGNORECASE,
    ),
    re.compile(
        r"^\s*(?P<q>.+?)\s+(?:ba|po|ho)\s*\?\s*$",
        re.IGNORECASE,
    ),
    re.compile(r"^\s*(?P<q>.+\?)\s*$"),
]

_HISTORY: list[tuple[str, str]] = []
_HISTORY_MAX = 3


def lookup_faq(topic: str) -> str | None:
    key = re.sub(r"[^a-z0-9]+", "", topic.lower())
    if key in _FAQ:
        return _FAQ[key]
    if "president" in key and ("pilipinas" in key or "philippines" in key or "ngpilipinas" in key):
        return PRESIDENT_MESSAGE
    if key == "ram" or "randomaccessmemory" in key:
        return RAM_MESSAGE
    if "photosynthesis" in key or "photosintesis" in key:
        return _FAQ["photosynthesis"]
    if "blackhole" in key or "black hole" in topic.lower():
        return _FAQ["blackhole"]
    return None


def extract_question(text: str) -> str | None:
    cleaned = text.strip()
    if not cleaned:
        return None
    if _HISTORY and _FOLLOWUP.match(cleaned):
        return _HISTORY[-1][0]
    for pattern in _QUESTION_PATTERNS:
        match = pattern.match(cleaned)
        if match:
            question = (match.group("q") if "q" in match.groupdict() else match.group(0)).strip()
            question = question.strip("?").strip()
            if len(question) >= 2:
                return question
    if cleaned.endswith("?") and len(cleaned) >= 4 and not _COMMAND_VERB.search(cleaned):
        return cleaned.strip("?").strip()
    return None


def is_knowledge_question(text: str) -> bool:
    if _COMMAND_VERB.search(text):
        return False
    if extract_question(text) is not None:
        return True
    return bool(_HISTORY and _FOLLOWUP.match(text.strip()))


def _history_block() -> str:
    if not _HISTORY:
        return ""
    lines = ["Recent conversation:"]
    for asked, replied in _HISTORY[-_HISTORY_MAX:]:
        lines.append(f"User: {asked}")
        lines.append(f"CAST: {replied[:280]}")
    return "\n".join(lines)


def _remember(question: str, answer: str) -> None:
    asked = question.strip()
    replied = answer.strip()
    if not asked or not replied:
        return
    _HISTORY.append((asked, replied))
    del _HISTORY[:-_HISTORY_MAX]


def answer_question(config: Config, question: str) -> tuple[str, str]:
    """Return (message, source) where source is 'heuristic' or 'ollama'."""
    topic = extract_question(question) or question.strip()
    followup = bool(_HISTORY and _FOLLOWUP.match(question.strip()))
    faq = None if followup else lookup_faq(topic)
    if faq:
        _remember(question, faq)
        return faq, "heuristic"

    skip_ollama = os.environ.get("ASPIN_SKIP_OLLAMA") == "1"
    if not skip_ollama and config.qa_use_ollama and ollama_available(config):
        prompt = question.strip()
        if prompt.lower() != topic.lower():
            prompt = f"{question.strip()}\nTopic: {topic}"
        history = _history_block()
        if history:
            prompt = f"{history}\n\nUser now: {prompt}"
        answer = chat_text(
            config,
            _QA_SYSTEM,
            prompt,
            timeout=config.qa_timeout,
            temperature=0.15,
            num_predict=config.qa_num_predict,
            num_ctx=4096,
        )
        if answer:
            cleaned = answer.strip()
            _remember(question, cleaned)
            return cleaned, "ollama"

    fallback = lookup_faq(re.sub(r"[^a-z0-9]+", "", topic.lower()))
    if fallback:
        _remember(question, fallback)
        return fallback, "heuristic"
    miss = (
        "Hindi ako sure sa sagot na 'yan offline. "
        "Siguraduhing naka-on ang Ollama, o subukan: CAST open browser tapos hanapin mo sa Google."
    )
    return miss, "heuristic"


def question_plan(config: Config, question: str) -> Plan:
    message, source = answer_question(config, question)
    return Plan(
        actions=[AskPopup(title="CAST", message=message)],
        reason="heuristic question" if source == "heuristic" else "ollama question",
        source=source if source in {"ollama", "heuristic"} else "heuristic",
    )
