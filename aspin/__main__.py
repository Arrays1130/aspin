from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time

from aspin.action_queue import cancel_all, enqueue_plan, is_busy
from aspin.bus import emit, log, set_json_mode
from aspin.config import load_config
from aspin.dbg import agent_log
from aspin.executor import StoppedError
from aspin.loop import run_plan
from aspin.hotkeys import is_stopped, request_stop, reset_stop, start_listener
from aspin.logger import log_event
from aspin.normalize import cleanup_transcript, has_wake_word, should_act_transcript
from aspin.confirm import (
    clear_pending,
    expire_pending_if_stale,
    get_pending,
    is_no,
    is_yes,
    needs_confirmation,
    set_pending,
)
from aspin.overlay import show_ask
from aspin.planner import plan_command, plan_preview, remember_success
from aspin.qa import extract_question, is_knowledge_question, lookup_faq
from aspin.safety import refusal_message, review_plan
from aspin.speech import speakable_ack, speakable_plan
from aspin.stt_queue import SttJob, drain as drain_stt, enqueue_utterance, set_utterance_handler
from aspin.transcript import Transcript
from aspin.protocol import respond
from aspin.session import get_session, reset_session
from aspin.status import AgentStatus, get_status, set_status
from aspin.tts import speak
from aspin.types import Plan
from aspin.voice import (
    IdleListen,
    VoiceError,
    cancel_listen,
    listen_cancelled,
    record_utterance,
    reset_listen_cancel,
    transcribe_wav,
    warmup,
    warmup_transcribe,
    cleanup_utterance_wav,
)
from aspin import __version__

_STOP_PHRASES = {
    "stop",
    "cancel",
    "quit",
    "exit",
    "tama na",
    "tumigil ka",
    "never mind",
    "huwag na",
}


def _engage() -> None:
    config = load_config()
    get_session().engage(config.session_hold_seconds)


def _disengage() -> None:
    get_session().disengage()


def _in_session() -> bool:
    return get_session().in_session()


def _banner() -> str:
    return (
        f"CAST v{__version__} — verbal desktop agent\n"
        "Talk to me. English or Tagalog, okay lang.\n"
        "Panic: Ctrl+Shift+F9  |  Failsafe: mouse sa top-left\n"
        "Say \"tama na\" or \"stop\" to quit.\n"
    )


def _execute_plan_sync(
    config,
    *,
    command: str,
    safe,
    transcript: Transcript | None,
    video_demo: bool,
) -> tuple[int, list[str], str]:
    set_status(AgentStatus.ACTING)
    try:
        results = run_plan(
            config,
            safe.actions,
            dry_run=False,
            fail_soft=True,
            quiet=video_demo,
        )
        remember_success(safe)
        return 0, results, "ok"
    except StoppedError:
        log("Stopped before finishing the plan.")
        if not config.always_listen:
            speak(config, "Tumigil ako. Stopped.")
        return 130, [], "stopped"
    except Exception as exc:  # noqa: BLE001
        log(f"Error: {exc}")
        if not config.always_listen:
            speak(config, "May problema. I didn't continue.")
        return 1, [str(exc)], "error"
    finally:
        set_status(AgentStatus.LISTENING)


