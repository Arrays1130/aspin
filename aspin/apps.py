from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from aspin.config import RuntimePolicy
from aspin.hotkeys import is_stopped
from aspin.win32util import (
    WindowInfo,
    WindowMatchSpec,
    enumerate_windows,
    find_window,
    force_foreground,
    get_foreground_hwnd,
    get_window_title,
)


@dataclass(frozen=True)
class AppSpec:
    name: str
    launch: list[list[str]]
    titles: list[str]
    wrap_hello_echo: bool = False
    startfile: str | None = None
    processes: list[str] = field(default_factory=list)
    window_classes: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DynamicAppEntry:
    """Installed app discovered from Start Menu, App Paths, or open windows."""

    name: str
    title_fragments: tuple[str, ...]
    launch_target: str
    exe_path: str = ""
    processes: tuple[str, ...] = ()


_SPECS: dict[str, AppSpec] = {
    "terminal": AppSpec(
        name="terminal",
        launch=[["wt.exe"], ["wt"], ["cmd.exe"]],
        titles=["Windows Terminal", "Command Prompt", "cmd.exe", "PowerShell"],
        processes=["WindowsTerminal.exe", "wt.exe", "cmd.exe", "conhost.exe", "powershell.exe", "pwsh.exe"],
        window_classes=["CASCADIA_HOSTING_WINDOW_CLASS", "ConsoleWindowClass"],
        wrap_hello_echo=True,
    ),
    "powershell": AppSpec(
        name="powershell",
        launch=[["pwsh.exe"], ["powershell.exe"]],
        titles=["PowerShell", "pwsh"],
        processes=["powershell.exe", "pwsh.exe", "WindowsTerminal.exe"],
        window_classes=["CASCADIA_HOSTING_WINDOW_CLASS", "ConsoleWindowClass"],
        wrap_hello_echo=True,
    ),
    "notepad": AppSpec(
        name="notepad",
        launch=[["notepad.exe"]],
        titles=["Notepad", "Untitled - Notepad", "Notepad -"],
        processes=["Notepad.exe", "notepad.exe"],
        window_classes=["Notepad", "NotepadWindow"],
        startfile="notepad",
    ),
    "browser": AppSpec(
        name="browser",
        launch=[["msedge.exe"], ["chrome.exe"], ["firefox.exe"]],
        titles=["Microsoft Edge", "Google Chrome", "Firefox", "Chrome"],
        processes=["msedge.exe", "chrome.exe", "firefox.exe"],
        startfile="https://www.google.com",
    ),
    "chrome": AppSpec(
        name="chrome",
        launch=[["chrome.exe"]],
        titles=["Google Chrome", "Chrome"],
        processes=["chrome.exe"],
    ),
    "edge": AppSpec(
        name="edge",
        launch=[["msedge.exe"]],
        titles=["Microsoft Edge", "Edge"],
        processes=["msedge.exe"],
    ),
    "spotify": AppSpec(
        name="spotify",
        launch=[
            [os.path.expandvars(r"%APPDATA%\Spotify\Spotify.exe")],
            [os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WindowsApps\Spotify.exe")],
            [os.path.expandvars(r"%PROGRAMFILES%\Spotify\Spotify.exe")],
            [os.path.expandvars(r"%PROGRAMFILES(X86)%\Spotify\Spotify.exe")],
            ["spotify.exe"],
        ],
        titles=["Spotify", "Spotify Premium", "Spotify Free"],
        processes=["Spotify.exe"],
        startfile="spotify:",
    ),
    "explorer": AppSpec(
        name="explorer",
        launch=[["explorer.exe"]],
        titles=["File Explorer", "Explorer"],
        processes=["explorer.exe"],
        startfile="explorer",
    ),
    "calculator": AppSpec(
        name="calculator",
        launch=[["calc.exe"]],
        titles=["Calculator"],
        processes=["CalculatorApp.exe", "ApplicationFrameHost.exe", "calc.exe"],
        startfile="calculator:",
    ),
    "paint": AppSpec(
        name="paint",
        launch=[["mspaint.exe"]],
        titles=["Paint"],
        processes=["mspaint.exe", "PaintApp.exe"],
    ),
    "vscode": AppSpec(
        name="vscode",
        launch=[["code.exe"], ["code"]],
        titles=["Visual Studio Code", "Code"],
        processes=["Code.exe"],
    ),
    "youtube": AppSpec(
        name="youtube",
        launch=[["msedge.exe"], ["chrome.exe"]],
        titles=["YouTube", "Microsoft Edge", "Google Chrome"],
        startfile="https://www.youtube.com",
    ),
    "discord": AppSpec(
        name="discord",
        launch=[["discord.exe"]],
        titles=["Discord"],
        startfile="discord:",
    ),
    "word": AppSpec(
        name="word",
        launch=[["winword.exe"]],
        titles=["Word", "Microsoft Word"],
        processes=["WINWORD.EXE"],
    ),
    "excel": AppSpec(
        name="excel",
        launch=[["excel.exe"]],
        titles=["Excel", "Microsoft Excel"],
        processes=["EXCEL.EXE"],
    ),
    "outlook": AppSpec(
        name="outlook",
        launch=[["outlook.exe"], ["olk.exe"]],
        titles=["Outlook", "Mail"],
        processes=["OUTLOOK.EXE", "olk.exe"],
        startfile="outlook:",
    ),
    "photos": AppSpec(
        name="photos",
        launch=[],
        titles=["Photos", "Microsoft Photos"],
        startfile="ms-photos:",
    ),
}

_ALIASES = {
    "windows terminal": "terminal",
    "wt": "terminal",
    "cmd": "terminal",
    "command prompt": "terminal",
    "console": "terminal",
    "pwsh": "powershell",
    "notes": "notepad",
    "note pad": "notepad",
    "pekines": "notepad",
    "pectines": "notepad",
    "pickines": "notepad",
    "noteped": "notepad",
    "nootpad": "notepad",
    "google": "browser",
    "google chrome": "chrome",
    "microsoft edge": "edge",
    "file explorer": "explorer",
    "windows explorer": "explorer",
    "this pc": "explorer",
    "files": "explorer",
    "calc": "calculator",
    "calcu": "calculator",
    "vs code": "vscode",
    "visual studio code": "vscode",
    "code": "vscode",
    "you tube": "youtube",
    "yt": "youtube",
    "butify": "spotify",
    "spotfy": "spotify",
    "spoti": "spotify",
    "microsoft word": "word",
    "ms word": "word",
    "msword": "word",
    "winword": "word",
    "microsoft excel": "excel",
    "ms excel": "excel",
    "spreadsheet": "excel",
    "outlook": "outlook",
    "microsoft outlook": "outlook",
    "mail": "outlook",
    "email": "outlook",
    "photos": "photos",
    "microsoft photos": "photos",
    "larawan": "photos",
    "mga larawan": "photos",
}

_CATALOG_TTL_SECONDS = 300.0
_dynamic_catalog: dict[str, DynamicAppEntry] = {}
_catalog_loaded_at = 0.0
_SKIP_SHORTCUT = re.compile(r"(uninstall|unins000|update|updater|setup|install)", re.I)


def _clean_display_name(name: str) -> str:
    cleaned = re.sub(r"\s+", " ", name.strip())
    cleaned = re.sub(r"\.lnk$", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\.exe$", "", cleaned, flags=re.I)
    return cleaned


def _should_skip_name(name: str) -> bool:
    return bool(_SKIP_SHORTCUT.search(name)) or len(name.strip()) < 2


def _add_catalog_entry(
    catalog: dict[str, DynamicAppEntry],
    *,
    name: str,
    launch_target: str,
    exe_path: str = "",
    processes: tuple[str, ...] = (),
) -> None:
    display = _clean_display_name(name)
    if _should_skip_name(display):
        return
    key = display.lower()
    if key in _SPECS or key in _ALIASES:
        return
    if key in catalog and catalog[key].launch_target:
        return
    catalog[key] = DynamicAppEntry(
        name=display,
        title_fragments=(display,),
        launch_target=launch_target,
        exe_path=exe_path,
        processes=processes,
    )


def _load_start_menu_shortcuts(catalog: dict[str, DynamicAppEntry]) -> None:
    roots = [
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu",
        Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft" / "Windows" / "Start Menu",
    ]
    for root in roots:
        if not root.is_dir():
            continue
        try:
            for path in root.rglob("*.lnk"):
                try:
                    _add_catalog_entry(
                        catalog,
                        name=path.stem,
                        launch_target=str(path),
                    )
                except OSError:
                    continue
        except OSError:
            continue


def _load_desktop_shortcuts(catalog: dict[str, DynamicAppEntry]) -> None:
    roots = [Path.home() / "Desktop"]
    public = os.environ.get("PUBLIC")
    if public:
        roots.append(Path(public) / "Desktop")
    for root in roots:
        if not root.is_dir():
            continue
        try:
            for path in root.glob("*.lnk"):
                try:
                    _add_catalog_entry(catalog, name=path.stem, launch_target=str(path))
                except OSError:
                    continue
        except OSError:
            continue


def _load_get_start_apps(catalog: dict[str, DynamicAppEntry]) -> None:
    """Windows Start apps (Win32 + Store) via Get-StartApps. Slow — warmup only."""
    if sys.platform != "win32":
        return
    try:
        completed = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=int(getattr(subprocess, "CREATE_NO_WINDOW", 0)),
        )
    except (OSError, subprocess.TimeoutExpired):
        return
    if completed.returncode != 0 or not (completed.stdout or "").strip():
        return
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError:
        return
    rows = payload if isinstance(payload, list) else [payload]
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("Name") or "").strip()
        app_id = str(row.get("AppID") or "").strip()
        if not name or not app_id:
            continue
        _add_catalog_entry(
            catalog,
            name=name,
            launch_target="shell:AppsFolder\\" + app_id,
        )


