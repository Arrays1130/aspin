# Aspin

Local **verbal** desktop agent. Kausapin mo lang; Aspin mismo ang magbubukas ng apps at magta-type. **Desktop control** (open/type/click) stays on-device via heuristics + optional **Ollama on localhost**. **Hard Q&A** can use cloud **Gemini** when `GEMINI_API_KEY` is set.

Windows-first v0: **Visual Studio 2022** WinForms HUD + Python engine. Voice in, mouse/keyboard out.

## Architecture (one turn pipeline)

Every utterance follows the same path — fast modes are **policy flags**, not scattered special cases in `__main__.py`:

```
Mic → stt_queue → turn.handle_turn → planner.plan_turn → safety.review_plan → loop.run_plan / action_queue
```

| Module | Role |
|--------|------|
| `aspin/turn.py` | Single entry: cleanup → plan → confirm → execute or enqueue |
| `aspin/planner.py` + `planner_ollama.py` | Heuristic + Ollama planning; Q&A via `plan_question_streaming` |
| `aspin/plan_runner.py` | Shared synchronous execution (`execute_safe_plan`) |
| `aspin/action_queue.py` | Presentation-mode queue worker |
| `aspin/config.py` | `RuntimePolicy` — `action_fast_mode`, `qa_fast_stt`, `presentation_mode` |
| `aspin/exec_focus.py` / `exec_apps.py` | Public focus + open-app APIs (used by `loop` and `executor`) |
| `aspin/ui_events.py` + `bus.emit_ui` | Typed HUD events (`Heard`, `WillDo`, `Caption`, …) |
| `src/Aspin.Desktop/HudPresenter.cs` | Maps engine JSON events → WinForms overlay |

See `aspin/ARCHITECTURE.md` for a fuller module map.

## Open in Visual Studio 2022

1. Double-click `Aspin.sln`, or in VS: **File → Open → Project/Solution**.
2. Startup project: **Aspin** (`src/Aspin.Desktop`).
3. Press **F5**.
4. Wait until status is **LISTENING** / READY (first run downloads the Whisper model from `aspin.yaml` — currently **small**).
5. Speak **CAST** + utos in English or Tagalog (always-listen requires the wake word; follow-ups work for ~60s after a command).

Starting Aspin kills any old `Aspin.exe` so you are not talking to a stale engine. Yellow **Heard:** line + caption show what it caught; noise like “Aya aya” asks you to repeat instead of acting.

## Demo preflight (offline)

1. Run `py scripts/demo_preflight.py` — prints checklist and dry-runs core demo plans.
2. For Gemini-style natural Taglish/EN lines (session-continuous): `py scripts/gemini_rehearsal.py`.
3. Set `presentation_mode: true` in `aspin.yaml`, or say **CAST demo mode on** (HUD shows a **DEMO** pill).
4. Download 2–3 Spotify tracks (exact titles). Enable Spotify Offline / airplane mode.
5. Panic stop: **Ctrl+Shift+F9** (Esc combo may open Task Manager).
6. Wait until status is **LISTENING**.
7. Rehearse once: `CAST open Spotify, play About You` then your other demo lines.

## Video demo

After LISTENING, say:

- **“CAST demo”** / **“Aspin demo”** / **“video demo”**

Beats: yellow captions (`SA KANYA NA` … `NAG SPAWN`), Terminal `echo Hello world!`, Google `photos of dogs`, Spotify **Back in Black**, tile windows, spawn Notepad, on-screen RAM answer.

Follow-up hold is capped in presentation mode. Keep `presentation_mode: false` for daily use.

Always-listen requires the wake word **CAST** / **Aspin** before acting (except during the short follow-up window after a successful command).

Plan only:

```powershell
py -m aspin --dry-run "CAST demo"
```


## Requirements

