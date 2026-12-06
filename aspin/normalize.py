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
# STT sometimes tacks the wake name after a bare app: "notepad aspin"
_WAKE_TRAIL_APP = re.compile(
    r"\b(notepad|spotify|terminal|chrome|edge|browser|calculator|calc|"
    r"discord|word|excel|outlook|photos|vscode|explorer|powershell|youtube)\s+"
    r"(?:aspin|aspen|cast|caste|cass|kast)\s*$",
    re.IGNORECASE,
)
_TAGALOG_FORMS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\banong\b", re.I), "ano ang"),
    (re.compile(r"\bano ng\b", re.I), "ano ang"),
    (re.compile(r"\bano ung\b", re.I), "ano ang"),
    (re.compile(r"\bano yung\b", re.I), "ano ang"),
    (re.compile(r"\banu\s+ang\b", re.I), "ano ang"),
    (re.compile(r"\banu\s+ng\b", re.I), "ano ang"),
    (re.compile(r"\banu\s+aoi\b", re.I), "ano ang black hole"),
    (re.compile(r"\banu\s+a\s*oi\b", re.I), "ano ang black hole"),
    (re.compile(r"\banu\b", re.I), "ano"),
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
    (re.compile(r"\b(?:e\s+open|i-?open|e-?open)\s+(?:ko|mo)?\s*(?:ang|yung|si|the)?\b", re.I), "open "),
    (re.compile(r"\b(?:e\s+open|i-?open|e-?open)\b", re.I), "open "),
    (re.compile(r"\bopen\s+(?:ko|mo)\s*(?:ang|yung|si|the)?\b", re.I), "open "),
    (re.compile(r"\bbuksan\s+(?:ko|mo)\s*(?:ang|yung|si|the)?\b", re.I), "buksan "),
    (re.compile(r"\bbukas\s+(?:ng|ang|yung)\b", re.I), "buksan "),
    (re.compile(r"\bpaki\s+(?:open|bukas|buksan)\b", re.I), "open "),
    (re.compile(r"\bpakibukas(?:an)?\b", re.I), "open "),
    (re.compile(r"\bpabukas(?:an)?\b", re.I), "open "),
    (re.compile(r"\bbukasan\b", re.I), "buksan "),
    (re.compile(r"\bpakisara(?:do)?\b", re.I), "close "),
    (re.compile(r"\bpaki\s+(?:close|isara|sara)\b", re.I), "close "),
    (re.compile(r"\bisarado(?:\s+mo)?\b", re.I), "close "),
    (re.compile(r"\bipasara(?:\s+mo)?\b", re.I), "close "),
    (re.compile(r"\b(?:e\s+search|i-?search|e-?search)\s+(?:ko|mo)?\s*(?:ang|yung|si|the)?\b", re.I), "search "),
    (re.compile(r"\b(?:e\s+type|i-?type|e-?type)\s+(?:ko|mo)?\s*(?:ang|yung|si|the)?\b", re.I), "type "),
    (re.compile(r"\b(?:e\s+play|i-?play|e-?play)\s+(?:ko|mo)?\s*(?:ang|yung|si|the)?\b", re.I), "play "),
    (re.compile(r"\b(?:e\s+close|i-?close|e-?close|isara)\s+(?:ko|mo)?\s*(?:ang|yung|si|the)?\b", re.I), "close "),
    (re.compile(r"\b(?:e\s+ask|i-?ask|e-?ask)\s+(?:ko|mo)?\s*(?:ang|yung|si|the)?\b", re.I), "ano ang "),
    (re.compile(r"\b(?:e\s+utos|i-?utos|e-?utos)\s+(?:ko|mo)?\s*(?:ang|yung|si|the)?\b", re.I), ""),
    (re.compile(r"\b(totok|naka\s+tutuk|naka\s+tutok)\b", re.I), "tutok"),
    (re.compile(r"\b(naka\s+to\s+tok|nakatutok|naka-tutok)\b", re.I), "tutok"),
    (re.compile(r"\bmove\s+note\s*pad\s+here\b", re.I), "move notepad here"),
    (re.compile(r"\bmove\s+notepad\s+hear\b", re.I), "move notepad here"),
    (re.compile(r"\bilipat(?:\s+mo)?\s+(?:yung\s+|ang\s+)?note\s*pad\s+dito\b", re.I), "ilipat notepad dito"),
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
    (re.compile(r"\bpekines\b", re.I), "notepad"),
    (re.compile(r"\bpectines\b", re.I), "notepad"),
    (re.compile(r"\bpickines\b", re.I), "notepad"),
    (re.compile(r"\bnoteped\b", re.I), "notepad"),
    (re.compile(r"\bnootpad\b", re.I), "notepad"),
    (re.compile(r"\bnoot pad\b", re.I), "notepad"),
    (re.compile(r"\bno pad\b", re.I), "notepad"),
    (re.compile(r"\bgoogle fotos\b", re.I), "google photos"),
    (re.compile(r"\bback in blk\b", re.I), "back in black"),
    (re.compile(r"\bback n black\b", re.I), "back in black"),
    (re.compile(r"\ba bout you\b", re.I), "about you"),
    (re.compile(r"\babout u\b", re.I), "about you"),
    (re.compile(r"\babout yu\b", re.I), "about you"),
    (re.compile(r"\babought you\b", re.I), "about you"),
    (re.compile(r"\bsame lang\b", re.I), "same"),
    (re.compile(r"\bisa pa\b", re.I), "isa pa"),
    (re.compile(r"\bpalitan mo ng\b", re.I), "palitan mo ng"),
    (re.compile(r"\bhindi[, ]+yung\b", re.I), "hindi yung"),
    (re.compile(r"\bhindi[, ]+ang\b", re.I), "hindi ang"),
    (re.compile(r"\ba boat you\b", re.I), "about you"),
    (re.compile(r"\bbooks on\b", re.I), "buksan"),
    (re.compile(r"\bbox on\b", re.I), "buksan"),
    (re.compile(r"\bbook saan\b", re.I), "buksan"),
    (re.compile(r"\bbux on\b", re.I), "buksan"),
    (re.compile(r"\bpa tug tug\b", re.I), "patugtog"),
    (re.compile(r"\bpatogtog\b", re.I), "patugtog"),
    (re.compile(r"\bpindot\b", re.I), "pindutin"),
    (re.compile(r"\bpindoten\b", re.I), "pindutin"),
    (re.compile(r"\bpinutin\b", re.I), "pindutin"),
    (re.compile(r"\bpindutin mo\b", re.I), "pindutin"),
    (re.compile(r"\bpower shell\b", re.I), "powershell"),
    (re.compile(r"\bfire fox\b", re.I), "firefox"),
    (re.compile(r"\bpresedent\b", re.I), "presidente"),
    (re.compile(r"\bpresidante\b", re.I), "presidente"),
    (re.compile(r"\bfilipines\b", re.I), "pilipinas"),
    (re.compile(r"\bphilippins\b", re.I), "pilipinas"),
    (re.compile(r"\bdyan\b", re.I), "diyan"),
    (re.compile(r"\bjan\b", re.I), "diyan"),
    (re.compile(r"\bdun\b", re.I), "doon"),
    (re.compile(r"\bhanep in\b", re.I), "hanapin"),
    (re.compile(r"\bhanap ng\b", re.I), "hanapin"),
    (re.compile(r"\blagay mo\b", re.I), "ilagay"),
    (re.compile(r"\bilagay\b", re.I), "ilagay"),
    (re.compile(r"\bdalin mo\b", re.I), "dalhin"),
    (re.compile(r"\bfig ma\b", re.I), "figma"),
    (re.compile(r"\bfigmah\b", re.I), "figma"),
    (re.compile(r"\bnotion app\b", re.I), "notion"),
    (re.compile(r"\bno shun\b", re.I), "notion"),
    (re.compile(r"\bdisk cord\b", re.I), "discord"),
    (re.compile(r"\bthis cord\b", re.I), "discord"),
    (re.compile(r"\bsettings app\b", re.I), "settings"),
    (re.compile(r"\bwindoes settings\b", re.I), "settings"),
    (re.compile(r"\bchrome browser\b", re.I), "chrome"),
    (re.compile(r"\bgogle chrome\b", re.I), "chrome"),
    (re.compile(r"\byang window\b", re.I), "yan"),
    (re.compile(r"\byung window\b", re.I), "yan"),
    (re.compile(r"\bpause muna\b", re.I), "pause"),
    (re.compile(r"\bitigil muna\b", re.I), "pause"),
    (re.compile(r"\bnext na lang\b", re.I), "next"),
    (re.compile(r"\banong ram\b", re.I), "ano ang ram"),
    (re.compile(r"\banu\s+aoi\b", re.I), "ano ang black hole"),
    (re.compile(r"\banu\s+a\s*oi\b", re.I), "ano ang black hole"),
    (re.compile(r"\bano\s+aoi\b", re.I), "ano ang black hole"),
    (re.compile(r"\bano\s+ang\s+black\s*hole\b", re.I), "ano ang black hole"),
    (re.compile(r"\b(?:blackhole|blak\s*hole|back\s*hole|black\s*hol)\b", re.I), "black hole"),
    (re.compile(r"\bano\s+ang\s+(?:blak|back)\s*hole\b", re.I), "ano ang black hole"),
    (re.compile(r"\bspot if i\b", re.I), "spotify"),
    (re.compile(r"\bspot ify\b", re.I), "spotify"),
    (re.compile(r"\bspoti fy\b", re.I), "spotify"),
    (re.compile(r"\bspot a fy\b", re.I), "spotify"),
    (re.compile(r"\bspotted fly\b", re.I), "spotify"),
    (re.compile(r"\bspot defy\b", re.I), "spotify"),
    (re.compile(r"\bbutify\b", re.I), "spotify"),
    (re.compile(r"\bspotfy\b", re.I), "spotify"),
    (re.compile(r"\bspotifly\b", re.I), "spotify"),
    (re.compile(r"\bspotifai\b", re.I), "spotify"),
    (re.compile(r"\bespotipay\b", re.I), "spotify"),
    (re.compile(r"\bespotify\b", re.I), "spotify"),
    (re.compile(r"\bspoti\b", re.I), "spotify"),
    (re.compile(r"\bbook some\b", re.I), "buksan "),
    (re.compile(r"\bbook sung\b", re.I), "buksan "),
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
    (re.compile(r"\bopens\b", re.I), "open "),
    (re.compile(r"\bbook sun\b", re.I), "buksan "),
    (re.compile(r"\bbook san\b", re.I), "buksan "),
    (re.compile(r"\bbuxan\b", re.I), "buksan "),
    (re.compile(r"\bvuxan\b", re.I), "buksan "),
    (re.compile(r"\bbuksan mo ang\b", re.I), "buksan "),
    (re.compile(r"\bbuksan mo yung\b", re.I), "buksan "),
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
    (re.compile(r"\bimport\b", re.I), "type"),
    (re.compile(r"\bempot\b", re.I), "type"),
    (re.compile(r"\bimpot\b", re.I), "type"),
    (re.compile(r"\binport\b", re.I), "type"),
    (re.compile(r"\bempat\b", re.I), "type"),
    (re.compile(r"\bemport\b", re.I), "type"),
    (re.compile(r"\bimput\b", re.I), "type"),
    (re.compile(r"\btyp\b", re.I), "type"),
    (re.compile(r"\btai p\b", re.I), "type"),
    (re.compile(r"\bhell of world\b", re.I), "hello world"),
    (re.compile(r"\bhalo world\b", re.I), "hello world"),
    (re.compile(r"\bhellow word\b", re.I), "hello world"),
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
    (re.compile(r"\bisara\b", re.I), "close "),
    (re.compile(r"\bisara mo\b", re.I), "close "),
    (re.compile(r"\bi close\b", re.I), "close "),
    (re.compile(r"\bpatayin(?:\s+mo)?(?:\s+(?:ang|yung))?\b", re.I), "quit "),
    (re.compile(r"\bexit(?:\s+mo)?(?:\s+(?:ang|yung|the))?\b", re.I), "quit "),
    (re.compile(r"\bquit(?:\s+mo)?(?:\s+(?:ang|yung|the))?\b", re.I), "quit "),
    (re.compile(r"\bfokus\b", re.I), "focus "),
    (re.compile(r"\bi-?focus\b", re.I), "focus "),
    (re.compile(r"\bbuksan\s+(?:mo\s+)?(?:ulit|muli|again)\b", re.I), "reopen "),
    (re.compile(r"\bopen\s+(?:ulit|muli|again)\b", re.I), "reopen "),
    (re.compile(r"\bre-?open\b", re.I), "reopen "),
    (re.compile(r"\bms excel\b", re.I), "excel"),
    (re.compile(r"\bklik\b", re.I), "click"),
    (re.compile(r"\bclic\b", re.I), "click"),
    (re.compile(r"\bclick dito\b", re.I), "click dito"),
    (re.compile(r"\bi click\b", re.I), "click "),
    (re.compile(r"\bpeyst\b", re.I), "paste"),
    (re.compile(r"\bidikit\b", re.I), "paste"),
    (re.compile(r"\bmaksimize\b", re.I), "maximize "),
    (re.compile(r"\bmaximise\b", re.I), "maximize "),
    (re.compile(r"\bminimise\b", re.I), "minimize "),
    (re.compile(r"\bitago\b", re.I), "minimize "),
    (re.compile(r"\bi maximize\b", re.I), "maximize "),
    (re.compile(r"\bi minimize\b", re.I), "minimize "),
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


