from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time

from aspin.action_queue import cancel_all, is_busy
from aspin.bus import emit, emit_error, log, set_json_mode
from aspin.messages import busy, confirm_expired, stt_fail
from aspin.config import async_pipeline, load_config, mic_policy
from aspin.dbg import agent_log
from aspin.hotkeys import is_stopped, request_stop, reset_stop, start_listener
from aspin.loop import set_reply_lang
from aspin.decision import Decision, Effect, deny_heard, publish, wait_cast
from aspin.normalize import has_wake_word, is_stop_phrase, should_act_transcript, should_follow_up_act
from aspin.confirm import (
    clear_pending,
    expire_pending_if_stale,
    get_pending,
    is_no,
    is_replacement_command,
    is_yes,
)
from aspin.protocol import respond
from aspin.config_io import apply_config_updates
from aspin.session import get_session, reset_session
from aspin.status import AgentStatus, get_status, refresh_listening_hint, set_status
from aspin.stt_queue import SttJob, drain as drain_stt, enqueue_utterance, set_utterance_handler
from aspin.transcript import Transcript
from aspin.tts import speak, stop_speech
from aspin.turn import handle_turn, run_once
from aspin.voice import (
    IdleListen,
    VoiceError,
    cancel_listen,
    cleanup_utterance_wav,
    listen_cancelled,
    record_utterance,
    reset_listen_cancel,
    transcribe_wav,
    warmup,
    warmup_transcribe,
    active_mic_label,
    emit_mic,
    list_input_devices,
    list_picker_devices,
)
from aspin import __version__


def _engage() -> None:
    config = load_config()
    get_session().engage(config.session_hold_seconds)
    refresh_listening_hint()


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


def _engine_stop(*, speak_ack: bool = False) -> None:
    """Abort in-flight listen/STT/actions (HUD STOP or panic)."""
    reset_session()
    drain_stt()
    cancel_all()
    cancel_listen()
    stop_speech()
    request_stop()
    emit("stop_listen", code=120)
    set_status(AgentStatus.STOPPED)
    if speak_ack:
        speak(load_config(), "Sige. Titigil ako. Stopping now.")


def _handle_stop() -> int:
    _engine_stop(speak_ack=True)
    return 120


def _is_wake_only(transcript: Transcript) -> bool:
    return bool(not (transcript.cleaned or "").strip() and has_wake_word(transcript.raw))


def _chain_follow_up_listen(
    config,
    *,
    dry_run: bool,
    require_wake: bool,
) -> int:
    """Capture a command right after wake-only — user need not repeat CAST."""
    publish(wait_cast("CAST"), raw="CAST", sticky=False, emitter=emit)
    time.sleep(0.22)
    try:
        follow_wav = record_utterance(config, wake=require_wake, follow_up=True)
    except IdleListen:
        log("follow-up idle after wake-only")
        publish(
            Decision(
                Effect.WAIT,
                "Walang narinig pagkatapos ng CAST — subukan: CAST open Notepad (isang hininga).",
                heard="CAST",
            ),
            raw="CAST",
            sticky=False,
            emitter=emit,
        )
        return 0
    except VoiceError as exc:
        log(str(exc))
        return 0
    set_status(AgentStatus.PLANNING)
    try:
        follow_tx = transcribe_wav(config, follow_wav, follow_up=True)
    except VoiceError as exc:
        partial = getattr(exc, "partial", "") or ""
        if partial.strip():
            publish(
                deny_heard(partial.strip(), hint="CAST open notepad"),
                raw=partial.strip(),
                sticky=False,
                emitter=emit,
            )
        else:
            publish(wait_cast("CAST"), raw="CAST", sticky=False, emitter=emit)
        stt_fail(partial=partial, pin_error=False)
        return 0
    finally:
        cleanup_utterance_wav(config, follow_wav)
    return _act_on_transcript(
        follow_tx,
        dry_run=dry_run,
        require_wake=require_wake,
        follow_up=True,
    )