def _load_app_paths_registry(catalog: dict[str, DynamicAppEntry]) -> None:
    if sys.platform != "win32":
        return
    try:
        import winreg
    except ImportError:
        return
    roots = (
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"),
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"),
    )
    for hive, subkey in roots:
        try:
            with winreg.OpenKey(hive, subkey) as key:
                index = 0
                while True:
                    try:
                        name = winreg.EnumKey(key, index)
                    except OSError:
                        break
                    index += 1
                    try:
                        with winreg.OpenKey(key, name) as app_key:
                            path, _ = winreg.QueryValueEx(app_key, None)
                    except OSError:
                        continue
                    if not path or not isinstance(path, str):
                        continue
                    display = Path(name).stem or name
                    _add_catalog_entry(
                        catalog,
                        name=display,
                        launch_target=path,
                        exe_path=path,
                        processes=(Path(path).name,),
                    )
        except OSError:
            continue


def _load_running_windows(catalog: dict[str, DynamicAppEntry]) -> None:
    if sys.platform != "win32":
        return
    try:
        windows = enumerate_windows(skip_agent=True)
    except Exception:
        return
    for window in windows:
        title = (window.title or "").strip()
        if not title or len(title) < 2:
            continue
        # Prefer the left segment of "Doc - App" style titles.
        primary = title.split(" - ")[-1].strip() if " - " in title else title
        if _should_skip_name(primary):
            continue
        key = primary.lower()
        if key in _SPECS or key in _ALIASES or key in catalog:
            continue
        process = (window.process_name or "").strip()
        catalog[key] = DynamicAppEntry(
            name=primary,
            title_fragments=(primary, title),
            launch_target="",
            exe_path="",
            processes=(process,) if process else (),
        )


