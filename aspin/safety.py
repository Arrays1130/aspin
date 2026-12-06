from __future__ import annotations

import re

from aspin.types import Action, Plan, PressKeys, TypeText

_DESTRUCTIVE_COMMAND = re.compile(
    r"\b("
    r"del|erase|rmdir|rd|rm\b|format|shutdown|restart|reboot|"
    r"taskkill|reg\s+delete|remove-item|clear-content|clear-item|"
    r"purchase|buy now|send message|wire transfer|"
    r"diskpart|bcdedit|cipher\s+/w|uninstall|"
    r"invoke-webrequest.*\|.*iex|curl\s+.*\|\s*sh|"
    r"remove-itemproperty|clear-recyclebin|format-volume|"
    r"stop-computer|restart-computer|disable-computerrestore"
    r")\b",
    re.IGNORECASE,
)

_DESTRUCTIVE_INTENT = re.compile(
    r"\b("
    r"delete(?:\s+(?:this|that|all|the|file|folder|files|folders|everything))?|"
    r"remove(?:\s+(?:this|that|all|the|file|folder|files))?|"
    r"wipe(?:\s+(?:this|that|all|disk|drive))?|"
    r"clear(?:\s+(?:all|the))?\s+(?:files?|folder|disk|drive)|"
    r"send (an? )?email|send (a )?message|"
    r"purchase|buy this|change (system )?settings|open settings|"
    r"format (the )?disk|shut ?down|restart (the )?computer|"
    r"i-?delete|burahin|tanggalin"
    r")\b",
    re.IGNORECASE,
)

# Win-key (and aliases) must never be auto-pressed via PressKeys.
# Alt+F4 / Delete / Ctrl+Alt+Del are checked separately.
# Internal MoveWindow snap left/right may use Win+Arrow in the executor — that is allowed.
_DESTRUCTIVE_KEY_TOKENS = frozenset(
    {
        "win",
        "winleft",
        "winright",
        "lwin",
        "rwin",
        "cmd",
        "command",
        "super",
    }
)

_DESTRUCTIVE_SINGLE_KEYS = frozenset({"delete", "del"})

ALLOWED_TYPES = {
    "open_app",
    "type_text",
    "press_keys",
    "wait",
    "click_at",
    "click_ui",
    "focus_window",
    "focus_app",
    "close_window",
    "quit_app",
    "scroll",
    "spawn_window",
    "move_window",
    "caption",
    "ask_popup",
    "search_web",
    "play_spotify",
    "tile_windows",
}


def command_is_destructive(command: str) -> str | None:
    match = _DESTRUCTIVE_INTENT.search(command) or _DESTRUCTIVE_COMMAND.search(command)
    if match:
        return match.group(0)
    return None


def _normalize_keys(keys: list[str]) -> list[str]:
    return [str(key).strip().lower() for key in keys if str(key).strip()]


def press_keys_is_destructive(keys: list[str]) -> str | None:
    normalized = _normalize_keys(keys)
    if not normalized:
        return None
    token_set = set(normalized)
    if "alt" in token_set and "f4" in token_set:
        return "alt+f4"
    if token_set & _DESTRUCTIVE_KEY_TOKENS:
        return "+".join(normalized)
    if "ctrl" in token_set and "shift" in token_set and "esc" in token_set:
        return "ctrl+shift+esc"
    if "ctrl" in token_set and "alt" in token_set and "delete" in token_set:
        return "ctrl+alt+delete"
    # Standalone Delete key is refused in v0 (too easy to wipe selection/files).
    if len(normalized) == 1 and normalized[0] in _DESTRUCTIVE_SINGLE_KEYS:
        return normalized[0]
    return None


def action_is_destructive(action: Action) -> str | None:
    if isinstance(action, TypeText):
        match = _DESTRUCTIVE_COMMAND.search(action.text)
        if match:
            return match.group(0)
    if isinstance(action, PressKeys):
        return press_keys_is_destructive(action.keys)
    return None


def review_plan(command: str, plan: Plan) -> Plan | None:
    """Return the plan, or None if it must be refused.

    v0 refuses destructive work instead of executing it. Confirmation
    prompts wrap risky-but-allowed actions separately.
    """
    reason = command_is_destructive(command)
    if reason:
        return None

    for action in plan.actions:
        if action.type not in ALLOWED_TYPES:
            return None
        if action_is_destructive(action):
            return None
    return plan


def refusal_message(command: str, plan: Plan | None = None) -> str:
    reason = command_is_destructive(command)
    if not reason and plan is not None:
        for action in plan.actions:
            reason = action_is_destructive(action)
            if reason:
                break
    label = reason or "a destructive action"
    return (
        f"Refused: '{label}' looks destructive. "
        "CAST will not delete files, send messages, buy things, "
        "or change system settings without a later confirmation flow."
    )