def _act_on_transcript(
    transcript: Transcript,
    *,
    dry_run: bool,
    require_wake: bool,
    follow_up: bool,
) -> int:
    heard_raw = transcript.raw
    heard = transcript.cleaned
    # Listen jobs may start before the previous open finishes engaging the session.
    # Re-check at act-time so follow-ups after CAST open are not ignored.
    if require_wake and not follow_up and get_session().in_session():
        follow_up = True
    agent_log(
        "A",
        "aspin/__main__.py:_act_on_transcript",
        "heard utterance",
        {
            "raw": heard_raw,
            "cleaned": heard,
            "avg_logprob": transcript.avg_logprob,
            "require_wake": require_wake,
            "follow_up": follow_up,
            "in_session": get_session().in_session(),
        },
    )
    if is_stop_phrase(heard_raw) or is_stop_phrase(heard):
        emit("heard", text=heard or heard_raw.strip(), raw=heard_raw)
        return _handle_stop()

    if not heard:
        agent_log("C", "aspin/__main__.py:listen_once", "empty after cleanup", {"raw": heard_raw})
        if require_wake:
            if has_wake_word(heard_raw):
                _engage()
                publish(wait_cast(heard_raw), raw=heard_raw, sticky=False, emitter=emit)
            else:
                publish(
                    deny_heard(heard_raw or "(empty)"),
                    raw=heard_raw,
                    emitter=emit,
                )
            return 0
        message = "Hindi ko na-catch. Ulitin mo."
        log(message)
        speak(load_config(), message)
        stt_fail(heard_raw)
        return 1

    expired = expire_pending_if_stale()
    if expired:
        confirm_expired(heard)
        speak(load_config(), expired)

    pending = get_pending()
    if pending is not None:
        # Check no/stop before yes so "tama na" cancels instead of confirming.
        if is_no(heard_raw) or is_no(heard) or is_stop_phrase(heard_raw) or is_stop_phrase(heard):
            clear_pending()
            emit("heard", text=heard, raw=heard_raw)
            if is_stop_phrase(heard_raw) or is_stop_phrase(heard):
                return _handle_stop()
            msg = "Sige, cancel."
            log(msg)
            speak(load_config(), msg)
            try:
                from aspin.phone_remote import remote_state

                remote_state().finish_job("Sige, cancel.")
                remote_state().clear_answer()
            except Exception:  # noqa: BLE001
                pass
            _engage()
            return 0
        if is_yes(heard_raw) or is_yes(heard):
            clear_pending()
            emit("heard", text=heard, raw=heard_raw)
            code = run_once(
                pending.command,
                dry_run=dry_run,
                transcript=transcript,
                plan=pending.plan,
                skip_confirm=True,
            )
            if code != 120:
                _engage()
            return code
        if is_replacement_command(heard_raw, pending.command) or is_replacement_command(
            heard, pending.command
        ):
            clear_pending()
            agent_log(
                "C",
                "aspin/__main__.py:_act_on_transcript",
                "replaced pending confirm",
                {"raw": heard_raw, "heard": heard, "pending": pending.command},
            )
            # Fall through and act on the new utterance.
        else:
            # Confirm isolation: only oo/hindi while a confirm is pending.
            agent_log(
                "C",
                "aspin/__main__.py:_act_on_transcript",
                "ignored during confirm",
                {"raw": heard_raw, "heard": heard, "pending": pending.command},
            )
            msg = f"Narinig: '{heard}' — oo o hindi muna. {pending.message}"
            publish(
                Decision(
                    Effect.NEED_OO,
                    msg,
                    heard=heard,
                ),
                raw=heard_raw,
                sticky=True,
                emitter=emit,
            )
            try:
                from aspin.phone_remote import remote_state

                remote_state().set_will(msg)
                remote_state().set_answer(pending.message)
            except Exception:  # noqa: BLE001
                pass
            return 0

    if require_wake and not should_act_transcript(heard_raw, require_wake=not follow_up):
        agent_log("C", "aspin/__main__.py:listen_once", "ignored no command", {"raw": heard_raw, "heard": heard})
        if has_wake_word(heard_raw):
            _engage()
            publish(wait_cast(heard or heard_raw), raw=heard_raw, sticky=False, emitter=emit)
        else:
            publish(deny_heard(heard or heard_raw), raw=heard_raw, emitter=emit)
        return 0

    if follow_up and not should_follow_up_act(
        heard_raw,
        avg_logprob=transcript.avg_logprob,
        min_logprob=mic_policy(load_config()).follow_up_min_logprob,
    ):
        agent_log(
            "C",
            "aspin/__main__.py:listen_once",
            "ignored follow-up noise",
            {"raw": heard_raw, "heard": heard, "avg_logprob": transcript.avg_logprob},
        )
        publish(
            deny_heard(
                heard or heard_raw,
                hint="CAST open notepad o CAST ano ang RAM",
            ),
            raw=heard_raw,
            emitter=emit,
        )
        return 0

    agent_log("C", "aspin/__main__.py:listen_once", "will act", {"raw": heard_raw, "heard": heard, "follow_up": follow_up})

    emit("heard", text=heard, raw=heard_raw)
    # Keep the continuous-listen window open before execute (may take seconds).
    _engage()
    if is_stop_phrase(heard_raw) or is_stop_phrase(heard):
        return _handle_stop()
    code = run_once(heard, dry_run=dry_run, transcript=transcript)
    if code != 120:
        _engage()
    return code


