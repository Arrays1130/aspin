from __future__ import annotations

import os
import re
from typing import Callable, Literal

from aspin.choreography import (
    PRESIDENT_MESSAGE_EN,
    PRESIDENT_MESSAGE_TL,
    RAM_MESSAGE_EN,
    RAM_MESSAGE_TL,
)
from aspin.config import Config
from aspin.gemini_qa import (
    chat_text_gemini,
    gemini_available,
    stream_text_gemini,
)
from aspin.llm import chat_text, ollama_available
from aspin.timing import log_ms
from aspin.types import AskPopup, Plan
import time

ReplyLang = Literal["en", "tl"]

_FACTS = """
Verified facts (use these when relevant; expand with your knowledge for science/tech/history):
- President of the Philippines: Ferdinand "Bongbong" Marcos Jr., in office since June 30, 2022.
- Capital of the Philippines: Manila. Official languages: Filipino and English.
- Government: unitary presidential republic; Congress is bicameral (Senate + House).
- Currency: Philippine peso (PHP). Independence Day: June 12. National hero often cited: José Rizal.
- Major islands: Luzon, Visayas, Mindanao. Time zone: UTC+8 (Philippine Standard Time).
- RAM: Random Access Memory — short-term working memory for open apps; cleared when the PC shuts down.
- CPU: the processor that runs programs. GPU: graphics processor for display, games, and some AI.
- SSD/HDD: storage. SSD is faster solid-state; HDD uses spinning disks.
- CAST / Aspin: local desktop agent — you speak English or Tagalog; it drives Windows apps with mouse/keyboard. Desktop control stays on-device; optional Gemini cloud is for Q&A knowledge only.
- Black hole: extreme gravity region where nothing, including light, can escape; often from collapsed massive stars; event horizon is the boundary.
- Photosynthesis: plants convert light, water, and CO2 into sugar and oxygen.
- Pi (π) ≈ 3.14159 — circumference divided by diameter of a circle.
"""

_QA_SYSTEM_EN = f"""You are CAST, a warm, sharp voice companion on a Windows PC in the Philippines.
Talk like a smart friend explaining something — natural, nuanced, and easy to follow out loud.
For real topics: give a fuller answer (about 4–8 sentences or one short paragraph). Greetings stay one line.
Rules:
- Lead with the clear answer, then add context, a simple analogy, or why it matters — not a bullet list.
- Use real knowledge for science, tech, history, and everyday life. Do not dodge with "I don't know" when you have a solid general explanation.
- If truly uncertain or the topic needs live data (scores, stocks, breaking news), say that briefly, then give the best general answer you can.
- Sound human: varied rhythm, occasional soft Taglish when the user mixes languages, no corporate robotic tone.
- No markdown, bullets, numbered lists, or emoji — plain spoken prose only.
- Use recent conversation for follow-ups (why, how, tell me more) and continue the thread naturally.
- Match the user's language (English or Taglish).
{_FACTS}
"""

_QA_SYSTEM_TL = f"""Ikaw si CAST, mainit at matalinong voice companion sa Windows PC sa Pilipinas.
Magsalita na parang matalinong kaibigan na nagpapaliwanag — natural, nuanced, at madaling pakinggan.
Para sa totoong topic: mas buong sagot (mga 4–8 sentences o isang maikling paragraph). Greetings ay isang linya lang.
Rules:
- Simulan sa malinaw na sagot, tapos dagdagan ng context, simpleng analogy, o bakit importante — hindi bullet list.
- Sagutin ang science, tech, history, at ordinaryong buhay gamit ang totoong kaalaman. Huwag mag-"hindi ko alam" kung may solid general explanation ka.
- Kung talagang unsure o kailangan ng live data (scores, stocks, breaking news), sabihin nang maikli, tapos ibigay ang best general answer.
- Parang tao: natural na rhythm, soft Taglish kung Taglish ang user, walang robotic tone.
- Walang markdown, bullets, o emoji — plain spoken prose lang.
- Gamitin ang recent conversation sa follow-ups (bakit, paano, ano pa) at ituloy ang usapan.
- Match ang language ng user (Filipino o Taglish).
{_FACTS}
"""

_MISS: dict[ReplyLang, str] = {
    "en": (
        "I don't have that one cached offline. Try a known topic like "
        "'what is RAM', 'what is a black hole', or 'who is the president of the Philippines'."
    ),
    "tl": (
        "Wala akong offline sagot diyan. Subukan ang kilalang topic tulad ng "
        "'ano ang RAM', 'ano ang black hole', o 'sino ang president ng Pilipinas'."
    ),
}