def refresh_dynamic_catalog(
    *, force: bool = False, include_start_apps: bool = False
) -> dict[str, DynamicAppEntry]:
    """Load Start Menu / App Paths / open-window catalog with a short TTL cache."""
    global _dynamic_catalog, _catalog_loaded_at
    now = time.monotonic()
    if not force and _dynamic_catalog and now - _catalog_loaded_at < _CATALOG_TTL_SECONDS:
        return _dynamic_catalog
    catalog: dict[str, DynamicAppEntry] = {}
    if sys.platform == "win32":
        try:
            _load_start_menu_shortcuts(catalog)
        except Exception:
            pass
        try:
            _load_desktop_shortcuts(catalog)
        except Exception:
            pass
        try:
            _load_app_paths_registry(catalog)
        except Exception:
            pass
        try:
            _load_running_windows(catalog)
        except Exception:
            pass
        if include_start_apps:
            try:
                _load_get_start_apps(catalog)
            except Exception:
                pass
    _dynamic_catalog = catalog
    _catalog_loaded_at = now
    return _dynamic_catalog


def get_dynamic_catalog() -> dict[str, DynamicAppEntry]:
    return refresh_dynamic_catalog()


def warm_app_catalog() -> int:
    """Preload Start Menu / Store apps so CAST can open anything installed."""
    catalog = refresh_dynamic_catalog(force=True, include_start_apps=True)
    return len(catalog)