def _act_on_text_command(text: str, *, dry_run: bool = False) -> int:
    """Shared path for phone remote + HUD text commands (includes confirm oo/hindi)."""
    from aspin.normalize import cleanup_transcript

    raw = (text or "").strip()
    cleaned = cleanup_transcript(raw) or raw
    transcript = Transcript(raw=raw, cleaned=cleaned, avg_logprob=0.0, no_speech=0.0)
    # Phone/HUD typed commands never require the wake word; treat as in-session follow-up.
    return _act_on_transcript(
        transcript,
        dry_run=dry_run,
        require_wake=False,
        follow_up=True,
    )


def _process_stt_job(job: SttJob) -> None:
    if listen_cancelled() or is_stopped():
        set_status(AgentStatus.STOPPED if listen_cancelled() else AgentStatus.LISTENING)
        cleanup_utterance_wav(job.config, job.wav_path)
        return
    try:
        set_status(AgentStatus.PLANNING)
        transcript = transcribe_wav(job.config, job.wav_path, follow_up=job.follow_up)
    except VoiceError as exc:
        agent_log("D", "aspin/__main__.py:_process_stt_job", "voice error", {"error": str(exc)})
        if not job.require_wake:
            speak(job.config, str(exc))
            stt_fail(str(exc))
        else:
            log(str(exc))
        set_status(AgentStatus.LISTENING, presentation_mode=job.config.presentation_mode)
        cleanup_utterance_wav(job.config, job.wav_path)
        return
    if listen_cancelled() or is_stopped():
        set_status(AgentStatus.STOPPED)
        cleanup_utterance_wav(job.config, job.wav_path)
        return
    # Priority path: spoken stop preempts a busy action queue.
    # Otherwise keep planning — always-listen queues the next command instead of dropping it.
    if is_busy() and (is_stop_phrase(transcript.raw) or is_stop_phrase(transcript.cleaned)):
        cleanup_utterance_wav(job.config, job.wav_path)
        emit("heard", text=transcript.cleaned, raw=transcript.raw)
        _engine_stop(speak_ack=True)
        emit("stop_listen", code=120)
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
    except Exception as exc:  # noqa: BLE001
        stt_fail(str(exc))
        agent_log("E", "aspin/__main__.py:_process_stt_job", "handler failed", {"error": str(exc)})
    finally:
        cleanup_utterance_wav(job.config, job.wav_path)
        if not listen_cancelled():
            set_status(AgentStatus.LISTENING, presentation_mode=job.config.presentation_mode)


