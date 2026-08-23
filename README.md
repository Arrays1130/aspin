# Aspin

Local/offline **verbal** desktop agent. Kausapin mo lang; Aspin mismo ang magbubukas ng apps at magta-type. Core planning talks to **Ollama on localhost only**. No cloud API keys.

Windows-first v0: **Visual Studio 2022** WinForms HUD + Python engine. Voice in, mouse/keyboard out.

## Open in Visual Studio 2022

1. Double-click `Aspin.sln`, or in VS: **File → Open → Project/Solution**.
2. Startup project: **Aspin** (`src/Aspin.Desktop`).
3. Press **F5**.
4. Wait until status is **LISTENING** / READY (first run downloads the Whisper model from `aspin.yaml` — currently **small**).
5. Speak **CAST** + utos in English or Tagalog (always-listen requires the wake word; follow-ups work for ~60s after a command).

Starting Aspin kills any old `Aspin.exe` so you are not talking to a stale engine. Yellow **Heard:** line + caption show what it caught; noise like “Aya aya” asks you to repeat instead of acting.

## Video demo

After READY, say:

- **“Aspin demo”**
- **“gawin mo yung demo”**
- **“video demo”**

That sequence matches the on-device computer-use beats: yellow captions (`SA KANYA NA` … `NAG SPAWN`), Terminal `echo Hello world!`, Google `photos of dogs`, Spotify **Back in Black**, bring windows closer / tile, spawn Notepad, then an orange on-screen answer for RAM (no browser).

For a smoother demo recording, set `presentation_mode: true` in `aspin.yaml` (faster listen overlap / shorter planner timeout). Confirm stays on for risky actions. Follow-up hold is capped at **90 seconds**. Keep `presentation_mode: false` for daily use.

Always-listen requires the wake word **CAST** / **Aspin** before acting (except during the short follow-up window after a successful command).

Plan only:

```powershell
py -m aspin --dry-run "Aspin demo"
```


## Requirements

- Windows 10/11
- Visual Studio 2022 with **.NET desktop development**
- Python 3.11+ (`py --version`)
- Optional: [Ollama](https://ollama.com) with `qwen2.5:7b` (or `llama3.1:8b` / `qwen2.5:14b` if you have RAM)

Without Ollama, Aspin still runs demo phrases through a built-in heuristic planner (airplane mode is fine).

## Setup

```powershell
cd C:\Users\PERSONAL\Projects\aspin
py -m pip install -r requirements.txt
```

Optional local model:

```powershell
ollama pull qwen2.5:7b
```

Edit `aspin.yaml` to change the model name. Keep `allow_remote_llm: false` so Ollama stays on localhost.

## Run

Voice (default):

```powershell
py -m aspin
```

One utterance then act:

```powershell
py -m aspin --listen-once
```

Text mode (debug only):

```powershell
py -m aspin --text
```

One shot (this **will** move the mouse/keyboard):

```powershell
py -m aspin -c "open notepad and type hello from aspin"
```

Plan only, no input events:

```powershell
py -m aspin --dry-run "open terminal and type Hello world!"
py -m aspin --dry-run "Aspin demo"
```


## Safety

- Panic: **Ctrl+Shift+Esc** (on Windows this also opens Task Manager; use **Ctrl+Shift+F9** instead)
- Failsafe: slam the mouse into the **top-left corner**
- v0 refuses deletes, sends, purchases, system-settings changes, Alt+F4, and Win-key combos
- Ambiguous / low-confidence risky actions (type, click, close, move, press keys) ask for voice confirm (`oo` / `hindi`)
- Every command is appended to `logs/actions.jsonl` (redacted + rotated around 2MB)

Status prints `LISTENING`, `PLANNING`, `ACTING`, or `STOPPED` so you know who has the keyboard.

## Config

See `aspin.yaml`:

- `ollama_url` — default `http://127.0.0.1:11434` (localhost only unless `allow_remote_llm: true`)
- `allow_remote_llm` — keep `false` for offline/local-only Ollama
- `save_audio_artifacts` / `save_frame_artifacts` — rotate debug WAV/screenshots under `logs/`
- `confirm_ttl_seconds` — voice confirm expires after this many seconds (default 45)
- `model` — local Ollama tag (default in yaml: `qwen2.5:7b`)
- `whisper_model` — default `small` (use `base` for faster CPU, `medium` for best accuracy)
- `presentation_mode` — `false` for daily use; `true` for demos (does **not** turn off confirm)
- `mouse_duration` / `type_interval` — human-like motion, no teleport

Debug telemetry (off by default): set `ASPIN_DEBUG=1` to write `debug-aspin.log`. Optional `ASPIN_DEBUG_INGEST` for a local ingest URL.

## Desktop bridge protocol

The Visual Studio HUD runs the Python engine as `py -m aspin --serve` and talks over stdin/stdout JSON lines.

Engine → HUD events:

| `type` | Meaning |
|--------|---------|
| `ready` | Voice warmup succeeded (`voice_ready: true`) |
| `not_ready` | Voice warmup failed — HUD shows **DEGRADED** |
| `status` | `WARMING` / `LISTENING` / `PLANNING` / `ACTING` / `STOPPED` / `DEGRADED` |
| `heard` / `will_do` / `error` / `caption` / `overlay` | UI updates |
| `response` | Request envelope: `{op, status, id?, error?, code?}` |
| `done` | Listen finished (`code`, optional `id`) |
| `bye` | Shutdown complete |

HUD → engine ops:

| `op` | Meaning |
|------|---------|
| `listen` | Start one listen cycle (`wake`, `id`) |
| `stop` | Cancel listen / actions |
| `rewarm` | Retry Whisper/mic warmup after **DEGRADED** |
| `shutdown` / `quit` | Stop the engine |

Rejected listens (busy / not ready) return `response.status=rejected|error` with **non-zero** `done.code` so the HUD does not treat them as success.

## Troubleshooting DEGRADED

If status is **DEGRADED** / **WARN**:

1. Click **RETRY VOICE** in the HUD (sends `rewarm`) — no full app restart needed.
2. Check Windows mic permission for CAST / Python.
3. Confirm Whisper model download for `whisper_model` in `aspin.yaml` (`base` / `small` / `medium`).
4. If CUDA errors appear, set `whisper_device: cpu`.
5. Console log will show `Voice warmup failed: …`.

Ollama is optional. Keep `allow_remote_llm: false` so planning stays on localhost; the “no cloud API keys” promise still holds unless you explicitly opt into a remote Ollama URL.

## Development / testing

```powershell
# Python unit + daemon protocol tests
py -m unittest discover -s tests -p "test_*.py"

# C# protocol parser tests
dotnet test tests/Aspin.Desktop.Tests/Aspin.Desktop.Tests.csproj --configuration Release
```

CI runs both suites on Windows via `.github/workflows/ci.yml`.

HUD **SETTINGS** (gear / Settings pill) edits common `aspin.yaml` keys through validated Python (`aspin.config_io`), including the Ollama `model`. Changing Whisper model/device auto-triggers a voice rewarm when the engine is already running.

