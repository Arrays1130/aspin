from __future__ import annotations

import re

_FILLERS = re.compile(
    r"\b("
    r"um+|uh+|ah+|er+|please|paki|"
    r"can you|could you|would you|"
    r"i want you to|i need you to|i would like you to|"
    r"gusto ko(?:ng)?(?:\s+sana)?|"
    r"pwede mo bang|pwede bang|hey"
    r")\b",
    re.IGNORECASE,
)
_TRAILING_PUNCT = re.compile(r"[.!?،,]+$")
_TRAILING_POLITE = re.compile(r"\s+(?:po|ho|naman|lang|na|pls|please)\s*$", re.IGNORECASE)
_PERIOD_WORD = re.compile(r"\b(period|full stop|dot)\b", re.IGNORECASE)
_THE_APP = re.compile(
    r"\b(?:the|ang|yung|si)\s+(terminal|notepad|browser|spotify|chrome|edge|word|excel|outlook|photos)\b",
    re.IGNORECASE,
)
_WAKE_NAME = re.compile(
    r"\b(caste|cass|kast|kass|kask|cost|cussed|cuss|kas|casted)\b",
    re.IGNORECASE,
)
_WAKE = re.compile(
    r"^(?:(?:hey|ok|okay|yo|uy)\s+)*(?:cast|caste|cass|kast|kass|kask|aspin|aspen|cost|cussed|casted)\b[\s,.:\-]*",
    re.IGNORECASE,
)
_WAKE_TRAIL = re.compile(
    r"[\s,.:\-]+\b(?:cast|caste|cass|kast|kass|kask|cost|cussed|casted)\s*$",
    re.IGNORECASE,
)
_TAGALOG_FORMS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\banong\b", re.I), "ano ang"),
    (re.compile(r"\bano ng\b", re.I), "ano ang"),
    (re.compile(r"\bano ung\b", re.I), "ano ang"),
    (re.compile(r"\bano yung\b", re.I), "ano ang"),
    (re.compile(r"\bsinong\b", re.I), "sino ang"),
    (re.compile(r"\bsino ng\b", re.I), "sino ang"),
    (re.compile(r"\bsino yung\b", re.I), "sino ang"),
    (re.compile(r"\bfilipinas\b", re.I), "pilipinas"),
    (re.compile(r"\bphilippines\b", re.I), "pilipinas"),
]
_REPAIRS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bpillow world\b", re.I), "hello world"),
    (re.compile(r"\bhello word\b", re.I), "hello world"),
    (re.compile(r"\bhelloworld\b", re.I), "hello world"),
    (re.compile(r"\bhormonal\b", re.I), "terminal"),
    (re.compile(r"\bterminator\b", re.I), "terminal"),
    (re.compile(r"\bterminally\b", re.I), "terminal"),
    (re.compile(r"\btermnal\b", re.I), "terminal"),
    (re.compile(r"\btermine\b", re.I), "terminal"),
    (re.compile(r"\bterminl\b", re.I), "terminal"),
    (re.compile(r"\bterminal window\b", re.I), "terminal"),
    (re.compile(r"\bthe terminal\b", re.I), "terminal"),
    (re.compile(r"\b(curser|kursor|kurser|korsor)\b", re.I), "cursor"),
    (re.compile(r"\b(elipat|e\s+lipat|a\s+lipat|i\s+lipat)\b", re.I), "ilipat"),
    (re.compile(r"\b(lipat mo|ilipat mo)\b", re.I), "ilipat"),
    (re.compile(r"\b(totok|naka\s+tutuk|naka\s+tutok)\b", re.I), "tutok"),
    (re.compile(r"\b(mufre|muvre|mofe|emove|e-move|imove)\b", re.I), "move"),
    (re.compile(r"\be\s+move\b", re.I), "move"),
    (re.compile(r"\b(tutuk|tutoc|tutok)\b", re.I), "tutok"),
    (re.compile(r"\bto tok\b", re.I), "tutok"),
    (re.compile(r"\b(detto|deeto|deto)\b", re.I), "dito"),
    (re.compile(r"\b(yong|young)\b", re.I), "yung"),
    (re.compile(r"\bope\b", re.I), "open"),
    (re.compile(r"\bopin\b", re.I), "open"),
    (re.compile(r"\bopen up\b", re.I), "open"),
    (re.compile(r"\bnote pad\b", re.I), "notepad"),
    (re.compile(r"\bnotes pad\b", re.I), "notepad"),
    (re.compile(r"\bnot pad\b", re.I), "notepad"),
    (re.compile(r"\bnote bad\b", re.I), "notepad"),
    (re.compile(r"\bgoogle fotos\b", re.I), "google photos"),
    (re.compile(r"\bback in blk\b", re.I), "back in black"),
    (re.compile(r"\bback n black\b", re.I), "back in black"),
    (re.compile(r"\banong ram\b", re.I), "ano ang ram"),
    (re.compile(r"\bspot if i\b", re.I), "spotify"),
    (re.compile(r"\bspot ify\b", re.I), "spotify"),
    (re.compile(r"\bspoti fy\b", re.I), "spotify"),
    (re.compile(r"\bspot a fy\b", re.I), "spotify"),
    (re.compile(r"\bspotted fly\b", re.I), "spotify"),
    (re.compile(r"\bspot defy\b", re.I), "spotify"),
    (re.compile(r"\bbutify\b", re.I), "spotify"),
    (re.compile(r"\bspotfy\b", re.I), "spotify"),
    (re.compile(r"\bbook some\b", re.I), "buksan"),
    (re.compile(r"\bbook sung\b", re.I), "buksan"),
    (re.compile(r"\bbaking black\b", re.I), "back in black"),
    (re.compile(r"\bbacking black\b", re.I), "back in black"),
    (re.compile(r"\bbacon black\b", re.I), "back in black"),
    (re.compile(r"\bbag in black\b", re.I), "back in black"),
    (re.compile(r"\bdye with a smile\b", re.I), "die with a smile"),
    (re.compile(r"\bdiet with a smile\b", re.I), "die with a smile"),
    (re.compile(r"\bdie with smile\b", re.I), "die with a smile"),
    (re.compile(r"\bexpresso\b", re.I), "espresso"),
    (re.compile(r"\ba spresso\b", re.I), "espresso"),
    (re.compile(r"\bopen a spotify\b", re.I), "open spotify"),
    (re.compile(r"\bthe spotify\b", re.I), "spotify"),
    (re.compile(r"\basong\b", re.I), "a song"),
    (re.compile(r"\byou tube\b", re.I), "youtube"),
    (re.compile(r"\byou\s+toob\b", re.I), "youtube"),
    (re.compile(r"\bvs code\b", re.I), "vscode"),
    (re.compile(r"\bcalcu\b", re.I), "calculator"),
    (re.compile(r"\bcalculator app\b", re.I), "calculator"),
    (re.compile(r"\bdimo\b", re.I), "demo"),
    (re.compile(r"\bopens\b", re.I), "open"),
    (re.compile(r"\bbook sun\b", re.I), "buksan"),
    (re.compile(r"\bbook san\b", re.I), "buksan"),
    (re.compile(r"\bbuxan\b", re.I), "buksan"),
    (re.compile(r"\bvuxan\b", re.I), "buksan"),
    (re.compile(r"\bbuksan mo ang\b", re.I), "buksan"),
    (re.compile(r"\bbuksan mo yung\b", re.I), "buksan"),
    (re.compile(r"\bhanap in\b", re.I), "hanapin"),
    (re.compile(r"\bhanap en\b", re.I), "hanapin"),
    (re.compile(r"\bhanapin mo\b", re.I), "hanapin"),
    (re.compile(r"\bmag hanap\b", re.I), "hanapin"),
    (re.compile(r"\bmaghanap\b", re.I), "hanapin"),
    (re.compile(r"\bpatugtog\b", re.I), "patugtog"),
    (re.compile(r"\bpa tugtog\b", re.I), "patugtog"),
    (re.compile(r"\bpatugtugin\b", re.I), "patugtog"),
    (re.compile(r"\btugtog\b", re.I), "patugtog"),
    (re.compile(r"\bback in black\b", re.I), "back in black"),
    (re.compile(r"\bsagip\b", re.I), "sagip"),
    (re.compile(r"\bsaggip\b", re.I), "sagip"),
    (re.compile(r"\bmicrosoft word\b", re.I), "word"),
    (re.compile(r"\bms word\b", re.I), "word"),
    (re.compile(r"\bnote pad\b", re.I), "notepad"),
    (re.compile(r"\bnote bad\b", re.I), "notepad"),
    (re.compile(r"\btipe\b", re.I), "type"),
    (re.compile(r"\btayp\b", re.I), "type"),
    (re.compile(r"\bi type\b", re.I), "i-type"),
    (re.compile(r"\bi-type mo\b", re.I), "i-type"),
    (re.compile(r"\bisulat\b", re.I), "type"),
    (re.compile(r"\bi-sulat\b", re.I), "type"),
    (re.compile(r"\bisulat mo\b", re.I), "type"),
    (re.compile(r"\bfokus\b", re.I), "focus"),
    (re.compile(r"\bfocus sa\b", re.I), "focus"),
    (re.compile(r"\bscroll down\b", re.I), "scroll down"),
    (re.compile(r"\bscroll up\b", re.I), "scroll up"),
    (re.compile(r"\bmute\b", re.I), "mute"),
    (re.compile(r"\bisara\b", re.I), "close"),
    (re.compile(r"\bisara mo\b", re.I), "close"),
    (re.compile(r"\bi close\b", re.I), "close"),
    (re.compile(r"\bms excel\b", re.I), "excel"),
    (re.compile(r"\bklik\b", re.I), "click"),
    (re.compile(r"\bclic\b", re.I), "click"),
    (re.compile(r"\bclick dito\b", re.I), "click dito"),
    (re.compile(r"\bi click\b", re.I), "click"),
    (re.compile(r"\bpeyst\b", re.I), "paste"),
    (re.compile(r"\bidikit\b", re.I), "paste"),
    (re.compile(r"\bmaksimize\b", re.I), "maximize"),
    (re.compile(r"\bmaximise\b", re.I), "maximize"),
    (re.compile(r"\bminimise\b", re.I), "minimize"),
    (re.compile(r"\bitago\b", re.I), "minimize"),
    (re.compile(r"\bi maximize\b", re.I), "maximize"),
    (re.compile(r"\bi minimize\b", re.I), "minimize"),
    (re.compile(r"\bgoogle chrome\b", re.I), "chrome"),
    (re.compile(r"\bfile explorer\b", re.I), "explorer"),
    (re.compile(r"\bwindows explorer\b", re.I), "explorer"),
    (re.compile(r"\bcommand prompt\b", re.I), "terminal"),
    (re.compile(r"\bcmd prompt\b", re.I), "terminal"),
    (re.compile(r"\bwifi\b", re.I), "wi-fi"),
    (re.compile(r"\bwi fi\b", re.I), "wi-fi"),
    (re.compile(r"\brandom access memory\b", re.I), "ram"),
    (re.compile(r"\bpresidente ng pilipinas\b", re.I), "president ng pilipinas"),
    (re.compile(r"\bpresident of the philippines\b", re.I), "president ng pilipinas"),
    (re.compile(r"\bulitin mo\b", re.I), "ulitin"),
    (re.compile(r"\bgawin mo ulit\b", re.I), "ulitin"),
    (re.compile(r"\bdo it again\b", re.I), "ulitin"),
    (re.compile(r"\bpumunta sa\b", re.I), "focus"),
    (re.compile(r"\blipat sa\b", re.I), "focus"),
    (re.compile(r"\bbalik sa\b", re.I), "focus"),
    (re.compile(r"\btahimik\b", re.I), "mute"),
    (re.compile(r"\blakasan\b", re.I), "volume up"),
    (re.compile(r"\bhinaan\b", re.I), "volume down"),
    (re.compile(r"\btaasan volume\b", re.I), "volume up"),
    (re.compile(r"\bbabaan volume\b", re.I), "volume down"),
    (re.compile(r"\bsearch for\b", re.I), "search"),
    (re.compile(r"\blook up\b", re.I), "search"),
    (re.compile(r"\bgoogle search\b", re.I), "search"),
    (re.compile(r"\bhanapin sa google\b", re.I), "hanapin"),
    (re.compile(r"\bor wi-?fi\b", re.I), "ano ang wi-fi"),
    (re.compile(r"\bor wifi\b", re.I), "ano ang wifi"),
    (re.compile(r"\bplay on spotify\b", re.I), "play"),
    (re.compile(r"\bpatugtog sa spotify\b", re.I), "patugtog"),
]