def listen_once(*, dry_run: bool = False, require_wake: bool = False) -> int:
    if listen_cancelled():
        reset_listen_cancel()
        return 0
    config = load_config()
    set_status(AgentStatus.LISTENING)
    follow_up = bool(require_wake and _in_session())
    try:
        wav_path = record_utterance(config, wake=require_wake, follow_up=follow_up)
    except IdleListen as exc:
        agent_log(
            "D",
            "aspin/__main__.py:listen_once",
            "ignored idle",
            {"require_wake": require_wake, "follow_up": follow_up},
        )
        # #region agent log
        from aspin.dbg import session_debug

        session_debug(
            "H4",
            "aspin/__main__.py:listen_once",
            "IdleListen caught",
            {"reason": str(exc), "require_wake": require_wake, "follow_up": follow_up},
        )
        # #endregion
        if listen_cancelled():
            reset_listen_cancel()
            return 0
        rms = float(getattr(exc, "max_rms", 0.0) or 0.0)
        if rms < 0.0001:
            reason = "Walang audio mula sa mic. Restart CAST — pipili ito ng live Microphone Array."
        else:
            reason = "Narinig ko lang ingay — sabihin: CAST open Spotify"
        emit("heard", text=reason, raw="")
        emit("will_do", text=reason, sticky=True)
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

    # Instant HUD feedback — Whisper is the slow part; don't look frozen after silence.
    set_status(AgentStatus.TRANSCRIBING)
    emit("will_do", text="…", sticky=False)

    if async_pipeline(config) and not dry_run:
        set_utterance_handler(_process_stt_job)
        if not enqueue_utterance(
            config,
            wav_path,
            require_wake=require_wake,
            follow_up=follow_up,
            dry_run=dry_run,
        ):
            emit("error", text="Hinuhusgahan pa yung last command — sandali.")
            cleanup_utterance_wav(config, wav_path)
            return 1
        return 0

    set_status(AgentStatus.PLANNING)
    try:
        try:
            transcript = transcribe_wav(config, wav_path, follow_up=follow_up)
        except VoiceError as exc:
            agent_log("D", "aspin/__main__.py:listen_once", "voice error", {"error": str(exc), "require_wake": require_wake})
            partial = getattr(exc, "partial", "") or ""
            if require_wake:
                log(str(exc))
                if partial.strip():
                    emit("heard", text=partial.strip(), raw=partial.strip())
                    emit(
                        "will_do",
                        text=f"Narinig: '{partial.strip()[:50]}' — subukan: CAST open Spotify",
                        sticky=False,
                    )
                else:
                    emit(
                        "will_do",
                        text="Narinig ko lang ingay — sabihin: CAST open Spotify",
                        sticky=True,
                    )
                stt_fail(partial=partial, pin_error=False)
                return 0
            log(str(exc))
            speak(config, str(exc))
            emit("error", text=str(exc))
            return 1
        except Exception as exc:  # noqa: BLE001
            agent_log("E", "aspin/__main__.py:listen_once", "transcribe failed", {"error": str(exc)})
            log(f"STT error: {exc}")
            emit("error", text=f"STT error: {exc}")
            return 1
        if listen_cancelled() or is_stopped():
            return 120 if is_stopped() else 0
        code = _act_on_transcript(
            transcript,
            dry_run=dry_run,
            require_wake=require_wake,
            follow_up=follow_up,
        )
        if code == 0 and require_wake and not follow_up and _is_wake_only(transcript):
            return _chain_follow_up_listen(
                config,
                dry_run=dry_run,
                require_wake=require_wake,
            )
        return code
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
        try:
            from aspin.voice import precalibrate_mic

            precalibrate_mic(config)
        except Exception as exc:  # noqa: BLE001
            log(f"Mic precalibrate skipped: {exc}")
    try:
        from aspin.apps import warm_app_catalog

        warm_app_catalog()
    except Exception:
        pass
    if voice_ready:
        set_status(AgentStatus.LISTENING)
        log(f"Mic: {active_mic_label(config)}")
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