def run_once(
    command: str,
    *,
    dry_run: bool = False,
    transcript: Transcript | None = None,
    plan: Plan | None = None,
    skip_confirm: bool = False,
) -> int:
    config = load_config()
    command = cleanup_transcript(command)
    set_status(AgentStatus.PLANNING)
    if is_knowledge_question(command):
        topic = extract_question(command) or command.strip()
        needs_ollama = (
            config.qa_use_ollama
            and lookup_faq(topic) is None
            and os.environ.get("ASPIN_SKIP_OLLAMA") != "1"
        )
        if needs_ollama:
            emit("will_do", text="Nag-iisip…", sticky=False)
    chosen: Plan = plan if plan is not None else plan_command(
        config,
        command,
        raw=transcript.raw if transcript else None,
    )
    safe = review_plan(command, chosen)
    if safe is None or not chosen.actions:
        message = (
            refusal_message(command, chosen)
            if safe is None
            else (chosen.reason or "Hindi ko na-catch. Ulitin mo. Try: CAST open Spotify.")
        )
        log(message)
        emit("error", text=message)
        if not dry_run and not config.always_listen:
            speak(config, message)
        log_event(
            config,
            command=command,
            actions=chosen.actions,
            result="refused" if safe is None else "empty_plan",
            planner_source=chosen.source,
            extra={"raw": transcript.raw if transcript else command},
        )
        set_status(AgentStatus.LISTENING)
        return 1 if safe is None else 0

    confirm_msg = None if skip_confirm else needs_confirmation(
        raw=transcript.raw if transcript else command,
        cleaned=command,
        plan=safe,
        avg_logprob=transcript.avg_logprob if transcript else 0.0,
        confirm_enabled=config.confirm_ambiguous,
    )
    if confirm_msg and not dry_run:
        set_pending(
            safe,
            command,
            confirm_msg,
            ttl_seconds=config.confirm_ttl_seconds,
        )
        emit("will_do", text=confirm_msg, sticky=True)
        show_ask("CAST", confirm_msg)
        if not config.always_listen:
            speak(config, confirm_msg)
        log_event(
            config,
            command=command,
            actions=safe.actions,
            result="await_confirm",
            planner_source=safe.source,
            extra={"raw": transcript.raw if transcript else command, "confirm": confirm_msg},
        )
        set_status(AgentStatus.LISTENING)
        return 0

    if safe.reason == "clarify" and config.presentation_mode:
        message = safe.actions[0].message if safe.actions else "Hindi ko na-catch. Ulitin mo."
        emit("will_do", text=message, sticky=True)
        set_status(AgentStatus.LISTENING)
        return 0

    log(plan_preview(safe))
    emit("will_do", text=speakable_plan(safe), sticky=True)
    video_demo = safe.reason == "video-demo"
    if not dry_run and not config.always_listen:
        speak(config, speakable_ack(safe))
    if dry_run:
        results = run_plan(config, safe.actions, dry_run=True)
        log_event(
            config,
            command=command,
            actions=safe.actions,
            result="dry-run",
            planner_source=safe.source,
            extra={"results": results, "raw": transcript.raw if transcript else command},
        )
        set_status(AgentStatus.LISTENING)
        return 0

    if config.presentation_mode:
        if not enqueue_plan(
            config,
            command=command,
            safe=safe,
            transcript=transcript,
            video_demo=video_demo,
        ):
            emit("error", text="Puno ang pila — hintayin munang matapos yung last commands.")
            set_status(AgentStatus.LISTENING)
            return 1
        return 0

    code, results, outcome = _execute_plan_sync(
            config,
            command=command,
            safe=safe,
            transcript=transcript,
            video_demo=video_demo,
        )
    log_event(
        config,
        command=command,
        actions=safe.actions,
        result=outcome,
        planner_source=safe.source,
        extra={"results": results, "raw": transcript.raw if transcript else command},
    )
    return code


def _engine_stop(*, speak_ack: bool = False) -> None:
    """Abort in-flight listen/STT/actions (HUD STOP or panic)."""
    reset_session()
    drain_stt()
    cancel_all()
    cancel_listen()
    request_stop()
    emit("stop_listen", code=120)
    set_status(AgentStatus.STOPPED)
    if speak_ack:
        speak(load_config(), "Sige. Titigil ako. Stopping now.")


def _handle_stop() -> int:
    _engine_stop(speak_ack=True)
    return 120