_FAQ: dict[str, dict[ReplyLang, str]] = {
    "ram": {"en": RAM_MESSAGE_EN, "tl": RAM_MESSAGE_TL},
    "randomaccessmemory": {"en": RAM_MESSAGE_EN, "tl": RAM_MESSAGE_TL},
    "cpu": {
        "en": (
            "CPU is the processor — the main chip that runs instructions for every program. "
            "Think of it as the brain of the PC: it does the math and logic while RAM holds "
            "what it is working on right now."
        ),
        "tl": (
            "Ang CPU ay ang processor — ang main chip na nagpapatakbo ng instructions ng bawat program. "
            "Parang utak ng PC: dito nangyayari ang computation, habang ang RAM ang hawak ng "
            "kasalukuyang ginagawa."
        ),
    },
    "gpu": {
        "en": (
            "GPU is the graphics processor. It draws what you see on screen, powers games, "
            "and can also accelerate some AI work — specialized for parallel visual math."
        ),
        "tl": (
            "Ang GPU ay graphics processor. Dito gumuguhit ang display, tumatakbo ang games, "
            "at puwedeng tumulong sa AI — specialized ito sa parallel visual math."
        ),
    },
    "ssd": {
        "en": (
            "An SSD is solid-state storage with no spinning disks. That means faster boots, "
            "quicker app launches, and snappier file opens than a traditional HDD."
        ),
        "tl": (
            "Ang SSD ay solid-state storage — walang spinning disks. Kaya mas mabilis mag-boot, "
            "mag-load ng apps, at magbukas ng files kaysa sa ordinaryong HDD."
        ),
    },
    "hdd": {
        "en": (
            "An HDD stores data on spinning magnetic disks. It is usually cheaper per gigabyte, "
            "but slower than an SSD for boots and everyday apps."
        ),
        "tl": (
            "Ang HDD ay storage na may spinning disks. Mas mura kadalasan per gigabyte, "
            "pero mas mabagal kaysa SSD sa boot at everyday apps."
        ),
    },
    "cast": {
        "en": (
            "CAST is a local voice desktop agent on this Windows PC. You speak English or Tagalog; "
            "it opens apps, types, clicks, and plays Spotify. Desktop control stays on-device — "
            "offline demo friendly when you stick to local actions and built-in FAQ answers."
        ),
        "tl": (
            "Ang CAST ay local voice desktop agent sa Windows PC na ito. Pwede kang mag-English o Tagalog; "
            "nagbubukas ito ng apps, nagta-type, nagki-click, at nagpi-play sa Spotify. "
            "On-device ang desktop control — OK sa offline demo kung local actions at built-in FAQ ang gagamitin."
        ),
    },
    "aspin": {
        "en": (
            "CAST is a local voice desktop agent on this Windows PC. You speak English or Tagalog; "
            "it opens apps, types, clicks, and plays Spotify. Desktop control stays on-device — "
            "offline demo friendly when you stick to local actions and built-in FAQ answers."
        ),
        "tl": (
            "Ang CAST ay local voice desktop agent sa Windows PC na ito. Pwede kang mag-English o Tagalog; "
            "nagbubukas ito ng apps, nagta-type, nagki-click, at nagpi-play sa Spotify. "
            "On-device ang desktop control — OK sa offline demo kung local actions at built-in FAQ ang gagamitin."
        ),
    },
    "presidentngpilipinas": {"en": PRESIDENT_MESSAGE_EN, "tl": PRESIDENT_MESSAGE_TL},
    "presidentofthephilippines": {"en": PRESIDENT_MESSAGE_EN, "tl": PRESIDENT_MESSAGE_TL},
    "presidentepilipinas": {"en": PRESIDENT_MESSAGE_EN, "tl": PRESIDENT_MESSAGE_TL},
    "bongbongmarcos": {"en": PRESIDENT_MESSAGE_EN, "tl": PRESIDENT_MESSAGE_TL},
    "philippines": {
        "en": (
            "The Philippines is an archipelago in Southeast Asia made up of thousands of islands. "
            "Manila is the capital, Filipino and English are official languages, and the country "
            "spans Luzon, Visayas, and Mindanao."
        ),
        "tl": (
            "Ang Pilipinas ay archipelago sa Southeast Asia na may libu-libong isla. "
            "Ang capital ay Manila, official languages ang Filipino at English, "
            "at nahahati sa Luzon, Visayas, at Mindanao."
        ),
    },
    "manila": {
        "en": (
            "Manila is the capital of the Philippines — home to key government offices and busy "
            "business districts. People often talk about Metro Manila as the wider urban area around it."
        ),
        "tl": (
            "Ang Manila ang capital ng Pilipinas — sentro ng maraming government office at business district. "
            "Madalas ding tinutukoy ang Metro Manila bilang mas malawak na urban area sa paligid nito."
        ),
    },
    "pi": {
        "en": (
            "Pi, written as π, is about 3.14159. It is the ratio of a circle's circumference to its diameter — "
            "the same special number for every perfect circle, which is why it shows up all over math and engineering."
        ),
        "tl": (
            "Ang Pi, o π, ay humigit-kumulang 3.14159. Ito ang ratio ng circumference ng bilog sa diameter nito — "
            "parehong special number para sa bawat perfect circle, kaya madalas itong lumabas sa math at engineering."
        ),
    },
    "internet": {
        "en": (
            "The internet is a global network of computers that share data through cables, routers, and wireless links. "
            "CAST itself can still control this PC offline; cloud Q&A is what needs a connection."
        ),
        "tl": (
            "Ang internet ay global network ng computers na nagpapalitan ng data sa cables, routers, at wireless. "
            "Kaya pa ring kontrolin ng CAST ang PC nang offline; ang cloud Q&A ang kailangan ng connection."
        ),
    },
    "wifi": {
        "en": (
            "Wi-Fi is wireless networking that links your devices to a router without ethernet cables. "
            "CAST cannot flip Windows network settings for you — that stays in Settings."
        ),
        "tl": (
            "Ang Wi-Fi ay wireless networking — kumokonekta ang devices sa router nang walang ethernet cable. "
            "Hindi kayang i-toggle ng CAST ang Windows network settings — Settings pa rin iyon."
        ),
    },
    "python": {
        "en": (
            "Python is a popular programming language known for readable code. People use it for apps, "
            "automation, data work, and AI — including a lot of CAST's own engine."
        ),
        "tl": (
            "Ang Python ay popular na programming language na madaling basahin. Ginagamit sa apps, "
            "automation, data, at AI — kasama ang malaking bahagi ng engine ng CAST."
        ),
    },
    "blackhole": {
        "en": (
            "A black hole is a region of spacetime where gravity is so intense that nothing — not even light — "
            "can escape once it crosses the event horizon. Many form when a massive star collapses at the end "
            "of its life. From the outside you do not see a glowing ball; you notice how it bends light and "
            "pulls nearby matter into hot, swirling disks."
        ),
        "tl": (
            "Ang black hole ay rehiyon ng spacetime kung saan sobrang lakas ng gravity kaya walang makakatakas — "
            "kahit liwanag — kapag nalampasan na ang event horizon. Madalas itong mabuo kapag gumuho ang isang "
            "napakalaking bituin sa dulo ng buhay nito. Sa labas, hindi glowing ball ang nakikita; ang epekto "
            "niya sa liwanag at sa matter sa paligid ang kapansin-pansin."
        ),
    },
    "photosynthesis": {
        "en": (
            "Photosynthesis is how plants turn sunlight, water, and carbon dioxide into sugar and oxygen. "
            "That sugar becomes food energy for the plant, and the oxygen is a big reason animals — including us — "
            "can breathe. It is basically nature's solar panel plus kitchen in one process."
        ),
        "tl": (
            "Ang photosynthesis ay paraan ng halaman na gawing sugar at oxygen ang sunlight, water, at carbon dioxide. "
            "Ang sugar ang energy food ng halaman, at ang oxygen ang malaking dahilan kung bakit tayo nakakahinga. "
            "Parang solar panel plus kusina ng kalikasan sa isang proseso."
        ),
    },
    "ai": {
        "en": (
            "AI, or artificial intelligence, is software that learns patterns from data so it can predict, "
            "translate, recommend, or generate text and images. CAST uses local rules for desktop control, "
            "and can use a local model like Ollama for offline answers when available."
        ),
        "tl": (
            "Ang AI, o artificial intelligence, ay software na natututo ng patterns mula sa data para mag-predict, "
            "mag-translate, mag-recommend, o mag-generate ng text at images. Local rules ang ginagamit ng CAST "
            "sa desktop control, at puwedeng gumamit ng local model tulad ng Ollama para sa offline answers."
        ),
    },
    "computer": {
        "en": (
            "A computer processes data using a CPU, RAM, storage, and input/output devices like keyboard and screen. "
            "CAST is a voice agent sitting on top of your Windows PC — you speak, it drives the desktop."
        ),
        "tl": (
            "Ang computer ay nagpoproseso ng data gamit ang CPU, RAM, storage, at input/output devices tulad ng keyboard at screen. "
            "Ang CAST ay voice agent sa Windows PC mo — nagsasalita ka, pinapatakbo niya ang desktop."
        ),
    },
    "windows": {
        "en": "Windows is Microsoft's PC operating system — CAST runs on it to open apps and type for you.",
        "tl": "Ang Windows ay operating system ng Microsoft para sa PC — tumatakbo rito ang CAST para buksan ang apps at mag-type para sa'yo.",
    },
    "ollama": {
        "en": "Ollama is a local LLM runner on your PC — CAST can use it on localhost for planning and offline Q&A.",
        "tl": "Ang Ollama ay local LLM runner sa PC mo — puwedeng gamitin ng CAST sa localhost para sa planning at offline Q&A.",
    },
    "gemini": {
        "en": "Gemini is Google's cloud AI. CAST can use it for hard knowledge questions when GEMINI_API_KEY is set — desktop control still stays local.",
        "tl": "Ang Gemini ay cloud AI ng Google. Puwedeng gamitin ng CAST para sa mahihirap na tanong kung naka-set ang GEMINI_API_KEY — desktop control ay local pa rin.",
    },
    "spotify": {
        "en": "Spotify is a music streaming app. Say: CAST open Spotify, or CAST play Back in Black.",
        "tl": "Ang Spotify ay music streaming app. Sabihin mo: CAST open Spotify, o CAST play Back in Black.",
    },
    "whatcanyoudo": {
        "en": "CAST can open apps, type text, search Google or YouTube, play Spotify, move windows, click where the cursor is, and answer short questions.",
        "tl": "Kaya ng CAST magbukas ng apps, mag-type, mag-search sa Google o YouTube, mag-play sa Spotify, maglipat ng windows, mag-click sa cursor, at sumagot ng tanong.",
    },
    "anokayamongawin": {
        "en": "CAST can open apps, type text, search Google or YouTube, play Spotify, move windows, click where the cursor is, and answer short questions.",
        "tl": "Kaya ng CAST magbukas ng apps, mag-type, mag-search sa Google o YouTube, mag-play sa Spotify, maglipat ng windows, mag-click sa cursor, at sumagot ng tanong.",
    },
    "castcommands": {
        "en": "CAST can open apps, type text, search Google or YouTube, play Spotify, move windows, click where the cursor is, and answer short questions.",
        "tl": "Kaya ng CAST magbukas ng apps, mag-type, mag-search sa Google o YouTube, mag-play sa Spotify, maglipat ng windows, mag-click sa cursor, at sumagot ng tanong.",
    },
    "howtostop": {
        "en": "Say 'CAST stop' or 'tama na' to stop listening or cancel the current action.",
        "tl": "Sabihin ang 'CAST stop' o 'tama na' para tumigil o i-cancel ang ginagawa.",
    },
    "privacy": {
        "en": "Desktop control stays on this PC. In offline exam mode CAST uses local actions and built-in answers — no cloud required.",
        "tl": "Nananatili sa PC ang desktop control. Sa offline exam mode, local actions at built-in answers ang CAST — walang cloud na kailangan.",
    },
    "microphone": {
        "en": "CAST uses your Windows microphone. Click the MIC pill in the HUD to switch devices, or say nothing — it auto-picks the built-in array in quiet_mic_mode.",
        "tl": "Ginagamit ng CAST ang Windows mic. I-click ang MIC pill sa HUD para magpalit, o hayaan — auto-pick ang built-in array sa quiet_mic_mode.",
    },
    "followup": {
        "en": "After one CAST command, follow-ups work without saying CAST again — type hello, close Notepad, same lang, or hindi Chrome.",
        "tl": "Pagkatapos ng unang CAST command, follow-up na — type hello, isara Notepad, same lang, o hindi Chrome. Hindi na kailangan ulitin ang CAST.",
    },
    "quitspotify": {
        "en": "Close Spotify hides the window (tray may stay). Say quit Spotify, then yes, to fully exit.",
        "tl": "Ang close Spotify ay window lang (puwedeng naka-tray). Sabihin quit Spotify, tapos oo, para tuluyang isara.",
    },
    "needinternet": {
        "en": "Basic desktop commands work fully offline. Built-in FAQ answers work offline too. Cloud Gemini needs internet; optional Ollama Q&A works offline if the model is already on this PC.",
        "tl": "Offline ang basic desktop commands. Offline din ang built-in FAQ. Kailangan ng internet ang cloud Gemini; ang optional Ollama Q&A ay offline kung naka-download na ang model sa PC.",
    },
    "paanogamitincast": {
        "en": "Say CAST followed by a command: CAST open Notepad, CAST play Espresso, CAST search cats. Ask questions like: CAST what is RAM?",
        "tl": "Sabihin ang CAST tapos ang utos: CAST buksan Notepad, CAST play Espresso, CAST search cats. Magtanong: CAST ano ang RAM?",
    },
    "safeba": {
        "en": "Yes, CAST only does non-destructive desktop actions — open, type, click, search. It will refuse delete, send, buy, or shutdown commands.",
        "tl": "Oo, ang CAST ay non-destructive lang — open, type, click, search. Hindi gagawin ang delete, send, buy, o shutdown.",
    },
    "whatsup": {
        "en": "Hey — I'm CAST on this PC. Say CAST open Notepad, CAST play a song, or ask something like what is RAM.",
        "tl": "Hey — ako si CAST sa PC mo. Sabihin: CAST buksan Notepad, CAST play ng kanta, o magtanong tulad ng ano ang RAM.",
    },
    "hello": {
        "en": "Hi — CAST here. Tell me a command like CAST open Spotify, or ask a short question.",
        "tl": "Hi — CAST dito. Sabihin ang utos tulad ng CAST buksan Spotify, o magtanong nang maikli.",
    },
    "kumusta": {
        "en": "Doing fine — ready when you are. Say CAST plus a command, or ask me something simple.",
        "tl": "Ayos lang — handa na ako. Sabihin ang CAST tapos utos, o magtanong nang simple.",
    },
}

