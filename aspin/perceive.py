from __future__ import annotations

import os
import re
import time
from pathlib import Path

from aspin.apps import find_app_window, get_spec
from aspin.artifacts import touch_artifact
from aspin.bus import log
from aspin.config import Config
from aspin.win32util import find_hwnd_by_title

_UIA_CACHE_TTL = 2.5
_UIA_BUDGET_SECONDS = 0.30
_ui_rect_cache: dict[tuple[str, tuple[str, ...]], tuple[float, tuple[int, int, int, int] | None]] = {}
_foreground_cache: tuple[float, str] | None = None


def _debug_uia(message: str) -> None:
    if os.environ.get("ASPIN_DEBUG", "").strip().lower() in {"1", "true", "yes", "on"}:
        log(message)


def _budget_exceeded(started: float, budget: float = _UIA_BUDGET_SECONDS) -> bool:
    return (time.monotonic() - started) >= budget


def take_screenshot(config: Config) -> Path | None:
    if not config.save_frame_artifacts:
        return None
    try:
        import mss
        from PIL import Image
    except ImportError:
        return None
    frames = config.log_dir / "frames"
    frames.mkdir(parents=True, exist_ok=True)
    path = frames / f"frame-{int(time.time() * 1000)}.png"
    try:
        with mss.mss() as sct:
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(monitor)
            image = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
            image.save(path)
        touch_artifact(path)
        return path
    except Exception as exc:  # noqa: BLE001
        log(f"screenshot skipped: {exc}")
        return None


def list_windows(limit: int = 12) -> list[dict[str, str | int]]:
    windows: list[dict[str, str | int]] = []
    try:
        import pygetwindow as gw
    except ImportError:
        return windows
    for window in gw.getAllWindows():
        if not window.visible or not window.title or window.width < 120:
            continue
        windows.append(
            {
                "title": window.title[:80],
                "left": int(window.left),
                "top": int(window.top),
                "width": int(window.width),
                "height": int(window.height),
            }
        )
        if len(windows) >= limit:
            break
    return windows


def describe_desktop() -> str:
    rows = list_windows()
    if not rows:
        return "(no visible windows)"
    lines = ["Visible windows:"]
    for row in rows:
        lines.append(f"- {row['title']} ({row['width']}x{row['height']})")
    return "\n".join(lines)


def window_visible(fragments: list[str]) -> bool:
    return find_hwnd_by_title(fragments) is not None


def app_visible(app: str) -> bool:
    spec = get_spec(app)
    if spec is None:
        return find_app_window(app) is not None
    return find_app_window(app) is not None


def clear_uia_cache() -> None:
    global _foreground_cache
    _ui_rect_cache.clear()
    _foreground_cache = None


def find_ui_rect(
    name: str, window_titles: list[str] | None = None
) -> tuple[int, int, int, int] | None:
    """Return (left, top, right, bottom) for a named UI element, if UIA is available."""
    cache_key = (name.lower(), tuple(title.lower() for title in (window_titles or ())))
    cached = _ui_rect_cache.get(cache_key)
    now = time.monotonic()
    if cached is not None and now - cached[0] <= _UIA_CACHE_TTL:
        return cached[1]

    try:
        from pywinauto import Desktop
    except ImportError:
        return None

    started = time.monotonic()
    result: tuple[int, int, int, int] | None = None
    try:
        desktop = Desktop(backend="uia")
        pattern = f".*{re.escape(name)}.*"
        attempts = [
            {"title": name, "control_type": "Button"},
            {"title_re": pattern, "control_type": "Button"},
            {"title": name, "control_type": "ListItem"},
            {"title_re": pattern, "control_type": "ListItem"},
            {"title_re": pattern, "control_type": "Hyperlink"},
            {"title_re": pattern, "control_type": "Edit"},
            {"auto_id": name},
            {"title": name},
            {"title_re": pattern},
        ]
        all_windows = list(desktop.windows()[:48])
        if window_titles:
            needles = [title.lower() for title in window_titles]

            def _match(window) -> bool:
                text = (window.window_text() or "").lower()
                return any(needle in text for needle in needles)

            ordered = [window for window in all_windows if _match(window)]
            if not ordered:
                _debug_uia(f"uia find_ui_rect: no window matching {window_titles!r} for '{name}'")
                _ui_rect_cache[cache_key] = (now, None)
                return None
        else:
            # Foreground / z-order first.
            ordered = all_windows
        exists_timeout = 0.08
        for window in ordered:
            if _budget_exceeded(started):
                _debug_uia(f"uia find_ui_rect budget exceeded for '{name}'")
                break
            for kwargs in attempts:
                if _budget_exceeded(started):
                    break
                try:
                    child = window.child_window(found_index=0, **kwargs)
                    if child.exists(timeout=exists_timeout):
                        rect = child.rectangle()
                        result = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
                        break
                except Exception as exc:
                    _debug_uia(f"uia child lookup skipped for '{name}': {exc}")
                    continue
            if result is not None:
                break
            try:
                title = window.window_text() or ""
                if re.search(re.escape(name), title, re.I):
                    rect = window.rectangle()
                    result = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
                    break
            except Exception as exc:
                _debug_uia(f"uia title match skipped for '{name}': {exc}")
                continue
    except Exception as exc:
        log(f"uia find_ui_rect failed for '{name}': {exc}")
        result = None

    _ui_rect_cache[cache_key] = (time.monotonic(), result)
    return result