def cleanup_transcript(text: str) -> str:
    cleaned = text.strip().strip("\"'")
    cleaned = _PERIOD_WORD.sub("", cleaned)
    cleaned = _WAKE_NAME.sub("cast", cleaned)
    for pattern, replacement in _TAGALOG_FORMS:
        cleaned = pattern.sub(replacement, cleaned)
    for pattern, replacement in _REPAIRS:
        cleaned = pattern.sub(replacement, cleaned)
    cleaned = _WAKE.sub("", cleaned)
    cleaned = _WAKE_TRAIL.sub("", cleaned)
    cleaned = _FILLERS.sub(" ", cleaned)
    cleaned = _THE_APP.sub(r"\1", cleaned)
    cleaned = re.sub(r"[,:;]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = _TRAILING_POLITE.sub("", cleaned).strip()
    cleaned = _TRAILING_PUNCT.sub("", cleaned).strip()
    cleaned = re.sub(r"^[,.\s]+", "", cleaned)
    return cleaned


_COMMAND_SIGNAL = re.compile(
    r"\b("
    r"open|opens|buksan|launch|start|play|patugtog|tugtog|type|i-?type|isulat|"
    r"search|google|hanapin|maghanap|look|demo|ano|what|sino|who|explain|ibig|meaning|tell|"
    r"tile|ilapit|spawn|"
    r"move|ilipat|ilagay|dalhin|drag|maximize|minimize|snap|click|ulitin|"
    r"focus|switch|close|isara|scroll|paste|undo|ibalik|mute|volume|cursor|tutok|"
    r"hello|ram|spotify|terminal|notepad|youtube|calculator|"
    r"chrome|browser|explorer|discord|paint|vscode|word|excel|"
    r"outlook|photos|mail|larawan|pilipinas|"
    r"mag-?type|i-?rearrange|bakit|paano|kailan|saan|gawin|pumunta|balik|lipat|"
    r"president|wifi|wi-fi|blackhole|black hole"
    r")\b",
    re.IGNORECASE,
)
_WAKE_ANY = re.compile(
    r"\b(cast|caste|cass|kast|kass|kask|aspin|aspen|cost|cussed|casted)\b",
    re.IGNORECASE,
)
_CLEAR_VERB = re.compile(
    r"\b(open|opens|buksan|launch|play|patugtog|tugtog|search|google|hanapin|maghanap|"
    r"look|type|i-?type|isulat|demo|ano|what|sino|ilapit|tile|spawn|"
    r"move|ilipat|ilagay|dalhin|drag)\b",
    re.IGNORECASE,
)


def is_likely_garbage(text: str) -> bool:
    cleaned = cleanup_transcript(text)
    if len(cleaned) < 3:
        return True
    words = re.findall(r"[a-zA-Z]+", cleaned.lower())
    if not words:
        return True
    if len(words) >= 4 and len(set(words)) <= 2:
        return True
    if _COMMAND_SIGNAL.search(cleaned):
        return False
    # Follow-ups like song titles have no command verb.
    if len(words) >= 2 and len(cleaned) >= 6:
        return False
    if len(words) == 1 and len(words[0]) >= 6:
        return False
    return True


def has_wake_word(text: str) -> bool:
    """Check the RAW transcript — cleanup_transcript strips leading CAST."""
    return _WAKE_ANY.search(text or "") is not None


def has_clear_command(text: str) -> bool:
    cleaned = cleanup_transcript(text)
    return _CLEAR_VERB.search(cleaned) is not None


def should_act_transcript(text: str, *, require_wake: bool) -> bool:
    """Decide whether always-listen should act on this transcript.

    When require_wake is True, the raw transcript must include CAST/Aspin
    (or Aspen). Clear verbs alone are not enough — that blocked ambient
    “open Spotify” false triggers. Follow-up turns pass require_wake=False.
    """
    if not (text or "").strip():
        return False
    if is_likely_garbage(text):
        return False
    if not require_wake:
        return True
    return has_wake_word(text)