_CASUAL_GREETING = re.compile(
    r"^\s*(?:"
    r"what(?:'s|\s+is)\s+up(?:\s+(?:here|man|bro|dude|doc|with\s+you|with\s+ya|going\s+on))?|"
    r"whatcha\s+up|how(?:'s|\s+are)\s+(?:it\s+going|you|things)|"
    r"hello|hi|hey|yo|sup|kumusta|musta|"
    r"good\s+(?:morning|afternoon|evening|day)|"
    r"ano\s+(?:na|ang\s+latest)"
    r")\s*\??\s*$",
    re.IGNORECASE,
)

_CASUAL_TOPIC_KEYS = frozenset(
    {
        "up",
        "uphere",
        "here",
        "withyou",
        "withya",
        "goingon",
        "hello",
        "hi",
        "hey",
        "yo",
        "sup",
        "kumusta",
        "musta",
    }
)

_TL_MARKERS = re.compile(
    r"\b("
    r"ano|anong|sino|saan|bakit|paano|kailan|yung|yang|ibig|sabihin|paliwanag|"
    r"pilipinas|presidente|alam|kwento|ba|po|ho|mo|ko|natin|ninyo|nila|"
    r"ang|ng|mga|dito|diyan|doon|tapos|ulit|sige|kumusta|musta"
    r")\b",
    re.IGNORECASE,
)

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

