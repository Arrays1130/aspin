# CAST Python engine — module map

## Turn flow

1. **STT** (`voice.py`, `stt_queue.py`) — record + Whisper transcribe
2. **Turn** (`turn.py`) — `handle_turn()` orchestrates one utterance
3. **Plan** (`planner.py` → `plan_turn`) — heuristic, Ollama, or streaming Q&A (`qa.py`)
4. **Safety** (`safety.py`) — `review_plan()` before any desktop action
5. **Execute** — sync via `plan_runner.execute_safe_plan()` → `loop.run_plan()` → `executor.execute_action()`, or queued via `action_queue.py` when `presentation_mode` is on

## Policy

`config.runtime_policy(config)` returns `RuntimePolicy` with derived timing for STT, focus, captions, and app launch waits. YAML keys (`action_fast_mode`, `qa_fast_stt`, `presentation_mode`) are unchanged.

## Execution split

| Module | Responsibility |
|--------|----------------|
| `exec_focus.py` | `ensure_app_focused()` — public focus API |
| `exec_apps.py` | `execute_open_app()` |
| `exec_spotify.py` | `execute_play_spotify()` — library search, URI fallback, playback verify |
| `executor.py` | Thin `execute_action` dispatcher + remaining actions |
| `loop.py` | Plan runner, verify/retry, captions |

## Planning split

| Module | Responsibility |
|--------|----------------|
| `planner.py` | Heuristics, `plan_command`, `plan_turn`, session memory |
| `planner_ollama.py` | Ollama arbitration + planner prompts |

## HUD events

`ui_events.py` defines typed dataclasses. `bus.emit_ui()` serializes to the same JSON `type` strings the WinForms `EngineProtocol` already parses. `HudPresenter.cs` raises C# events consumed by `MainForm`.