_SKIP_TRACK_NAMES = frozenset(
    {
        "songs",
        "song",
        "artists",
        "artist",
        "albums",
        "album",
        "playlists",
        "playlist",
        "podcasts",
        "podcast",
        "episodes",
        "audiobooks",
        "top result",
        "see all",
        "show all",
        "filters",
        "home",
        "search",
        "your library",
        "now playing",
        "queue",
        "lyrics",
        "what's new",
        "premium",
        "install app",
        "create",
        "liked songs",
    }
)


def score_track_name(name: str, query: str) -> int:
    lowered = (name or "").strip().lower()
    if not lowered or lowered in _SKIP_TRACK_NAMES:
        return 0
    if lowered.startswith(("see all", "show all")):
        return 0
    if lowered in {"about", "about this", "about artist"}:
        return 0
    needle = (query or "").strip().lower()
    if not needle:
        return 0
    if needle in lowered:
        return 100 + min(len(needle), 40)
    tokens = [token for token in re.findall(r"[a-z0-9]+", needle) if len(token) > 1]
    if not tokens:
        return 0
    name_tokens = [token for token in re.findall(r"[a-z0-9]+", lowered) if len(token) > 1]
    hits = sum(1 for token in tokens if token in lowered)
    if hits == 0:
        return 0
    coverage = hits / max(len(tokens), 1)
    score = hits * 10
    if hits == len(tokens):
        score += 8
    # Fuzzy: ≥60% query tokens present (artist + song fragments).
    if coverage >= 0.6:
        score = max(score, int(18 + coverage * 40))
    if name_tokens:
        jaccard = hits / max(len(set(tokens) | set(name_tokens)), 1)
        if jaccard >= 0.6:
            score = max(score, int(20 + jaccard * 50))
    return score


def find_matching_list_items(
    query: str,
    window_titles: list[str] | None = None,
    *,
    limit: int = 8,
) -> list[tuple[int, str, tuple[int, int, int, int]]]:
    """Return scored Spotify-style list rows that look like the search query.

    Each hit is ``(score, name, box)`` sorted by score descending.
    """
    try:
        from pywinauto import Desktop
    except ImportError:
        return []
    started = time.monotonic()
    try:
        desktop = Desktop(backend="uia")
        windows = list(desktop.windows()[:24])
    except Exception as exc:
        log(f"uia spotify list failed: {exc}")
        return []
    if window_titles:
        needles = [title.lower() for title in window_titles]
        windows = [
            window
            for window in windows
            if any(needle in (window.window_text() or "").lower() for needle in needles)
        ]
        if not windows:
            return []
    hits: list[tuple[int, str, tuple[int, int, int, int]]] = []
    for window in windows[:4]:
        if _budget_exceeded(started, budget=0.45):
            break
        try:
            items = window.descendants(control_type="ListItem")
        except Exception:
            continue
        for item in items[:100]:
            if _budget_exceeded(started, budget=0.45):
                break
            try:
                name = (item.window_text() or "").strip()
                if not name or len(name) > 80:
                    continue
                rect = item.rectangle()
                box = (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
                if box[2] - box[0] < 40 or box[3] - box[1] < 12:
                    continue
                score = score_track_name(name, query)
                # Raise floor so weak partial token hits (score 10) don't steal the click.
                if score >= 18:
                    hits.append((score, name, box))
            except Exception:
                continue
    ranked = sorted(hits, key=lambda row: row[0], reverse=True)
    unique: list[tuple[int, str, tuple[int, int, int, int]]] = []
    seen: set[str] = set()
    for score, name, box in ranked:
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append((score, name, box))
        if len(unique) >= limit:
            break
    return unique


def ambiguous_track_names(
    scored: list[tuple[int, str, tuple[int, int, int, int]]],
    *,
    margin: int = 10,
) -> list[str] | None:
    """If top 2+ scores are within `margin`, return names for AskPopup clarify."""
    if len(scored) < 2:
        return None
    top = scored[0][0]
    close = [name for score, name, _box in scored if top - score <= margin]
    if len(close) >= 2:
        return close[:3]
    return None


def describe_foreground_ui(limit: int = 20) -> str:
    """Compact UIA names on the foreground window for the local planner."""
    global _foreground_cache
    now = time.monotonic()
    if _foreground_cache is not None and now - _foreground_cache[0] <= _UIA_CACHE_TTL:
        return _foreground_cache[1]

    try:
        from pywinauto import Desktop
    except ImportError:
        return "(no UI tree)"
    started = time.monotonic()
    try:
        desktop = Desktop(backend="uia")
        windows = desktop.windows()
        if not windows:
            text = "(no UI tree)"
            _foreground_cache = (now, text)
            return text
        window = windows[0]
        title = (window.window_text() or "window")[:80]
        names: list[str] = []
        try:
            children = window.children()
        except Exception:
            children = []
        for child in children[:80]:
            if _budget_exceeded(started):
                break
            try:
                name = (child.window_text() or "").strip()
                if not name or len(name) > 60:
                    continue
                ctype = getattr(getattr(child, "element_info", None), "control_type", "") or ""
                label = f"{ctype}:{name}" if ctype else name
                if label not in names:
                    names.append(label)
                if len(names) >= limit:
                    break
            except Exception:
                continue
        if not names:
            text = f"Foreground: {title}"
        else:
            lines = [f"Foreground: {title}", "Controls:"]
            lines.extend(f"- {item}" for item in names)
            text = "\n".join(lines)
        _foreground_cache = (time.monotonic(), text)
        return text
    except Exception as exc:
        log(f"uia describe_foreground_ui failed: {exc}")
        text = "(no UI tree)"
        _foreground_cache = (time.monotonic(), text)
        return text
