"""Local conversational rewrites — soft Taglish desire → canonical commands."""

from __future__ import annotations

import re

from aspin.bus import log

# Desire / listen → play
_DESIRE_PLAY = re.compile(
    r"^(?:(?:gusto|want|wanna)\s+(?:ko\s+|kong\s+)?(?:na\s+)?)?"
    r"(?:makinig|makinig|pakinggan|magpatugtog|patugtugin|i-?play|play)\s+"
    r"(?:(?:ng|sa|yung|ang|nang|of|to)\s+)?(?P<query>.+)$",
    re.IGNORECASE,
)
_GUSTO_PLAY = re.compile(
    r"^(?:gusto\s+(?:ko\s+|kong\s+)?(?:na\s+)?)?(?:ng\s+)?"
    r"(?:makinig|makinig|pakinggan)\s+(?:(?:ng|sa|yung|ang|nang)\s+)?(?P<query>.+)$",
    re.IGNORECASE,
)

# Search desire
_DESIRE_YT = re.compile(
    r"^(?:(?:paki)?(?:hanap(?:in)?|search)|puntahan(?:\s+mo)?)\s+"
    r"(?:(?:nga|naman|mo)\s+)*(?:(?:sa|on|sa\s+)\s*)?(?:youtube|yt|you tube)\s+"
    r"(?:(?:ng|yung|ang|for|nang)\s+)?(?P<query>.+)$",
    re.IGNORECASE,
)
_DESIRE_YT_SUFFIX = re.compile(
    r"^(?:(?:paki)?(?:hanap(?:in)?|search)|puntahan(?:\s+mo)?)\s+"
    r"(?:(?:nga|naman|mo)\s+)*(?:(?:ng|yung|ang|for|nang)\s+)?(?P<query>.+?)\s+"
    r"(?:sa|on)\s+(?:youtube|yt|you tube)\s*$",
    re.IGNORECASE,
)
_DESIRE_GOOGLE = re.compile(
    r"^(?:(?:paki)?(?:hanap(?:in)?|search)|puntahan(?:\s+mo)?)\s+"
    r"(?:(?:nga|naman|mo)\s+)*(?:(?:sa|on)\s+)?(?:google|browser)\s+"
    r"(?:(?:ng|yung|ang|for|nang)\s+)?(?P<query>.+)$",
    re.IGNORECASE,
)
_PUNTAHAN_DOCS = re.compile(
    r"^(?:(?:gusto\s+(?:ko\s+)?(?:yung\s+)?)?(?:browser\s+)?)?"
    r"puntahan(?:\s+mo)?\s+(?:(?:ng|yung|ang|sa)\s+)?(?P<query>.+)$",
    re.IGNORECASE,
)

# Write in app
_SULAT_IN_APP = re.compile(
    r"^(?:(?:paki)?(?:sulat(?:an)?|isulat|i-?sulat|type|i-?type)(?:\s+mo)?(?:\s+nga)?)\s+"
    r"(?:sa\s+)?(?:the\s+|ang\s+|yung\s+)?"
    r"(?P<app>notepad|terminal|chrome|edge|browser|word|excel|explorer|file explorer)\s+"
    r"(?:(?:ng|nang|of|na)\s+)?(?P<text>.+)$",
    re.IGNORECASE,
)
_SULAT_TEXT_SA_APP = re.compile(
    r"^(?:(?:paki)?(?:sulat(?:an)?|isulat|i-?sulat|type|i-?type)(?:\s+mo)?(?:\s+nga)?)\s+"
    r"(?P<text>.+?)\s+(?:sa|in|on)\s+(?:the\s+|ang\s+|yung\s+)?"
    r"(?P<app>notepad|terminal|chrome|edge|browser|word|excel|explorer|file explorer)\s*$",
    re.IGNORECASE,
)

# Politeness wrappers for open/play
_POLITE_OPEN = re.compile(
    r"^(?:(?:pwede(?:\s+mo)?(?:\s+bang)?|can you|could you|please|paki-?)\s+)+"
    r"(?P<rest>(?:open|buksan|launch|start)\b.+)$",
    re.IGNORECASE,
)
_POLITE_PLAY = re.compile(
    r"^(?:(?:pwede(?:\s+mo)?(?:\s+bang)?|can you|could you|please|paki-?)\s+)+"
    r"(?P<rest>(?:play|i-?play|patugtog|patugtugin|magpatugtog)\b.+)$",
    re.IGNORECASE,
)


def rewrite_conversational(command: str) -> str:
    """Map soft Taglish desire phrasing to canonical planner-friendly text."""
    text = (command or "").strip()
    if not text:
        return text
    original = text

    for pattern, fmt in (
        (_SULAT_IN_APP, "open {app} and type {text}"),
        (_SULAT_TEXT_SA_APP, "open {app} and type {text}"),
        (_DESIRE_YT, "search on youtube {query}"),
        (_DESIRE_YT_SUFFIX, "search on youtube {query}"),
        (_DESIRE_GOOGLE, "search {query}"),
        (_GUSTO_PLAY, "play {query}"),
        (_DESIRE_PLAY, "play {query}"),
    ):
        match = pattern.match(text)
        if match:
            groups = {k: (v or "").strip(" .,\"'") for k, v in match.groupdict().items()}
            if all(groups.values()):
                text = fmt.format(**groups)
                break

    if text == original:
        match = _PUNTAHAN_DOCS.match(text)
        if match:
            query = match.group("query").strip(" .,\"'")
            if query and not re.search(r"\b(youtube|spotify|notepad)\b", query, re.I):
                text = f"search {query}"

    if text == original:
        for pattern in (_POLITE_OPEN, _POLITE_PLAY):
            match = pattern.match(text)
            if match:
                text = match.group("rest").strip()
                break

    text = re.sub(r"\s+", " ", text).strip()
    if text != original:
        log(f"rewrite: {original!r} -> {text!r}")
    return text