def resolve_spoken_app(name: str) -> str:
    """Resolve a spoken app name via specs, aliases, and installed-app catalog."""
    cleaned = normalize_app(name)
    if get_any_spec(cleaned):
        return cleaned
    refresh_dynamic_catalog(force=False)
    resolved = normalize_app(name)
    if get_any_spec(resolved):
        return resolved
    return resolved or cleaned


def _fuzzy_catalog_match(name: str) -> str | None:
    catalog = get_dynamic_catalog()
    if not catalog:
        return None
    needle = name.lower().strip()
    if needle in catalog:
        return catalog[needle].name
    tokens = [token for token in re.findall(r"[a-z0-9]+", needle) if token]
    if not tokens:
        return None
    best_key: str | None = None
    best_score = 0.0
    for key, entry in catalog.items():
        key_tokens = [token for token in re.findall(r"[a-z0-9]+", key) if token]
        if not key_tokens:
            continue
        if key == needle or key.startswith(needle + " ") or needle.startswith(key + " "):
            return entry.name
        hits = sum(1 for token in tokens if token in key_tokens)
        if hits < len(tokens):
            continue
        coverage = hits / max(len(key_tokens), 1)
        score = coverage
        if needle in key:
            score = max(score, 0.75)
        if score > best_score:
            best_score = score
            best_key = key
    if best_key is not None and best_score >= 0.55:
        return catalog[best_key].name
    return None


def _find_start_menu_launch(name: str) -> str | None:
    """Best-effort Start Menu shortcut for an arbitrary app name."""
    needle = re.sub(r"\s+", " ", name.strip().lower())
    if not needle or _should_skip_name(name):
        return None
    roots = [
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu",
        Path(os.environ.get("PROGRAMDATA", "")) / "Microsoft" / "Windows" / "Start Menu",
    ]
    exact: str | None = None
    best_path: str | None = None
    best_score = 0.0
    for root in roots:
        if not root.is_dir():
            continue
        try:
            for path in root.rglob("*.lnk"):
                stem = _clean_display_name(path.stem).lower()
                if _should_skip_name(stem):
                    continue
                if stem == needle:
                    exact = str(path)
                    break
                if needle in stem or stem in needle:
                    score = min(len(needle), len(stem)) / max(len(stem), len(needle), 1)
                    if score > best_score:
                        best_score = score
                        best_path = str(path)
        except OSError:
            continue
        if exact:
            break
    if exact:
        return exact
    if best_path and best_score >= 0.55:
        return best_path
    return None


def _find_running_window(name: str) -> WindowInfo | None:
    """Match any visible window by title or process name."""
    needle = re.sub(r"\s+", " ", name.strip().lower())
    if not needle:
        return None
    best: WindowInfo | None = None
    best_score = 0.0
    for window in enumerate_windows(skip_agent=True):
        title = (window.title or "").lower()
        process = (window.process_name or "").lower()
        process_stem = Path(process).stem if process else ""
        candidates = [title, process, process_stem]
        for candidate in candidates:
            if not candidate:
                continue
            if candidate == needle or needle == process_stem:
                return window
            if needle in candidate or candidate in needle:
                score = min(len(needle), len(candidate)) / max(len(candidate), len(needle), 1)
                if score > best_score:
                    best_score = score
                    best = window
    if best is not None and best_score >= 0.55:
        return best
    return None