def _act_on_transcript(
    transcript: Transcript,
    *,
    dry_run: bool,
    require_wake: bool,
    follow_up: bool,
) -> int:
    heard_raw = transcript.raw
    heard = transcript.cleaned
    if not heard:
        agent_log("C", "aspin/__main__.py:listen_once", "empty after cleanup", {"raw": heard_raw})
        if require_wake:
            if has_wake_word(heard_raw):
                _engage()
            log("ignored empty transcript")
            return 0
        message = "Hindi ko na-catch. Ulitin mo."
        log(message)
        speak(load_config(), message)
        emit("error", text=message)
        return 1

    expired = expire_pending_if_stale()
    if expired:
        emit("error", text=expired)
        speak(load_config(), expired)

    pending = get_pending()
    if pending is not None:
        if is_yes(heard):
            clear_pending()
            emit("heard", text=heard, raw=heard_raw)
            return run_once(
                pending.command,
                dry_run=dry_run,
                transcript=transcript,
                plan=pending.plan,
                skip_confirm=True,
            )
        if is_no(heard):
            clear_pending()
            emit("heard", text=heard, raw=heard_raw)
            msg = "Sige, cancel."
            log(msg)
            speak(load_config(), msg)
            return 0

    if require_wake and not should_act_transcript(heard_raw, require_wake=not follow_up):
        agent_log("C", "aspin/__main__.py:listen_once", "ignored no command", {"raw": heard_raw, "heard": heard})
        if has_wake_word(heard_raw):
            _engage()
        log(f"ignored (no command): {heard_raw}")
        return 0

    agent_log("C", "aspin/__main__.py:listen_once", "will act", {"raw": heard_raw, "heard": heard, "follow_up": follow_up})

    emit("heard", text=heard, raw=heard_raw)
    lowered = heard.lower().strip()
    if lowered in _STOP_PHRASES:
        return _handle_stop()
    code = run_once(heard, dry_run=dry_run, transcript=transcript)
    if code != 120:
        _engage()
    return code


def _process_stt_job(job: SttJob) -> None:
    if listen_cancelled() or is_stopped():
        set_status(AgentStatus.STOPPED if listen_cancelled() else AgentStatus.LISTENING)
        return
    if is_busy():
        log("ignored utterance — action queue busy")
        emit("will_do", text="Busy pa — tapusin muna yung last command.", sticky=True)
        set_status(AgentStatus.LISTENING)
        return
    try:
        set_status(AgentStatus.PLANNING)
        transcript = transcribe_wav(job.config, job.wav_path)
    except VoiceError as exc:
        agent_log("D", "aspin/__main__.py:_process_stt_job", "voice error", {"error": str(exc)})
        if not job.require_wake:
            speak(job.config, str(exc))
            emit("error", text=str(exc))
        else:
            log(str(exc))
        set_status(AgentStatus.LISTENING)
        cleanup_utterance_wav(job.config, job.wav_path)
        return
    if listen_cancelled() or is_stopped():
        set_status(AgentStatus.STOPPED)
        cleanup_utterance_wav(job.config, job.wav_path)
        return
    try:
        code = _act_on_transcript(
            transcript,
            dry_run=job.dry_run,
            require_wake=job.require_wake,
            follow_up=job.follow_up,
        )
        if code == 120:
            emit("stop_listen", code=120)
    finally:
        cleanup_utterance_wav(job.config, job.wav_path)
        if not listen_cancelled():
            set_status(AgentStatus.LISTENING)


def listen_once(*, dry_run: bool = False, require_wake: bool = False) -> int:
    if listen_cancelled():
        reset_listen_cancel()
        return 120
    config = load_config()
    set_status(AgentStatus.LISTENING)
    follow_up = bool(require_wake and _in_session())
    try:
        wav_path = record_utterance(config, wake=require_wake, follow_up=follow_up)
    except IdleListen:
        agent_log(
            "D",
            "aspin/__main__.py:listen_once",
            "ignored idle",
            {"require_wake": require_wake, "follow_up": follow_up},
        )
        if listen_cancelled():
            reset_listen_cancel()
            return 120
        log("ignored (idle)")
        return 0
    except VoiceError as exc:
        agent_log("D", "aspin/__main__.py:listen_once", "voice error", {"error": str(exc), "require_wake": require_wake})
        if require_wake:
            log(str(exc))
            return 0
        log(str(exc))
        speak(config, str(exc))
        emit("error", text=str(exc))
        return 1

    if config.presentation_mode and not dry_run:
        set_utterance_handler(_process_stt_job)
        if not enqueue_utterance(
            config,
            wav_path,
            require_wake=require_wake,
            follow_up=follow_up,
            dry_run=dry_run,
        ):
            emit("error", text="Hinuhusgahan pa yung last command — sandali.")
            return 1
        return 0

    set_status(AgentStatus.PLANNING)
    emit("will_do", text="Pinapakinggan…", sticky=False)
    try:
        transcript = transcribe_wav(config, wav_path)
    except VoiceError as exc:
        agent_log("D", "aspin/__main__.py:listen_once", "voice error", {"error": str(exc), "require_wake": require_wake})
        cleanup_utterance_wav(config, wav_path)
        if require_wake:
            log(str(exc))
            return 0
        log(str(exc))
        speak(config, str(exc))
        emit("error", text=str(exc))
        return 1
    try:
        return _act_on_transcript(
            transcript,
            dry_run=dry_run,
            require_wake=require_wake,
            follow_up=follow_up,
        )
    finally:
        cleanup_utterance_wav(config, wav_path)


