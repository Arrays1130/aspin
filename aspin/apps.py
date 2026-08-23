from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field

from aspin.hotkeys import is_stopped
from aspin.win32util import (
    WindowInfo,
    WindowMatchSpec,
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
        titles=["Notepad", "Untitled - Notepad"],
        processes=["Notepad.exe"],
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
        launch=[["spotify.exe"]],
        titles=["Spotify"],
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


def normalize_app(name: str) -> str:
    cleaned = re.sub(r"\s+", " ", name.strip().lower())
    cleaned = re.sub(r"^(the|ang|yung|si)\s+", "", cleaned)
    cleaned = re.sub(r"\s+(please|nga)$", "", cleaned)
    return _ALIASES.get(cleaned, cleaned)


def get_spec(name: str) -> AppSpec | None:
    return _SPECS.get(normalize_app(name))


def find_apps(text: str) -> list[str]:
    """Return known apps mentioned in speech, longest name first, no duplicates."""
    lowered = re.sub(r"\s+", " ", text.lower())
    keys = sorted(set(list(_ALIASES) + list(_SPECS)), key=len, reverse=True)
    found: list[str] = []
    remaining = lowered
    for key in keys:
        name = _ALIASES.get(key, key if key in _SPECS else None)
        if not name or name not in _SPECS:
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


def _first_launchable(commands: list[list[str]]) -> list[str] | None:
    for command in commands:
        resolved = shutil.which(command[0])
        if resolved:
            return [resolved, *command[1:]]
        if os.path.exists(command[0]):
            return command
    return commands[0] if commands else None


def launch_app(app: str) -> str:
    spec = get_spec(app)
    if spec is None:
        raise ValueError(f"Unknown app '{app}'. Known: {', '.join(sorted(_SPECS))}")
    if spec.startfile:
        try:
            os.startfile(spec.startfile)  # type: ignore[attr-defined]
            return spec.name
        except OSError:
            pass
    command = _first_launchable(spec.launch)
    if command is None:
        raise ValueError(f"No launch command for '{spec.name}'")
    creationflags = 0
    if os.name == "nt" and spec.name in {"terminal", "powershell"} and "wt" not in command[0].lower():
        creationflags = subprocess.CREATE_NEW_CONSOLE  # type: ignore[attr-defined]
    subprocess.Popen(command, creationflags=creationflags)
    return spec.name


def _match_spec(spec: AppSpec) -> WindowMatchSpec:
    return WindowMatchSpec(
        title_fragments=tuple(spec.titles),
        process_names=tuple(spec.processes),
        class_names=tuple(spec.window_classes),
    )


def find_app_window(app: str) -> WindowInfo | None:
    spec = get_spec(app)
    if spec is None:
        return find_window(WindowMatchSpec(title_fragments=(app,)))
    return find_window(_match_spec(spec))


def app_has_window(app: str) -> bool:
    return find_app_window(app) is not None


def focus_app_window(app: str, timeout: float = 6.0) -> bool:
    spec = get_spec(app)
    if spec is None:
        window = find_app_window(app)
        if window is None:
            return False
        return force_foreground(window.hwnd)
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
        time.sleep(0.08)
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
    fragments = [frag.lower() for frag in (spec.titles if spec else [app])]
    processes = [name.lower() for name in (spec.processes if spec else [])]
    if any(frag and frag in title for frag in fragments):
        return True
    if process and any(proc.lower() == process for proc in processes):
        return True
    target = find_app_window(app)
    return bool(target and int(target.hwnd) == int(hwnd))


def open_wait_for(app: str, config_open_wait: float) -> float:
    base = max(float(config_open_wait), 0.22)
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
    }
    if app in slow:
        return max(base, 0.85)
    return base