def _start_phone_remote_if_enabled(config, *, rotate_token: bool = False) -> None:
    if not getattr(config, "phone_remote", False):
        return
    try:
        from pathlib import Path

        from aspin.phone_remote import start_phone_remote
        from aspin.voice import cleanup_utterance_wav, prepare_phone_wav, transcribe_wav

        def _command(text: str) -> int:
            return int(_act_on_text_command(text, dry_run=False) or 0)

        def _dictate(wav_path: Path) -> tuple[int, str, str]:
            cfg = load_config()
            prepared = prepare_phone_wav(wav_path)
            try:
                # Fast path first; accurate retry if empty / weak logprob.
                transcript = transcribe_wav(
                    cfg, prepared, follow_up=False, accurate=False
                )
                heard = (transcript.cleaned or transcript.raw or "").strip()
                weak = float(getattr(transcript, "avg_logprob", 0.0) or 0.0) < -0.85
                if not heard or weak:
                    retry = transcribe_wav(
                        cfg, prepared, follow_up=False, accurate=True
                    )
                    retry_heard = (retry.cleaned or retry.raw or "").strip()
                    if retry_heard and (
                        not heard
                        or float(getattr(retry, "avg_logprob", 0.0) or 0.0)
                        > float(getattr(transcript, "avg_logprob", 0.0) or 0.0)
                    ):
                        transcript = retry
                        heard = retry_heard
            except Exception:
                if prepared != wav_path:
                    cleanup_utterance_wav(cfg, prepared)
                raise
            heard = (transcript.cleaned or transcript.raw or "").strip()
            raw = (transcript.raw or heard).strip()
            if prepared != wav_path:
                cleanup_utterance_wav(cfg, prepared)
            cleanup_utterance_wav(cfg, wav_path)
            return 0, heard, raw

        def _rewarm() -> tuple[bool, str]:
            cfg = load_config()
            try:
                warmup(cfg)
                warmup_transcribe(cfg)
                if cfg.key_sounds:
                    from aspin.keysound import warmup as warmup_keys

                    warmup_keys()
            except Exception as exc:  # noqa: BLE001
                set_status(AgentStatus.DEGRADED)
                return False, str(exc)
            set_utterance_handler(_process_stt_job)
            reset_stop()
            reset_listen_cancel()
            emit("ready", voice_ready=True)
            emit_mic(cfg)
            set_status(AgentStatus.LISTENING)
            refresh_listening_hint()
            return True, "Voice ready"

        start_phone_remote(
            port=int(config.phone_remote_port),
            log_dir=Path(config.log_dir),
            command_handler=_command,
            dictate_handler=_dictate,
            busy_checker=is_busy,
            stop_handler=lambda: _engine_stop(speak_ack=False),
            rewarm_handler=_rewarm,
            rotate_token=rotate_token,
        )
    except OSError as exc:
        emit("error", text=f"Phone remote bind failed: {exc}")
        log(f"Phone remote bind failed: {exc}")
    except Exception as exc:  # noqa: BLE001
        emit("error", text=f"Phone remote failed: {exc}")
        log(f"Phone remote failed: {exc}")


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
    try:
        from aspin.gemini_qa import warmup_gemini

        if warmup_gemini(config):
            log("Gemini Q&A ready")
        else:
            log("Gemini warmup skipped — set GEMINI_API_KEY for cloud Q&A")
    except Exception as exc:  # noqa: BLE001
        log(f"Gemini warmup failed: {exc}")
    try:
        from aspin.apps import warm_app_catalog

        count = warm_app_catalog()
        log(f"App catalog ready ({count} installed apps)")
    except Exception as exc:  # noqa: BLE001
        log(f"App catalog warmup skipped: {exc}")
    if voice_ready:
        log(f"Mic: {active_mic_label(config)}")
        emit_mic(config)
        emit("ready", voice_ready=True)
        set_utterance_handler(_process_stt_job)
        reset_stop()
        reset_listen_cancel()
        agent_log("D", "aspin/__main__.py:serve", "engine started", {"pid": os.getpid()})
        set_status(AgentStatus.LISTENING)
        refresh_listening_hint()
        log(
            "Daily test: CAST open Spotify → play About You → close Chrome → CAST ano ang RAM"
        )
    else:
        emit(
            "not_ready",
            text=warmup_error or "Voice warmup failed.",
            voice_ready=False,
        )
        set_status(AgentStatus.DEGRADED)

    _start_phone_remote_if_enabled(config)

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
        emit_mic(config)
        set_status(AgentStatus.LISTENING)
        refresh_listening_hint()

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
        log(f"Mic: {active_mic_label(config)}")
        emit_mic(config)
        respond("rewarm", request_id=request_id, status="ok", code=0)

    def _listen_job(require_wake: bool, request_id: str | None) -> None:
        nonlocal listen_busy
        code = 1
        try:
            if not voice_ready:
                emit("error", text="Voice engine not ready — check mic / Whisper model.")
                code = 1
                return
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
            # Always-listen: keep capturing while the action queue runs — queue the next
            # command instead of rejecting the whole listen as "busy".
            if is_busy() and not async_pipeline(config):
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
        elif op == "list_mics":
            devices = list_picker_devices()
            respond("list_mics", request_id=req_id, status="ok", devices=devices)
        elif op == "set_mic":
            mic_device = message.get("mic_device")
            if mic_device is None:
                respond("set_mic", request_id=req_id, status="error", error="missing_mic_device")
                continue
            try:
                mic_index = int(mic_device)
            except (TypeError, ValueError):
                respond("set_mic", request_id=req_id, status="error", error="invalid_mic_device")
                continue
            apply_config_updates({"mic_device": mic_index})
            from aspin.voice import reset_mic_session

            reset_mic_session()
            config = load_config()
            _try_rewarm(req_id)
        elif op == "stop":
            _engine_stop(speak_ack=False)
            respond("stop", request_id=req_id, status="ok")
        elif op == "command":
            text = str(message.get("text") or "").strip()
            if not text:
                respond("command", request_id=req_id, status="error", error="empty_text", code=1)
                continue
            if is_busy() and not async_pipeline(config):
                respond("command", request_id=req_id, status="rejected", error="busy", code=1)
                continue

            def _command_job(cmd: str, rid: str | None) -> None:
                code = 1
                try:
                    code = _act_on_text_command(cmd, dry_run=False)
                except Exception as exc:  # noqa: BLE001
                    emit("error", text=str(exc))
                    code = 1
                finally:
                    status = "ok" if code in {0, 120} else "error"
                    respond("command", request_id=rid, status=status, code=code)
                    emit("done", code=code, id=rid)

            threading.Thread(
                target=_command_job,
                args=(text, req_id),
                daemon=True,
                name="cast-command",
            ).start()
        elif op == "rotate_phone_token":
            config = load_config()
            if not getattr(config, "phone_remote", False):
                respond("rotate_phone_token", request_id=req_id, status="error", error="phone_remote_disabled")
            else:
                _start_phone_remote_if_enabled(config, rotate_token=True)
                from aspin.phone_remote import remote_state

                snap = remote_state().snapshot()
                respond(
                    "rotate_phone_token",
                    request_id=req_id,
                    status="ok",
                    url=str(snap.get("url") or ""),
                    code=0,
                )
        elif op in {"shutdown", "quit"}:
            _engine_stop(speak_ack=False)
            try:
                from aspin.phone_remote import stop_phone_remote

                stop_phone_remote()
            except Exception:  # noqa: BLE001
                pass
            respond("shutdown", request_id=req_id, status="ok")
            emit("bye")
            return 0
        else:
            emit("error", text=f"Unknown op {op}")
            respond(op or "unknown", request_id=req_id, status="error", error=f"unknown_op:{op}")
    try:
        from aspin.phone_remote import stop_phone_remote

        stop_phone_remote()
    except Exception:  # noqa: BLE001
        pass
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aspin", description="CAST verbal desktop agent")
    parser.add_argument(
        "--list-mics",
        action="store_true",
        help="List sounddevice input indices (pin one in aspin.yaml mic_device)",
    )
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

    if args.list_mics:
        from aspin.voice import bootstrap_input_device, default_input_key, list_input_devices, reset_input_device_state

        default_index, default_name = default_input_key()
        reset_input_device_state()
        pinned = bootstrap_input_device(load_config())
        print(f"Windows default input: {default_name} ({default_index})")
        print(f"CAST will capture from: {pinned[1]} ({pinned[0]})")
        print("Tip: set your earphone/headset mic as Windows default if you speak into that.")
        print()
        for device in list_input_devices():
            index = int(device["index"])
            name = str(device["name"])
            markers: list[str] = []
            if index == -1:
                markers.append("config alias")
            if index == default_index or (index == -1 and default_index == -1):
                markers.append("windows default")
            suffix = f"  [{', '.join(markers)}]" if markers else ""
            print(f"{index}: {name}{suffix}")
        return 0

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