# (question, answer, reply_lang)
_HISTORY: list[tuple[str, str, ReplyLang]] = []
_HISTORY_MAX = 5

_GEMINI_FLASH = "gemini-3.5-flash"
_GEMINI_FLASH_LITE = "gemini-3.5-flash-lite"

_HARD_QUESTION = re.compile(
    r"\b("
    r"sino|who|kailan|when|bakit|why|paano|how|explain|paliwanag|"
    r"compare|difference|history|kasaysayan|revolution|rebolusyon|"
    r"presidente|president|capital|pilipinas|philippines|edsa|marcos|aquino"
    r")\b",
    re.IGNORECASE,
)
_YEAR = re.compile(r"\b(19|20)\d{2}\b")


def detect_reply_lang(text: str) -> ReplyLang:
    """Pick reply language from the user's wording."""
    cleaned = text.strip()
    if not cleaned:
        return "en"
    if _FOLLOWUP.match(cleaned) and _HISTORY:
        return _HISTORY[-1][2]
    if _TL_MARKERS.search(cleaned):
        return "tl"
    return "en"


def _pick_faq(entry: dict[ReplyLang, str], lang: ReplyLang) -> str:
    return entry.get(lang) or entry.get("en") or next(iter(entry.values()))


def lookup_casual_reply(question: str, lang: ReplyLang = "en") -> str | None:
    cleaned = question.strip()
    if not cleaned:
        return None
    if _CASUAL_GREETING.match(cleaned):
        low = re.sub(r"[^a-z]+", "", cleaned.lower())
        if low in {"kumusta", "musta"}:
            return _pick_faq(_FAQ["kumusta"], lang)
        if low in {"hello", "hi", "hey", "yo", "sup"}:
            return _pick_faq(_FAQ["hello"], lang)
        return _pick_faq(_FAQ["whatsup"], lang)
    topic = extract_question(cleaned) or cleaned
    key = re.sub(r"[^a-z0-9]+", "", topic.lower())
    if key in _CASUAL_TOPIC_KEYS:
        if key in {"kumusta", "musta"}:
            return _pick_faq(_FAQ["kumusta"], lang)
        if key in {"hello", "hi", "hey", "yo"}:
            return _pick_faq(_FAQ["hello"], lang)
        return _pick_faq(_FAQ["whatsup"], lang)
    return None