def _fuzzy_known_app(name: str) -> str | None:
    """Map near-miss STT app names to a built-in spec (notepad, spotify, ...)."""
    from difflib import SequenceMatcher

    needle = name.lower().strip()
    if len(needle) < 5:
        return None
    candidates = set(_SPECS.keys()) | set(_ALIASES.values())
    best: str | None = None
    best_ratio = 0.0
    for cand in candidates:
        ratio = SequenceMatcher(None, needle, cand).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best = cand
    if best and best_ratio >= 0.72:
        return best
    return None


_APP_SLUG_REPAIRS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bpekines\b", re.I), "notepad"),
    (re.compile(r"\bpectines\b", re.I), "notepad"),
    (re.compile(r"\bpickines\b", re.I), "notepad"),
    (re.compile(r"\bnoteped\b", re.I), "notepad"),
    (re.compile(r"\bnootpad\b", re.I), "notepad"),
    (re.compile(r"\bnote pad\b", re.I), "notepad"),
    (re.compile(r"\bnote bad\b", re.I), "notepad"),
]


def _repair_app_slug(name: str) -> str:
    slug = re.sub(r"\s+", " ", name.strip().lower())
    slug = re.sub(r"^(the|ang|yung|si)\s+", "", slug)
    slug = re.sub(r"\s+(please|nga)$", "", slug)
    for pattern, replacement in _APP_SLUG_REPAIRS:
        slug = pattern.sub(replacement, slug)
    return slug.strip()


def normalize_app(name: str) -> str:
    cleaned = _repair_app_slug(name)
    if cleaned in _ALIASES:
        return _ALIASES[cleaned]
    if cleaned in _SPECS:
        return cleaned
    catalog = get_dynamic_catalog()
    if cleaned in catalog:
        return catalog[cleaned].name
    fuzzy = _fuzzy_catalog_match(cleaned)
    if fuzzy:
        return fuzzy
    known = _fuzzy_known_app(cleaned)
    if known:
        return known
    return cleaned


def get_spec(name: str) -> AppSpec | None:
    return _SPECS.get(normalize_app(name))


def get_dynamic_spec(name: str) -> DynamicAppEntry | None:
    cleaned = normalize_app(name)
    catalog = get_dynamic_catalog()
    entry = catalog.get(cleaned.lower())
    if entry is not None:
        return entry
    # normalize_app may have returned a display-cased dynamic name.
    for key, value in catalog.items():
        if value.name.lower() == cleaned.lower():
            return value
    return None


def get_any_spec(name: str) -> AppSpec | DynamicAppEntry | None:
    return get_spec(name) or get_dynamic_spec(name)


def find_apps(text: str) -> list[str]:
    """Return known apps mentioned in speech, longest name first, no duplicates."""
    lowered = re.sub(r"\s+", " ", text.lower())
    catalog = get_dynamic_catalog()
    keys = sorted(
        set(list(_ALIASES) + list(_SPECS) + list(catalog.keys())),
        key=len,
        reverse=True,
    )
    found: list[str] = []
    remaining = lowered
    for key in keys:
        if key in _ALIASES:
            name = _ALIASES[key]
        elif key in _SPECS:
            name = key
        elif key in catalog:
            name = catalog[key].name
        else:
            continue
        pattern = r"\b" + re.escape(key) + r"\b"
        if re.search(pattern, remaining):
            if name not in found:
                found.append(name)
            remaining = re.sub(pattern, " ", remaining)
    return found


