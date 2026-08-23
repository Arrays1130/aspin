from __future__ import annotations

import json
import sys

_json_mode = False


def set_json_mode(enabled: bool) -> None:
    global _json_mode
    _json_mode = enabled


def emit(kind: str, **fields: object) -> None:
    payload = {"type": kind, **fields}
    if _json_mode:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        sys.stdout.flush()
        return
    if kind == "log":
        print(str(fields.get("text", "")), flush=True)
    elif kind == "status":
        print(f"[CAST] {fields.get('value')}", flush=True)
    elif kind == "heard":
        raw = fields.get("raw")
        text = fields.get("text")
        if raw and raw != text:
            print(f"[CAST] Heard: {raw} -> {text}", flush=True)
        else:
            print(f"[CAST] Narining: {text}", flush=True)
    elif kind == "error":
        print(f"[CAST] {fields.get('text')}", flush=True)
    elif kind == "will_do":
        print(f"[CAST] Will: {fields.get('text')}", flush=True)
    elif kind == "ready":
        print("[CAST] READY", flush=True)
    elif kind == "caption":
        print(f"[CAST] {fields.get('text')}", flush=True)
    elif kind == "overlay":
        title = fields.get("title") or "CAST"
        print(f"[CAST] {title}: {fields.get('message')}", flush=True)


def log(text: str) -> None:
    emit("log", text=text)