- Windows 10/11
- Visual Studio 2022 with **.NET desktop development**
- Python 3.11+ (`py --version`)
- Optional: [Ollama](https://ollama.com) with `qwen2.5:7b` (or `llama3.1:8b` / `qwen2.5:14b` if you have RAM)
- Optional (flagship Q&A): Google AI Studio key as `GEMINI_API_KEY`

Without Ollama, Aspin still runs demo phrases through a built-in heuristic planner (airplane mode is fine for desktop commands). Knowledge answers without Gemini/Ollama fall back to a small FAQ.

## Setup

```powershell
cd C:\Users\PERSONAL\Projects\aspin
py -m pip install -r requirements.txt
```

Optional local model (planning + offline Q&A fallback):

```powershell
ollama pull qwen2.5:7b
```

Optional **Gemini Q&A** (recommended for hard / PH knowledge questions):

**Easiest:** put the key in a local `.env` file next to `aspin.yaml` (already gitignored):

1. Copy `.env.example` → `.env` (or edit the existing `.env`).
2. Paste your key from [Google AI Studio → API Keys](https://aistudio.google.com/app/apikey):
   ```
   GEMINI_API_KEY=paste-your-key-here
   ```
3. Restart CAST / Visual Studio (F5).

Or PowerShell (current session only):

```powershell
$env:GEMINI_API_KEY = "your-key-from-aistudio.google.com"
```

Never put the key in `aspin.yaml`, git, or chat.

In `aspin.yaml`:

- `qa_provider: auto` — Gemini when key is set, else Ollama
- `qa_provider: gemini` — prefer Gemini (falls back to Ollama/FAQ if key/net fails)
- `qa_provider: ollama` — local Q&A only
- `gemini_model: gemini-3.5-flash-lite` (base; `qa_quality: high` always uses `gemini-3.5-flash` for richer chat)
- `qa_quality: high` — longer, more nuanced “human chat” answers (recommended); `balanced` for mixed speed/depth; `fast` for snappy flash-lite only
- `qa_fast_stt: true` — faster follow-up STT (beam 1, tighter VAD) when `always_listen` is on
- `qa_num_predict` / `qa_timeout` — ~360–420 tokens / ~28–30s for fuller conversational answers
- Streaming: knowledge answers appear word-by-word on the gold caption overlay (`caption_delta`) before the full Ask popup — needs internet for Gemini

Desktop open/type/Spotify **never** send plans or screenshots to Gemini. Keep `allow_remote_llm: false` so Ollama stays on localhost.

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
- v0 refuses deletes, sends, purchases, system-settings changes, Alt+F4, standalone Delete key, and Win-key `PressKeys` combos
- Window snap left/right via `move_window` is allowed (internal window management); arbitrary Win-key presses from the planner are not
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
- `mic_device` — sounddevice input index (`-1` = Windows default); run `py -m aspin --list-mics` to see indices
- `quiet_mic_mode` — `true` for built-in laptop mic (no earphones): more sensitive capture + tolerant STT
- `mic_recalibrate_seconds` — how often to re-measure noise floor in quiet mode (default `12`; `0` = every capture)
- `mic_cooldown_seconds` — pause after TTS before listening again (reduces speaker bleed; default `0.35`)
- `planner_arbitration` — `auto` (skip Ollama when heuristic is clear), `always`, or `never`
- `planner_timeout_seconds` — Ollama planner timeout (default `10`)
- `qa_provider` / `qa_quality` — prefer `gemini` + `high` for longer, more human Q&A when `GEMINI_API_KEY` is set
- `presentation_mode` — `false` for daily use; `true` for demos (does **not** turn off confirm)
- `mouse_duration` / `type_interval` — human-like motion, no teleport

### Speed profile vs accuracy profile

| Knob | Speed (default yaml) | Accuracy |
|------|----------------------|----------|
| `whisper_model` | `small` (or `base` on slow CPU) | `medium` |
| `whisper_beam_size` | `2` | `3`–`4` |
| `whisper_device` | `auto` (CUDA if available) | `cpu` if GPU unstable |
| `silence_seconds` / `wake_silence_seconds` | `0.24` / `0.22` | `0.32` / `0.28` |
| `mic_recalibrate_seconds` | `12` | `0` (every capture) |
| `qa_quality` | `high` | `high` |
| `planner_arbitration` | `auto` | `always` |

Console logs show stage timings: `timing capture=…ms`, `stt=…ms`, `plan=…ms`, `qa_first_token=…ms`, `exec=…ms`. The HUD footer also shows the last stage (e.g. `PLAN 12MS`).

Follow-ups without CAST: **same lang**, **isa pa**, **hindi Chrome**, **yung una** / **yung pangalawa** after an ambiguous Spotify list.

**Boundary:** Gemini is for Q&A knowledge only. Desktop open/type/click/close/quit stays local (heuristics + optional Ollama).

Debug telemetry (off by default): set `ASPIN_DEBUG=1` to write `debug-aspin.log`. Optional `ASPIN_DEBUG_INGEST` for a local ingest URL.

## Manual acceptance checklist

After F5 / READY:

1. Status is **LISTENING** (or **DEGRADED** with a working **RETRY VOICE** path). LLM pill is **LLM OK** or **NO LLM** — both are fine; NO LLM still runs heuristics.
2. Say **“CAST open terminal”** — terminal focuses (Heard + will_do visible).
3. Within the follow-up window, say **“type hello world”** (no wake) — typed **in terminal only**, not another window.
4. **Spotify loop:** **“CAST open Spotify”** → **“play About You”** → **“close Spotify”** — window closes; HUD may hint that Spotify is still in the tray. Then **“quit Spotify”** (confirm **oo**) — tray icon gone.
5. **HUD mic picker:** click **MIC: …** footer pill — switch device without editing `aspin.yaml`.
6. **Wake vs follow-up:** when **LISTENING** and not in session, HEARD row shows **Say CAST + command**; after first command, **Follow-up OK — no CAST needed**.
7. **Open/close any installed app:** e.g. **“CAST open Notepad”** then **“close Notepad”** — same app, no wrong window closed.
8. **Q&A streaming:** ask **“ano ang RAM”** — caption streams, auto-fades when done, Ask popup shows once.
9. Say **“Aspin demo”** — captions + demo beats run (`SA KANYA NA` … `NAG SPAWN`).
10. **Demo queue:** with `presentation_mode: true`, rapid commands show **QUEUED (N)** without flicker to LISTENING between jobs.
11. Speak ambient noise during follow-up — ignored (no wrong action; may show ignored in log).
12. **Built-in mic (no earphones):** with `quiet_mic_mode: true`, say **“CAST open notepad”** three times — no repeated **“Hindi ko na-catch”**; engine log shows `Mic: Microphone Array (N)`. With no explicit `speak_replies` in yaml, TTS acks stay off to reduce speaker bleed.
13. **Clarify / follow-up:** ambiguous “buksan yung…” may ask which app; after Spotify play, **“same lang”** replays; **“hindi, Chrome”** switches app.
14. Panic **Ctrl+Shift+F9** — status **STOPPED**.

## Phone remote (LAN / offline)

Control CAST from your phone **without internet** — same Wi‑Fi only (like a local remote).

Pairing token is **persistent** across CAST restarts (stored under `logs/phone_remote_tls/`). Use **ROTATE TOKEN** on the PHONE QR dialog to force a new secret. Phone UI shows job phase / result, **Help**, and **Retry voice** when the PC is DEGRADED.

### Ready to use (browser)

1. F5 → wait for **LISTENING** → **PHONE** QR opens.
2. Phone (same Wi‑Fi): scan QR → **Advanced → Proceed** (HTTPS cert).
3. Optional: browser menu → **Add to Home Screen**.
4. Use **Hold to talk**, **Send**, presets, **Help**, or **STOP**.

### Android app (optional)

Installable **CAST Phone** WebView app (Kotlin) — Scan QR pairing, less cert friction, Volume Down = STOP:

1. Open `mobile/cast_phone` in Android Studio → Run / build APK.
2. Pair via **Scan QR** (or paste the CAST `https://192.168.x.x:8765/t/…/` URL).
3. Details: [`mobile/cast_phone/README.md`](mobile/cast_phone/README.md).

### Setup

1. In `aspin.yaml`: `phone_remote: true` and optional `phone_remote_port: 8765`. Keep `presentation_mode: false` for daily use (say **CAST demo mode on** for demos).
2. Start the HUD (F5). When ready, a **PHONE** pill appears and a QR dialog opens (shows preferred LAN IP + alternates).
3. On your phone (same Wi‑Fi), scan the QR or open the shown `https://192.168.x.x:8765/t/…/` URL.
4. First open: browser shows a self-signed cert warning — tap **Advanced → Proceed** (needed so mic works; Brave/Chrome block mic on plain `http://`).
5. Allow Windows Firewall for Python/CAST the first time (Private network).
6. **Dictate:** **hold** the yellow button, watch the level meter move, **release** to send (auto-stops at 12s). Tap Cancel to drop audio. Or type + **Send**. Use **STOP** to abort PC actions.
7. Click **PHONE** anytime to show the QR again (or **ROTATE TOKEN** to re-pair).

Manual mic check: HTTPS proceed → hold Dictate → meter moves → release → phone shows **Heard:** and PC acts.

Turn off with `phone_remote: false`. The controller page is plain HTML/CSS/JS; the PC agent stays local.

## Desktop bridge protocol

The Visual Studio HUD runs the Python engine as `py -m aspin --serve` and talks over stdin/stdout JSON lines.

Engine → HUD events:

| `type` | Meaning |
|--------|---------|
| `ready` | Voice warmup succeeded (`voice_ready: true`) |
| `not_ready` | Voice warmup failed — HUD shows **DEGRADED** |
| `status` | `WARMING` / `LISTENING` / … — optional `presentation_mode`, `queue_depth`, `hint` (wake vs follow-up) |
| `mic` | Active input device: `{index, name}` — emitted on `ready` / `rewarm` |
| `heard` / `will_do` / `error` / `caption` / `caption_delta` / `overlay` | UI updates (`error` may include `code`, `hint`; `caption_delta` may include `done`) |
| `phone_remote` | LAN phone controller ready: `{enabled, url, lan_ip, lan_ips, port}` — HUD shows QR |
| `response` | Request envelope: `{op, status, id?, error?, code?}` |
| `done` | Listen finished (`code`, optional `id`) |
| `stop_listen` | Listen cancelled (`code`, optional `id`) |
| `bye` | Shutdown complete |

**Note:** User voice plans cannot include Alt+F4 (refused by safety). Internal **close** actions may use a guarded Alt+F4 fallback after focus + WM_CLOSE when closing a named app window.

HUD → engine ops:

| `op` | Meaning |
|------|---------|
| `listen` | Start one listen cycle (`wake`, `id`) |
| `list_mics` | Returns `{devices: [{index, name}]}` in `response` |
| `set_mic` | `{mic_device: N}` — saves to config, rewarms mic, emits `mic` |
| `stop` | Cancel listen / actions |
| `command` | Run one text command (`text`, `id`) — same path as phone remote |
| `rewarm` | Retry Whisper/mic warmup after **DEGRADED** |
| `rotate_phone_token` | Issue a new phone pairing token and restart phone remote HTTPS |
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

## Troubleshooting — built-in laptop mic

If CAST understands you with earphones but not without (built-in **Microphone Array**):

1. Set `quiet_mic_mode: true` in `aspin.yaml`, restart CAST (F5) or **RETRY VOICE**.
2. List inputs: `py -m aspin --list-mics` — pin the **Microphone Array** index in `mic_device: N`.
3. On startup, check the engine log for `Mic: … (N)` and confirm it matches your intended device.
4. Windows **Settings → System → Sound → Input** — volume **80–100%**; turn off “audio enhancements” if recognition gets worse.
5. Optional: `whisper_model: medium` (more accurate, slower on CPU).
6. Debug: `save_audio_artifacts: true` — inspect `logs/audio/` to verify your voice is loud enough in the WAV.

If TTS replies seem to confuse the mic, try `speak_replies: false` or raise `mic_cooldown_seconds` slightly (e.g. `0.5`). With `quiet_mic_mode: true`, **`speak_replies` defaults to `false`** unless you set it explicitly in `aspin.yaml`.

## Development / testing

```powershell
# Python unit + daemon protocol tests
py -m unittest discover -s tests -p "test_*.py"

# C# protocol parser tests
dotnet test tests/Aspin.Desktop.Tests/Aspin.Desktop.Tests.csproj --configuration Release
```

CI runs both suites on Windows via `.github/workflows/ci.yml`.

Edit `aspin.yaml` directly for model, Whisper, mic, and other options. After changing voice settings, use **RETRY VOICE** in the HUD or restart CAST.