def wrap_typed_text(app: str, text: str) -> str:
    spec = get_spec(app)
    stripped = text.strip().strip('"').strip("'")
    stripped = re.sub(r"[.!?]+$", "", stripped).strip()
    if spec and spec.wrap_hello_echo:
        lower = stripped.lower()
        if "hello world" in lower and not lower.startswith(("echo ", "write-output ", "python ")):
            return "echo Hello world!"
    return stripped


def _is_stub_launch_path(path: str) -> bool:
    """True for 0-byte files or tiny Microsoft Store aliases that do not start the app."""
    if not path:
        return False
    lowered = path.replace("/", "\\").lower()
    try:
        size = os.path.getsize(path)
    except OSError:
        return "\\windowsapps\\" in lowered
    if size == 0:
        return True
    if "\\windowsapps\\" in lowered and size < 8192:
        return True
    return False


def _first_launchable(commands: list[list[str]]) -> list[str] | None:
    for command in commands:
        resolved = shutil.which(command[0])
        candidate = [resolved, *command[1:]] if resolved else command
        path = candidate[0]
        if _is_stub_launch_path(path):
            continue
        if resolved or os.path.exists(path):
            return candidate
    return None


def _is_apps_folder_target(target: str) -> bool:
    return target.lower().startswith("shell:appsfolder")


def _launch_apps_folder(target: str) -> None:
    subprocess.Popen(["explorer.exe", target])


def _launch_via_windows_start(name: str) -> bool:
    """Last-resort: `start "" Name` for anything Windows can resolve."""
    slug = re.sub(r"\s+", " ", (name or "").strip())
    if not slug or _should_skip_name(slug):
        return False
    if re.search(r"[&|<>^]", slug):
        return False
    if sys.platform != "win32":
        return False
    try:
        subprocess.Popen(
            ["cmd", "/c", "start", "", slug],
            creationflags=int(getattr(subprocess, "CREATE_NO_WINDOW", 0)),
        )
        return True
    except OSError:
        return False


def launch_app(app: str) -> str:
    spec = get_spec(app)
    if spec is not None:
        if spec.name == "spotify" and spec.startfile:
            try:
                os.startfile(spec.startfile)  # type: ignore[attr-defined]
                return spec.name
            except OSError:
                pass
        command = _first_launchable(spec.launch)
        if command is not None and (os.path.exists(command[0]) or shutil.which(command[0])):
            try:
                creationflags = 0
                if os.name == "nt" and spec.name in {"terminal", "powershell"} and "wt" not in command[0].lower():
                    creationflags = subprocess.CREATE_NEW_CONSOLE  # type: ignore[attr-defined]
                subprocess.Popen(command, creationflags=creationflags)
                return spec.name
            except OSError:
                pass
        if spec.startfile:
            try:
                os.startfile(spec.startfile)  # type: ignore[attr-defined]
                return spec.name
            except OSError:
                pass
        if command is not None:
            try:
                creationflags = 0
                if os.name == "nt" and spec.name in {"terminal", "powershell"} and "wt" not in command[0].lower():
                    creationflags = subprocess.CREATE_NEW_CONSOLE  # type: ignore[attr-defined]
                subprocess.Popen(command, creationflags=creationflags)
                return spec.name
            except OSError:
                pass
        shortcut = _find_start_menu_launch(spec.name) or _find_start_menu_launch(app)
        if shortcut:
            try:
                os.startfile(shortcut)  # type: ignore[attr-defined]
                return spec.name
            except OSError:
                pass
        raise ValueError(f"Cannot launch '{spec.name}'. Check Start Menu or install it.")

    dynamic = get_dynamic_spec(app)
    if dynamic is None:
        refresh_dynamic_catalog(force=False)
        dynamic = get_dynamic_spec(app)
    if dynamic is None:
        shortcut = _find_start_menu_launch(app)
        if shortcut:
            try:
                os.startfile(shortcut)  # type: ignore[attr-defined]
                return normalize_app(app)
            except OSError:
                pass
        if _launch_via_windows_start(app):
            return normalize_app(app)
        raise ValueError(
            f"Unknown app '{app}'. Say CAST open + the Start Menu name."
        )
    target = dynamic.launch_target or dynamic.exe_path
    if not target:
        shortcut = _find_start_menu_launch(app) or _find_start_menu_launch(dynamic.name)
        if shortcut:
            try:
                os.startfile(shortcut)  # type: ignore[attr-defined]
                return dynamic.name
            except OSError:
                pass
        if _launch_via_windows_start(dynamic.name) or _launch_via_windows_start(app):
            return dynamic.name
        raise ValueError(
            f"Unknown app '{dynamic.name}'. Open it from Start Menu once, then say CAST focus it."
        )
    try:
        if _is_apps_folder_target(target):
            _launch_apps_folder(target)
            return dynamic.name
        os.startfile(target)  # type: ignore[attr-defined]
        return dynamic.name
    except OSError:
        if dynamic.exe_path and os.path.exists(dynamic.exe_path):
            subprocess.Popen([dynamic.exe_path])
            return dynamic.name
        if _launch_via_windows_start(dynamic.name) or _launch_via_windows_start(app):
            return dynamic.name
        raise ValueError(
            f"Could not launch '{dynamic.name}'. Try opening it manually, then say CAST focus it."
        ) from None