# Stop/cancel phrases that must survive trailing-politeness stripping ("tama na" ≠ "tama").
_PROTECTED_STOP = re.compile(
    r"\b(tama\s+na|huwag\s+na|wag\s+na|never\s+mind|tumigil\s+ka)\b",
    re.IGNORECASE,
)
_STOP_PHRASES = frozenset(
    {
        "stop",
        "cancel",
        "quit",
        "exit",
        "tama na",
        "tumigil ka",
        "never mind",
        "huwag na",
        "wag na",
    }
)


def cleanup_transcript(text: str) -> str:
    cleaned = text.strip().strip("\"'")
    cleaned = _PERIOD_WORD.sub("", cleaned)
    cleaned = _WAKE_NAME.sub("cast", cleaned)
    for pattern, replacement in _TAGALOG_FORMS:
        cleaned = pattern.sub(replacement, cleaned)
    for pattern, replacement in _REPAIRS:
        cleaned = pattern.sub(replacement, cleaned)
    cleaned = _apply_demo_song_aliases(cleaned)
    cleaned = _WAKE.sub("", cleaned)
    cleaned = _WAKE_TRAIL.sub("", cleaned)
    cleaned = _WAKE_TRAIL_APP.sub(r"\1", cleaned)
    # Chained listen / STT often repeats CAST mid-utterance — drop wake tokens (not "aspin" in typed text).
    cleaned = re.sub(
        r"\b(cast|caste|cass|kast|kass|kask|cask|casp|cost|cussed|casted)\b",
        " ",
        cleaned,
        flags=re.I,
    )
    cleaned = _FILLERS.sub(" ", cleaned)
    cleaned = _THE_APP.sub(r"\1", cleaned)
    cleaned = re.sub(r"[,:;]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    # Preserve stop/cancel phrases before stripping trailing "na"/politeness.
    protected: list[str] = []
    for match in _PROTECTED_STOP.finditer(cleaned):
        protected.append(match.group(0))
    if protected:
        cleaned = _PROTECTED_STOP.sub(" ", cleaned)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = _TRAILING_POLITE.sub("", cleaned).strip()
    cleaned = _TRAILING_PUNCT.sub("", cleaned).strip()
    cleaned = re.sub(r"^[,.\s]+", "", cleaned)
    # Truncated STT tail after "open notepad" (e.g. "... Op").
    cleaned = re.sub(r"\bop\s*$", "", cleaned, flags=re.I).strip()
    if protected:
        tail = " ".join(dict.fromkeys(p.lower() for p in protected))
        cleaned = f"{cleaned} {tail}".strip() if cleaned else tail
    return _collapse_repeated_phrase(cleaned)


def _collapse_repeated_phrase(text: str) -> str:
    """Whisper often loops 'Open notepad. Open notepad.' — keep one copy."""
    cleaned = (text or "").strip()
    if not cleaned:
        return cleaned
    sentences = [part.strip() for part in re.split(r"[.!?]+", cleaned) if part.strip()]
    if len(sentences) >= 2 and all(part.lower() == sentences[0].lower() for part in sentences):
        return sentences[0]
    words = cleaned.split()
    count = len(words)
    if count < 4:
        return cleaned
    for size in range(1, count // 2 + 1):
        if count % size:
            continue
        unit = words[:size]
        if words == unit * (count // size) and count // size >= 2:
            return " ".join(unit)
    return cleaned


def _apply_demo_song_aliases(text: str) -> str:
    try:
        from aspin.config import load_config

        aliases = load_config().demo_song_aliases or {}
    except Exception:
        return text
    if not aliases:
        return text
    # Longest keys first so multi-word phrases win.
    for key in sorted(aliases.keys(), key=len, reverse=True):
        phrase = str(key).strip()
        target = str(aliases[key]).strip()
        if not phrase or not target:
            continue
        pattern = re.compile(r"\b" + re.escape(phrase) + r"\b", re.IGNORECASE)
        text = pattern.sub(target, text)
    return text


def is_stop_phrase(text: str) -> bool:
    """True for stop/cancel utterances, checking both raw and cleaned forms."""
    if not (text or "").strip():
        return False
    candidates = {
        text.strip().lower().strip("!.?"),
        cleanup_transcript(text).lower().strip("!.?"),
    }
    # Raw may still include wake word.
    raw_no_wake = _WAKE.sub("", text.strip()).strip().lower().strip("!.?")
    candidates.add(re.sub(r"\s+", " ", raw_no_wake))
    return any(candidate in _STOP_PHRASES for candidate in candidates if candidate)


_COMMAND_SIGNAL = re.compile(
    r"\b("
    r"open|opens|buksan|paki(?:bukas|buksan|sara|isara)|ipasara|launch|start|play|patugtog|tugtog|type|i-?type|isulat|"
    r"search|google|hanapin|maghanap|look|demo|ano|what|sino|who|explain|ibig|meaning|tell|"
    r"tile|ilapit|spawn|"
    r"move|ilipat|ilagay|dalhin|drag|maximize|minimize|snap|click|ulitin|"
    r"focus|fokus|switch|close|isara|patayin|scroll|paste|undo|ibalik|mute|volume|cursor|tutok|"
    r"hello|ram|spotify|terminal|notepad|youtube|calculator|"
    r"chrome|browser|explorer|discord|paint|vscode|word|excel|"
    r"outlook|photos|mail|larawan|pilipinas|"
    r"mag-?type|i-?rearrange|bakit|paano|kailan|saan|gawin|pumunta|balik|lipat|"
    r"president|wifi|wi-fi|blackhole|black hole|quit|exit|reopen|sunod|itigil|pause"
    r")\b",
    re.IGNORECASE,
)
_WAKE_ANY = re.compile(
    r"\b(cast|caste|cass|kast|kass|kask|cask|casp|aspin|aspen|cost|cussed|casted)\b",
    re.IGNORECASE,
)
# Cold-start wake must lead the utterance (optional short filler). Avoids mid-sentence
# false hits like "it cost … play Spotify".
_WAKE_LEAD = re.compile(
    r"^\s*(?:(?:hey|ok|okay|yo|uy|um|uh|please|paki)\s+)*"
    r"(?:cast|caste|cass|kast|kass|kask|cask|casp|aspin|aspen|cost|cussed|casted)"
    r"(?:\b|[\s,.!?])",
    re.IGNORECASE,
)
_CLEAR_VERB = re.compile(
    r"\b(open|opens|buksan|paki(?:bukas|buksan|sara|isara)|ipasara|launch|start|play|patugtog|tugtog|search|google|hanapin|maghanap|"
    r"look|type|i-?type|isulat|demo|ano|what|sino|ilapit|tile|spawn|"
    r"move|ilipat|ilagay|dalhin|drag|close|isara|i-?close|pakisara|ipasara|focus|fokus|switch|"
    r"pause|itigil|next|skip|sunod|previous|prev|ibalik|mute|volume|scroll|paste|undo|quit|exit|patayin|reopen|"
    r"ulitin|isa\s+pa|same)\b",
    re.IGNORECASE,
)


_WHISPER_HALLUCINATIONS = re.compile(
    r"\b("
    r"ask for a credit card|thank you for watching|thanks for watching|"
    r"subtitles by|amara\.org|please subscribe|subscribe to (?:the|my) channel|"
    r"viewers like you|captioned by|translated by"
    r")\b",
    re.IGNORECASE,
)


def is_likely_garbage(text: str) -> bool:
    if _WHISPER_HALLUCINATIONS.search(text or ""):
        return True
    cleaned = cleanup_transcript(text)
    if len(cleaned) < 3:
        return True
    words = re.findall(r"[a-zA-Z0-9']+", cleaned.lower())
    if not words:
        return True
    if _COMMAND_SIGNAL.search(cleaned) or _CLEAR_VERB.search(cleaned):
        return False
    if len(words) >= 4 and len(set(words)) <= 2:
        return True
    # Multi-word utterances (song titles, search queries, etc.)
    if len(words) >= 2 and len(cleaned) >= 4:
        return False
    # In-session single-word follow-ups (e.g. "Sagip", "Home", "8TEEN", "Bazzi")
    try:
        from aspin.session import get_session

        if get_session().in_session():
            return False
    except Exception:
        pass
    if len(words) == 1 and len(words[0]) >= 6:
        return False
    return True


def has_wake_word(text: str) -> bool:
    """True when CAST/Aspin leads the utterance (raw transcript; cleanup strips CAST)."""
    raw = text or ""
    if _WAKE_LEAD.search(raw):
        return True
    # Fallback: wake token anywhere only for short wake-only pings ("… CAST").
    words = re.findall(r"[a-zA-Z']+", raw.lower())
    if len(words) <= 3 and _WAKE_ANY.search(raw):
        return True
    return False


_KNOWN_APP_UTTERANCE = re.compile(
    r"^(?:(?:ang|yung|si|the)\s+)?(?P<app>"
    r"notepad|spotify|terminal|chrome|edge|browser|calculator|calc|"
    r"explorer|discord|vscode|word|excel|outlook|photos|paint|"
    r"powershell|youtube|firefox|cmd"
    r")$",
    re.IGNORECASE,
)


def is_bare_known_app(text: str) -> bool:
    """True when the utterance is only a known app name (open that app)."""
    cleaned = cleanup_transcript(text)
    return bool(_KNOWN_APP_UTTERANCE.match(cleaned))


def has_clear_command(text: str) -> bool:
    cleaned = cleanup_transcript(text)
    return _CLEAR_VERB.search(cleaned) is not None


_TYPE_PREFIX = re.compile(
    r"^(?:type|i-?type|mag-?type|isulat|i-?sulat|input|i-?input|write)\s+",
    re.I,
)


def looks_like_type_command(text: str) -> bool:
    cleaned = cleanup_transcript(text)
    return bool(_TYPE_PREFIX.match(cleaned))


# Whisper avg_logprob at/below this is too uncertain for follow-up actions.
_FOLLOW_UP_MIN_LOGPROB = -0.95


def follow_up_confidence_ok(avg_logprob: float | None, *, min_logprob: float | None = None) -> bool:
    """Reject very low-confidence STT on follow-up turns (ambient/garbled)."""
    if avg_logprob is None:
        return True
    # Missing scores from mocks/tests use 0.0 — treat as unknown/ok.
    if avg_logprob == 0.0:
        return True
    floor = _FOLLOW_UP_MIN_LOGPROB if min_logprob is None else min_logprob
    return avg_logprob > floor


def should_follow_up_act(
    text: str,
    *,
    avg_logprob: float | None = None,
    min_logprob: float | None = None,
) -> bool:
    """Follow-up turns still need a recognizable command, not ambient speech.

    After CAST, clear verbs (open/close/type/play/…) may omit the wake word.
    Bare song titles / chatter never auto-act — that was opening Spotify randomly.
    """
    cleaned = cleanup_transcript(text)
    if not cleaned:
        return False
    if has_wake_word(text):
        return True
    # Explicit desktop verbs / type — not ambient song titles.
    if has_clear_command(cleaned) or looks_like_type_command(text):
        return True
    if cleaned.lower() in {"hello world", "hello word"}:
        return True
    question_like = False
    try:
        from aspin.qa import is_knowledge_question

        question_like = is_knowledge_question(cleaned) or is_knowledge_question(text)
    except Exception:
        question_like = False
    if question_like:
        return True
    if is_likely_garbage(text):
        return False
    confident = follow_up_confidence_ok(avg_logprob, min_logprob=min_logprob)
    if not confident:
        return False
    try:
        from aspin.session import get_session

        session = get_session()
        if not session.in_session():
            return False
        # Pending clarify: short answers (app/song/text) without a verb.
        if session.pending_clarify and len(cleaned) >= 2:
            return True
        # Bare app name after CAST open — focus/switch that app.
        if is_bare_known_app(cleaned):
            return True
        # Same / ulit / ordinal choices only — never free-form ambient as a song.
        lowered = cleaned.lower()
        if re.match(
            r"^(?:same(?:\s+lang)?|ulitin|again|isa\s+pa|ulit|do it again|"
            r"(?:(?:yung|ang|the)\s+)?(?:una|pangalawa|pangatlo|first|second|third|1st|2nd|3rd)"
            r"(?:\s+(?:one|yun|iyan))?)$",
            lowered,
        ):
            return True
        if re.match(
            r"^(?:yeah|yes|yep|oo|okay|ok|thanks|thank you|salamat|random|hello|hi)\b",
            lowered,
        ):
            return False
    except Exception:
        pass
    return False


def should_act_transcript(text: str, *, require_wake: bool) -> bool:
    """Decide whether always-listen should act on this transcript.

    When require_wake is True (cold start):
    - Desktop open/play/click need CAST/Aspin leading the utterance.
    - Knowledge questions may omit CAST (Whisper often drops it).
    - Type commands may omit CAST when we already have a typing target / session
      (follow-up after CAST open Notepad/Terminal).
    Follow-up turns pass require_wake=False.
    """
    if not (text or "").strip():
        return False
    if is_likely_garbage(text):
        return False
    if not require_wake:
        return True
    if has_wake_word(text):
        return True
    cleaned = cleanup_transcript(text)
    try:
        from aspin.qa import is_knowledge_question

        if is_knowledge_question(cleaned) or is_knowledge_question(text):
            return True
    except Exception:
        pass
    # After CAST open Notepad/Terminal, "type hello world" must work even if
    # Whisper dropped CAST or the listen job started before session engaged.
    if looks_like_type_command(text) or looks_like_type_command(cleaned):
        try:
            from aspin.session import get_session

            session = get_session()
            if session.typing_target() or session.in_session():
                return True
        except Exception:
            pass
    if cleaned.lower() in {"hello world", "hello word"}:
        try:
            from aspin.session import get_session

            session = get_session()
            if session.typing_target() or session.in_session():
                return True
        except Exception:
            pass
    return False