def voice_loop() -> int:
    start_listener()
    config = load_config()
    log(_banner())
    set_status(AgentStatus.WARMING)
    voice_ready = True
    try:
        warmup(config)
    except Exception as exc:  # noqa: BLE001
        voice_ready = False
        log(f"Voice warmup failed: {exc}")
    if voice_ready:
        set_status(AgentStatus.LISTENING)
        speak(config, "CAST here. Talk to me — English or Tagalog, okay lang.")
    else:
        set_status(AgentStatus.DEGRADED)
        speak(config, "Voice engine may problema. Check mic at Whisper model.")
    time.sleep(0.8)
    require_wake = bool(config.always_listen)
    while True:
        if not voice_ready:
            time.sleep(1.0)
            continue
        code = listen_once(dry_run=False, require_wake=require_wake)
        if code == 120:
            return 0


def serve() -> int:
    set_json_mode(True)
    start_listener()
    config = load_config()
    set_status(AgentStatus.WARMING)
    voice_ready = True
    warmup_error = ""
    skip_voice_warmup = os.environ.get("ASPIN_SKIP_VOICE_WARMUP") == "1"
    if skip_voice_warmup:
        log("Voice warmup skipped (ASPIN_SKIP_VOICE_WARMUP=1)")
    else:
        try:
            warmup(config)
            warmup_transcribe(config)
            if config.key_sounds:
                from aspin.keysound import warmup as warmup_keys

                warmup_keys()
        except Exception as exc:  # noqa: BLE001
            voice_ready = False
            warmup_error = str(exc)
            emit("error", text=f"Voice warmup failed: {exc}")
    try:
        if os.environ.get("ASPIN_SKIP_OLLAMA") != "1":
            from aspin.llm import warmup_ollama

            if warmup_ollama(config):
                log(f"Ollama ready: {config.model}")
            else:
                log(f"Ollama warmup skipped — is {config.model} running?")
    except Exception as exc:  # noqa: BLE001
        log(f"Ollama warmup failed: {exc}")
    if voice_ready:
        emit("ready", voice_ready=True)
        set_utterance_handler(_process_stt_job)
        reset_stop()
        reset_listen_cancel()
        agent_log("D", "aspin/__main__.py:serve", "engine started", {"pid": os.getpid()})
        set_status(AgentStatus.LISTENING)
    else:
        emit(
            "not_ready",
            text=warmup_error or "Voice warmup failed.",
            voice_ready=False,
        )
        set_status(AgentStatus.DEGRADED)

    listen_lock = threading.Lock()
    listen_busy = False
    shutdown = threading.Event()

    def _mark_voice_ready() -> None:
        nonlocal voice_ready
        voice_ready = True
        set_utterance_handler(_process_stt_job)
        reset_stop()
        reset_listen_cancel()
        emit("ready", voice_ready=True)
        set_status(AgentStatus.LISTENING)

    def _try_rewarm(request_id: str | None) -> None:
        nonlocal voice_ready, warmup_error, config
        set_status(AgentStatus.WARMING)
        config = load_config()
        try:
            warmup(config)
            warmup_transcribe(config)
            if config.key_sounds:
                from aspin.keysound import warmup as warmup_keys

                warmup_keys()
        except Exception as exc:  # noqa: BLE001
            voice_ready = False
            warmup_error = str(exc)
            emit("error", text=f"Voice warmup failed: {exc}")
            emit("not_ready", text=warmup_error, voice_ready=False)
            set_status(AgentStatus.DEGRADED)
            respond("rewarm", request_id=request_id, status="error", error="warmup_failed", code=1)
            return
        _mark_voice_ready()
        respond("rewarm", request_id=request_id, status="ok", code=0)

    def _listen_job(require_wake: bool, request_id: str | None) -> None:
        nonlocal listen_busy
        code = 1
        try:
            if not voice_ready:
                emit("error", text="Voice engine not ready — check mic / Whisper model.")
                code = 1
                return
            reset_listen_cancel()
            reset_stop()
            code = listen_once(dry_run=False, require_wake=require_wake)
        except Exception as exc:  # noqa: BLE001
            emit("error", text=str(exc))
            code = 1
        finally:
            status = "ok" if code in {0, 120} else "error"
            respond("listen", request_id=request_id, status=status, code=code)
            emit("done", code=code, id=request_id)
            with listen_lock:
                listen_busy = False
            if code == 120:
                shutdown.set()

    for raw in sys.stdin:
        if shutdown.is_set():
            break
        line = raw.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            emit("error", text="Invalid command")
            respond("invalid", status="error", error="invalid_json")
            continue
        if not isinstance(message, dict):
            emit("error", text="Expected JSON object")
            respond("invalid", status="error", error="expected_object")
            continue
        op = str(message.get("op") or "")
        request_id = message.get("id")
        req_id = str(request_id) if request_id is not None else None
        if op == "listen":
            if not voice_ready:
                emit("error", text="Voice engine not ready — check mic / Whisper model.")
                respond("listen", request_id=req_id, status="error", error="not_ready", code=1)
                emit("done", code=1, id=req_id)
                continue
            if is_busy():
                emit("will_do", text="Busy pa — tapusin muna yung last command.", sticky=True)
                # Non-zero so HUD does not treat a rejected listen as success.
                respond("listen", request_id=req_id, status="rejected", error="busy", code=1)
                emit("done", code=1, id=req_id)
                continue
            require_wake = bool(message.get("wake")) or bool(config.always_listen)
            with listen_lock:
                if listen_busy:
                    emit("error", text="Listen already in progress.")
                    respond("listen", request_id=req_id, status="rejected", error="listen_busy", code=1)
                    emit("done", code=1, id=req_id)
                    continue
                listen_busy = True
            threading.Thread(
                target=_listen_job,
                args=(require_wake, req_id),
                daemon=True,
                name="cast-listen",
            ).start()
        elif op == "rewarm":
            _try_rewarm(req_id)
        elif op == "stop":
            _engine_stop(speak_ack=False)
            respond("stop", request_id=req_id, status="ok")
        elif op in {"shutdown", "quit"}:
            _engine_stop(speak_ack=False)
            respond("shutdown", request_id=req_id, status="ok")
            emit("bye")
            return 0
        else:
            emit("error", text=f"Unknown op {op}")
            respond(op or "unknown", request_id=req_id, status="error", error=f"unknown_op:{op}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aspin", description="CAST verbal desktop agent")
    parser.add_argument("--serve", action="store_true", help="JSON daemon for the Visual Studio HUD")
    parser.add_argument("--text", action="store_true", help="Type commands instead of speaking")
    parser.add_argument("--listen-once", action="store_true", help="Record one utterance, then act")
    parser.add_argument("-c", "--command", help="Run one text command and exit (debug)")
    parser.add_argument(
        "--dry-run",
        nargs="?",
        const="",
        metavar="COMMAND",
        help="Plan a command without moving the mouse or keyboard",
    )
    args = parser.parse_args(argv)

    if args.serve:
        return serve()

    if args.dry_run is not None:
        command = args.dry_run or args.command
        if not command:
            log("Pass a command: py -m aspin --dry-run \"open terminal and type Hello world!\"")
            return 2
        return run_once(command, dry_run=True)

    if args.command:
        start_listener()
        return run_once(args.command, dry_run=False)

    if args.listen_once:
        start_listener()
        return listen_once(dry_run=False)

    if args.text:
        return _text_repl()

    return voice_loop()


def _text_repl() -> int:
    start_listener()
    log(_banner())
    log("Text mode (debug). Default is voice.")
    set_status(AgentStatus.LISTENING)
    while True:
        try:
            raw = input("CAST> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not raw:
            continue
        lowered = raw.lower()
        if lowered in {"quit", "exit", "q", "tama na"}:
            return 0
        if lowered == "status":
            log(get_status().value)
            continue
        run_once(raw, dry_run=False)


if __name__ == "__main__":
    sys.exit(main())