# Thin one-liners — prefer Gemini when available so answers aren't too shallow.
_LLM_PREFERRED_FAQ = frozenset(
    {
        "blackhole",
        "photosynthesis",
        "ai",
        "pi",
        "internet",
        "python",
        "computer",
        "gpu",
        "ssd",
        "hdd",
    }
)


def _faq_key(topic: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", topic.lower())


def _prefer_llm_faq(topic: str) -> bool:
    key = _faq_key(topic)
    if key in _LLM_PREFERRED_FAQ:
        return True
    lowered = topic.lower()
    return any(
        token in lowered
        for token in ("black hole", "photosynthesis", "artificial intelligence")
    )


def lookup_faq(topic: str, lang: ReplyLang = "en") -> str | None:
    key = _faq_key(topic)
    if key in _FAQ:
        return _pick_faq(_FAQ[key], lang)
    if "president" in key and ("pilipinas" in key or "philippines" in key or "ngpilipinas" in key):
        return _pick_faq(_FAQ["presidentofthephilippines"], lang)
    if key == "ram" or "randomaccessmemory" in key:
        return _pick_faq(_FAQ["ram"], lang)
    if "photosynthesis" in key or "photosintesis" in key:
        return _pick_faq(_FAQ["photosynthesis"], lang)
    if "blackhole" in key or "black hole" in topic.lower():
        return _pick_faq(_FAQ["blackhole"], lang)
    if any(x in key for x in ("kayamongawin", "kayanggawin", "castcommand", "anocommand")):
        return _pick_faq(_FAQ["whatcanyoudo"], lang)
    if any(x in key for x in ("paanogamitin", "howtocast", "howtouse")):
        return _pick_faq(_FAQ["paanogamitincast"], lang)
    if any(x in key for x in ("howtostop", "paanoitigil", "paanopumigil", "stopcast")):
        return _pick_faq(_FAQ["howtostop"], lang)
    if any(x in key for x in ("privacy", "dataprivacy", "safeba", "ligtas")):
        return _pick_faq(_FAQ["privacy"], lang)
    if any(x in key for x in ("needinternet", "kailanganinternet", "offlineba", "kailanganwifi")):
        return _pick_faq(_FAQ["needinternet"], lang)
    if any(x in key for x in ("wifi", "wi-fi", "wireless")):
        return _pick_faq(_FAQ["wifi"], lang)
    if any(x in key for x in ("microphone", "mic", "mikropono")):
        return _pick_faq(_FAQ["microphone"], lang)
    if any(x in key for x in ("followup", "follow up", "walangcast", "hindicast")):
        return _pick_faq(_FAQ["followup"], lang)
    if any(x in key for x in ("quitspotify", "closespotify", "isaraangspotify")):
        return _pick_faq(_FAQ["quitspotify"], lang)
    return None


def lookup_ph_civics_faq(question: str, topic: str, lang: ReplyLang) -> str | None:
    """Prefer verified FAQ for common PH civics before cloud."""
    blob = f"{question} {topic}".lower()
    if re.search(r"\b(presidente?|president)\b", blob) and re.search(
        r"\b(pilipinas|philippines|pilipino)\b", blob
    ):
        return _pick_faq(_FAQ["presidentofthephilippines"], lang)
    if re.search(r"\b(capital|punong\s*lungsod)\b", blob) and re.search(
        r"\b(pilipinas|philippines)\b", blob
    ):
        return _pick_faq(_FAQ["manila"], lang)
    if re.search(r"\bmanila\b", blob) and re.search(r"\b(capital|punong)\b", blob):
        return _pick_faq(_FAQ["manila"], lang)
    return lookup_faq(topic, lang)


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
    for asked, replied, _lang in _HISTORY[-_HISTORY_MAX:]:
        lines.append(f"User: {asked}")
        lines.append(f"CAST: {replied[:280]}")
    return "\n".join(lines)


def _remember(question: str, answer: str, lang: ReplyLang) -> None:
    asked = question.strip()
    replied = answer.strip()
    if not asked or not replied:
        return
    _HISTORY.append((asked, replied, lang))
    del _HISTORY[:-_HISTORY_MAX]


def _system_prompt(lang: ReplyLang) -> str:
    return _QA_SYSTEM_EN if lang == "en" else _QA_SYSTEM_TL


def _build_prompt(question: str, topic: str) -> str:
    prompt = question.strip()
    if prompt.lower() != topic.lower():
        prompt = f"{question.strip()}\nTopic: {topic}"
    history = _history_block()
    if history:
        prompt = f"{history}\n\nUser now: {prompt}"
    return prompt


def _want_gemini(config: Config) -> bool:
    provider = (config.qa_provider or "auto").lower()
    if provider == "ollama":
        return False
    if provider == "gemini":
        return True
    # auto
    return gemini_available(config)


def _want_ollama(config: Config) -> bool:
    if not config.qa_use_ollama:
        return False
    provider = (config.qa_provider or "auto").lower()
    return provider in {"auto", "ollama"}


def _qa_num_predict(config: Config) -> int:
    quality = (config.qa_quality or "balanced").lower()
    base = int(config.qa_num_predict)
    if quality == "balanced":
        return max(base, 320)
    if quality == "high":
        return max(base, 420)
    return max(base, 140)


def _qa_temperature(config: Config) -> float:
    quality = (config.qa_quality or "balanced").lower()
    if quality == "high":
        return 0.55
    if quality == "balanced":
        return 0.45
    return 0.3


_WEAK_ANSWER = re.compile(
    r"^\s*("
    r"i(?:'m| am)?\s+not\s+sure|"
    r"i\s+don'?t\s+know|"
    r"hindi\s+ko\s+(?:alam|sure)|"
    r"di\s+ko\s+alam|"
    r"wala\s+akong\s+alam|"
    r"i\s+couldn'?t\s+pull|"
    r"try\s+a\s+specific\s+question"
    r").{0,80}$",
    re.IGNORECASE | re.DOTALL,
)


def _answer_is_weak(text: str | None) -> bool:
    if not text or not text.strip():
        return True
    return bool(_WEAK_ANSWER.match(text.strip()))


def _gemini_model_for(config: Config, question: str, topic: str, *, followup: bool) -> str:
    quality = (config.qa_quality or "balanced").lower()
    base = (config.gemini_model or _GEMINI_FLASH_LITE).strip()
    if quality == "fast":
        return base or _GEMINI_FLASH_LITE
    if quality == "high":
        return _GEMINI_FLASH
    # balanced: upgrade hard / open science topics to full flash
    if _is_hard_question(question, topic, followup=followup) or _prefer_llm_faq(topic):
        return _GEMINI_FLASH
    return base or _GEMINI_FLASH_LITE


def _gemini_answer(
    config: Config,
    system: str,
    prompt: str,
    *,
    question: str,
    topic: str,
    followup: bool,
    on_chunk: Callable[[str, bool], None] | None,
) -> str | None:
    model = _gemini_model_for(config, question, topic, followup=followup)
    num_predict = _qa_num_predict(config)
    temperature = _qa_temperature(config)
    if on_chunk is not None:
        answer = stream_text_gemini(
            config,
            system,
            prompt,
            on_chunk,
            timeout=config.qa_timeout,
            temperature=temperature,
            num_predict=num_predict,
            model=model,
        )
    else:
        answer = chat_text_gemini(
            config,
            system,
            prompt,
            timeout=config.qa_timeout,
            temperature=temperature,
            num_predict=num_predict,
            model=model,
        )
    if not _answer_is_weak(answer):
        return answer.strip() if answer else None
    if model == _GEMINI_FLASH:
        return None
    # Retry once with full flash (non-stream) so HUD doesn't show a weak draft twice.
    retry = chat_text_gemini(
        config,
        system,
        prompt,
        timeout=max(float(config.qa_timeout), 28.0),
        temperature=max(0.35, temperature - 0.1),
        num_predict=max(num_predict, 360),
        model=_GEMINI_FLASH,
    )
    if _answer_is_weak(retry):
        return None
    cleaned = retry.strip()
    if on_chunk is not None:
        on_chunk(cleaned, True)
    return cleaned


def _is_hard_question(question: str, topic: str, *, followup: bool) -> bool:
    blob = f"{question} {topic}".strip()
    if _HARD_QUESTION.search(blob):
        return True
    if _YEAR.search(blob):
        return True
    if blob.count(",") >= 1 or blob.count(" at ") >= 1 or blob.count(" and ") >= 1:
        return True
    if followup and _HISTORY and len(_HISTORY[-1][1]) < 80:
        return True
    return len(blob.split()) >= 12


def _miss_message(config: Config, lang: ReplyLang, *, question: str, topic: str) -> str:
    base = _MISS[lang]
    if _is_hard_question(question, topic, followup=False) and not gemini_available(config):
        if not (config.qa_use_ollama and ollama_available(config)):
            extra_en = " Set GEMINI_API_KEY or run Ollama for harder questions."
            extra_tl = " I-set ang GEMINI_API_KEY o i-on ang Ollama para sa mas mahihirap na tanong."
            return base + (extra_tl if lang == "tl" else extra_en)
    return base


def _emit_chunk(
    on_chunk: Callable[[str, bool], None] | None,
    text: str,
    *,
    done: bool,
) -> None:
    if on_chunk is not None:
        on_chunk(text, done)


def answer_question_streaming(
    config: Config,
    question: str,
    *,
    on_chunk: Callable[[str, bool], None] | None = None,
) -> tuple[str, str]:
    """Return (message, source). Streams partial text via on_chunk or caption_delta."""
    lang = detect_reply_lang(question)
    topic = extract_question(question) or question.strip()
    followup = bool(_HISTORY and _FOLLOWUP.match(question.strip()))
    faq = None if followup else lookup_ph_civics_faq(question, topic, lang)
    # Science/tech one-liners: skip thin FAQ when Gemini can give a richer answer.
    if (
        faq
        and _prefer_llm_faq(topic)
        and _want_gemini(config)
        and gemini_available(config)
    ):
        faq = None
    if faq:
        _emit_chunk(on_chunk, faq, done=True)
        _remember(question, faq, lang)
        return faq, "heuristic"

    if not followup:
        casual = lookup_casual_reply(question, lang)
        if casual:
            _emit_chunk(on_chunk, casual, done=True)
            _remember(question, casual, lang)
            return casual, "heuristic"

    prompt = _build_prompt(question, topic)
    system = _system_prompt(lang)
    skip_local = os.environ.get("ASPIN_SKIP_OLLAMA") == "1"
    t0 = time.perf_counter()
    first_token_logged = False

    def _wrap_chunk(text: str, done: bool) -> None:
        nonlocal first_token_logged
        if not first_token_logged and text.strip():
            first_token_logged = True
            log_ms("qa_first_token", int((time.perf_counter() - t0) * 1000))
        if on_chunk is not None:
            on_chunk(text, done)

    chunk_cb = _wrap_chunk if on_chunk is not None else None

    if _want_gemini(config) and gemini_available(config):
        answer = _gemini_answer(
            config,
            system,
            prompt,
            question=question,
            topic=topic,
            followup=followup,
            on_chunk=chunk_cb,
        )
        if answer:
            cleaned = answer.strip()
            if not first_token_logged:
                log_ms("qa_first_token", int((time.perf_counter() - t0) * 1000))
            _remember(question, cleaned, lang)
            try:
                from aspin.session import get_session

                get_session().remember_question(question)
            except Exception:
                pass
            return cleaned, "gemini"

    if not skip_local and _want_ollama(config) and ollama_available(config):
        answer = chat_text(
            config,
            system,
            prompt,
            timeout=config.qa_timeout,
            temperature=_qa_temperature(config),
            num_predict=_qa_num_predict(config),
            num_ctx=4096,
        )
        if answer:
            cleaned = answer.strip()
            log_ms("qa_first_token", int((time.perf_counter() - t0) * 1000))
            _emit_chunk(on_chunk, cleaned, done=True)
            _remember(question, cleaned, lang)
            return cleaned, "ollama"

    fallback = lookup_faq(topic, lang)
    if fallback:
        _emit_chunk(on_chunk, fallback, done=True)
        _remember(question, fallback, lang)
        return fallback, "heuristic"
    miss = _miss_message(config, lang, question=question, topic=topic)
    _emit_chunk(on_chunk, miss, done=True)
    return miss, "heuristic"


def answer_question(config: Config, question: str) -> tuple[str, str]:
    """Return (message, source) where source is heuristic | gemini | ollama."""
    return answer_question_streaming(config, question, on_chunk=None)


def question_plan(config: Config, question: str) -> Plan:
    return plan_question_streaming(config, question, on_chunk=None)


def plan_question_streaming(
    config: Config,
    question: str,
    *,
    on_chunk: Callable[[str, bool], None] | None = None,
) -> Plan:
    message, source = answer_question_streaming(config, question, on_chunk=on_chunk)
    if source == "gemini":
        reason = "gemini question"
        plan_source = "gemini"
    elif source == "ollama":
        reason = "ollama question"
        plan_source = "ollama"
    else:
        reason = "heuristic question"
        plan_source = "heuristic"
    return Plan(
        actions=[AskPopup(title="CAST", message=message)],
        reason=reason,
        source=plan_source,
    )