def _match_spec(spec: AppSpec) -> WindowMatchSpec:
    return WindowMatchSpec(
        title_fragments=tuple(spec.titles),
        process_names=tuple(spec.processes),
        class_names=tuple(spec.window_classes),
    )


def find_app_window(app: str, *, for_close: bool = False) -> WindowInfo | None:
    spec = get_spec(app)
    if spec is not None:
        return find_window(_match_spec(spec), for_close=for_close)
    dynamic = get_dynamic_spec(app)
    if dynamic is not None:
        return find_window(
            WindowMatchSpec(
                title_fragments=dynamic.title_fragments,
                process_names=dynamic.processes,
            ),
            for_close=for_close,
        )
    running = _find_running_window(app)
    if running is not None:
        return running
    return find_window(WindowMatchSpec(title_fragments=(app,)), for_close=for_close)


def close_app_window(
    app: str | None = None,
    *,
    title: str | None = None,
    allow_foreground: bool = False,
) -> tuple[bool, str, str | None]:
    """Close a window by app name or title. Returns (ok, message, remembered_app)."""
    from aspin.win32util import (
        close_window_hwnd,
        find_hwnd_by_title,
        force_foreground,
        get_foreground_hwnd,
        get_window_title,
        hwnd_still_open,
        is_agent_window,
        window_rect,
    )

    window = None
    label = app or title or "window"
    closed_app = (app or "").strip().lower() or None
    app_key = normalize_app(app) if app else ""
    if app:
        window = find_app_window(app, for_close=True)
        if window is None and app_key == "spotify":
            try:
                os.startfile("spotify:")  # type: ignore[attr-defined]
                time.sleep(0.55)
                window = find_app_window(app, for_close=True)
            except OSError:
                pass
    if window is None and title:
        hwnd = find_hwnd_by_title([title])
        if hwnd:
            rect = window_rect(hwnd) or (0, 0, 0, 0)
            left, top, right, bottom = rect
            window = WindowInfo(
                hwnd=int(hwnd),
                title=get_window_title(hwnd) or title,
                left=left,
                top=top,
                width=max(right - left, 0),
                height=max(bottom - top, 0),
            )
            label = window.title or title
    if window is None and allow_foreground:
        hwnd = get_foreground_hwnd()
        if hwnd:
            from aspin.win32util import _process_name_for_hwnd

            title_text = get_window_title(hwnd) or "foreground"
            process = _process_name_for_hwnd(hwnd) or ""
            if is_agent_window(title_text, process):
                return (
                    False,
                    "Hindi ko isasara ang CAST. Sabihin ang app name — hal. close Spotify.",
                    None,
                )
            rect = window_rect(hwnd) or (0, 0, 0, 0)
            left, top, right, bottom = rect
            window = WindowInfo(
                hwnd=int(hwnd),
                title=title_text,
                left=left,
                top=top,
                width=max(right - left, 0),
                height=max(bottom - top, 0),
            )
            label = title_text
            if not closed_app:
                closed_app = None
    if window is None:
        if app:
            return False, f"Walang nakitang window para sa {app}. Baka naka-tray lang.", closed_app
        return False, f"no window for {label}", closed_app

    if window.isMinimized:
        window.restore()
        time.sleep(0.05)
    force_foreground(window.hwnd)
    time.sleep(0.04)
    close_window_hwnd(window.hwnd)
    time.sleep(0.12)
    if hwnd_still_open(window.hwnd):
        fg = get_foreground_hwnd()
        safe_alt_f4 = fg == window.hwnd or (app and foreground_matches_app(app_key or app))
        if safe_alt_f4:
            try:
                import pyautogui

                pyautogui.hotkey("alt", "f4")
            except Exception:
                pass
            time.sleep(0.10)
    if hwnd_still_open(window.hwnd):
        return False, f"Hindi ma-close ang {label}. I-click manually sa X.", closed_app or app
    if not closed_app and window.title:
        guess = re.split(r"\s*[-—|•]\s*", window.title)[-1].strip().lower()
        if guess:
            closed_app = guess.split()[0] if guess else None
    message = f"closed {label}"
    if app_key == "spotify" or closed_app == "spotify":
        message += " (window lang — maaaring naka-tray pa ang Spotify)"
    return True, message, closed_app


