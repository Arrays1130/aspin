# CAST Phone (Android)

Kotlin **WebView** wrapper for the CAST LAN remote. Reuses the PC-served HTML UI (`aspin/static/phone_remote/`) and trusts CAST’s self-signed HTTPS cert **only on private LAN IPs**.

## Why this app

- Installable icon (no Play Store needed — sideload APK)
- **Scan QR** to pair (no browser “Advanced → Proceed”)
- Mic permission handled in-app for **Hold to talk**
- Still **same Wi‑Fi only** — not internet remote control
- Volume **Down** = STOP (same as on-screen STOP)
- Recent command chips (shared web UI)
- **Persistent pairing** — token survives CAST restart (re-scan only after **Rotate token** or expired token)
- **Retry voice** when PC voice is DEGRADED; **Help** for example phrases

## Requirements

- Android Studio (Ladybug / 2024.2+ recommended)
- **Physical phone** recommended (same Wi‑Fi as PC) — emulator often cannot reach LAN CAST or use QR camera well
- CAST with `phone_remote: true` (default in `aspin.yaml`)

## Build & install

1. Open folder `mobile/cast_phone` in **Android Studio**
2. Let Gradle sync (first sync downloads CameraX / ML Kit deps)
3. Plug phone (USB debugging) or start an emulator
4. Run **app** (green play) — or **Build → Build Bundle(s) / APK(s) → Build APK(s)**
5. APK path (debug): `app/build/outputs/apk/debug/app-debug.apk`

```text
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

## Pair

1. On PC: F5 CAST → wait for **LISTENING** → **PHONE** QR dialog
2. On phone: open **CAST Phone** → allow **Camera** when scanning
3. Tap **Scan QR** → point at the CAST PHONE QR → auto-connect
4. Or **Paste** the `https://192.168.x.x:8765/t/…/` URL → **Connect**
5. Allow **Microphone** for Dictate (denied permanently → app opens Settings)

If clipboard already has a valid CAST URL, the pair screen auto-fills it.

Re-pair when needed: floating re-pair button, overlay **Re-pair**, or when the app detects **401 invalid_token**. On the PC HUD QR dialog use **ROTATE TOKEN** to force a new pairing secret.

Optional deep link:

```text
castphone://pair?url=https://192.168.1.10:8765/t/TOKEN/
```

## Daily controls

| Action | How |
|--------|-----|
| Dictate | Hold to talk on the remote UI |
| STOP | On-screen STOP **or** phone **Volume Down** |
| Recent | Tappable chips above presets (last 6 successful commands) |
| Help | Example phrases from the PC (`/api/help`) |
| Retry voice | Shown when PC status is DEGRADED |
| Keep awake | Screen stays on while the remote WebView is open |
| Retry | If CAST is down, overlay → **Retry** or **Re-pair** |

## Security notes

- SSL bypass is **LAN-only** (RFC1918 / localhost). Public hosts are never auto-trusted.
- URL must include `/t/<token>/` from CAST (persisted under PC `logs/phone_remote_tls/token.txt`).
- Desktop actions still run **only on the PC** — this app is a remote, not a cloud agent.

## Stack

| Piece | Tech |
|-------|------|
| App shell | Kotlin, Android WebView, CameraX + ML Kit QR |
| UI | CAST phone HTML/CSS/JS from PC (SSE status + poll fallback) |
| PC agent | Python phone remote + C# HUD |