def app_has_window(app: str) -> bool:
    return find_app_window(app) is not None


def app_process_running(app: str) -> bool:
    """True when a known app process is still running (e.g. Spotify in tray)."""
    import subprocess

    spec = get_spec(app)
    if spec is None or not spec.processes:
        return False
    try:
        out = subprocess.check_output(
            ["tasklist", "/FO", "CSV", "/NH"],
            text=True,
            errors="ignore",
            timeout=5,
        )
    except Exception:
        return False
    lower = out.lower()
    return any(proc.lower() in lower for proc in spec.processes)


def focus_app_window(app: str, timeout: float = 6.0) -> bool:
    poll = 0.05
    deadline = time.time() + timeout
    while time.time() < deadline:
        if is_stopped():
            return False
        window = find_app_window(app)
        if window is not None:
            if window.isMinimized:
                window.restore()
            if force_foreground(window.hwnd):
                return True
        time.sleep(poll)
    return False


def foreground_matches_app(app: str) -> bool:
    """True when the current foreground window looks like the target app."""
    hwnd = get_foreground_hwnd()
    if not hwnd:
        return False
    title = get_window_title(hwnd).lower()
    process = ""
    try:
        from aspin.win32util import _process_name_for_hwnd

        process = (_process_name_for_hwnd(hwnd) or "").lower()
    except Exception:
        process = ""
    spec = get_spec(app)
    if spec is not None:
        fragments = [frag.lower() for frag in spec.titles]
        processes = [name.lower() for name in spec.processes]
    else:
        dynamic = get_dynamic_spec(app)
        fragments = [frag.lower() for frag in (dynamic.title_fragments if dynamic else (app,))]
        processes = [name.lower() for name in (dynamic.processes if dynamic else ())]
    if any(frag and frag in title for frag in fragments):
        return True
    if process and any(proc.lower() == process or proc.lower().replace(".exe", "") in process for proc in processes):
        return True
    target = find_app_window(app)
    return bool(target and int(target.hwnd) == int(hwnd))


def open_wait_for(
    app: str,
    config_open_wait: float,
    *,
    fast: bool = False,
    policy: RuntimePolicy | None = None,
) -> float:
    use_fast = fast or (policy.action_fast if policy else False)
    base = max(float(config_open_wait), 0.15 if use_fast else 0.22)
    if policy and policy.open_wait_scale != 1.0:
        base *= policy.open_wait_scale
    slow = {
        "browser",
        "chrome",
        "edge",
        "spotify",
        "word",
        "excel",
        "outlook",
        "youtube",
        "discord",
        "terminal",
        "powershell",
    }
    if app in slow:
        return max(base, 0.50 if fast else 0.85)
    return base
