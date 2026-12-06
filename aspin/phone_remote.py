"""LAN phone controller — HTML UI + command/dictate API (no internet)."""

from __future__ import annotations

import ipaddress
import json
import secrets
import socket
import ssl
import threading
import time
import wave
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

from aspin.bus import emit, log

_STATIC_DIR = Path(__file__).resolve().parent / "static" / "phone_remote"

CommandHandler = Callable[[str], int]
DictateHandler = Callable[[Path], tuple[int, str, str]]
BusyChecker = Callable[[], bool]
StopHandler = Callable[[], None]
RewarmHandler = Callable[[], tuple[bool, str]]

_PRIVATE_NETS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)


class PhoneRemoteState:
    def __init__(self) -> None:
        self.token: str = ""
        self.url: str = ""
        self.port: int = 0
        self.last_heard: str = ""
        self.last_will: str = ""
        self.last_error: str = ""
        self.last_result: str = ""
        self.last_answer: str = ""
        self.job_id: str = ""
        self.job_phase: str = ""
        self.enabled: bool = False
        self.https: bool = False
        self.lan_ip: str = ""
        self.lan_ips: list[str] = []
        self._lock = threading.Lock()
        self._gen = 0
        self._cond = threading.Condition(self._lock)

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return {
                "enabled": self.enabled,
                "last_heard": self.last_heard,
                "last_will": self.last_will,
                "last_error": self.last_error,
                "last_result": self.last_result,
                "last_answer": self.last_answer,
                "job_id": self.job_id,
                "job_phase": self.job_phase,
                "url": self.url,
                "port": self.port,
                "https": self.https,
                "lan_ip": self.lan_ip,
                "lan_ips": list(self.lan_ips),
            }

    def set_heard(self, text: str) -> None:
        with self._cond:
            self.last_heard = text
            self.last_error = ""
            self._bump()

    def set_will(self, text: str) -> None:
        with self._cond:
            self.last_will = text
            self._bump()

    def set_error(self, text: str) -> None:
        from aspin.phone_ux import humanize_result

        human = humanize_result(text, error=True)
        with self._cond:
            self.last_error = human
            self.job_phase = "error"
            self.last_result = human
            self._bump()

    def clear_will(self) -> None:
        with self._cond:
            if self.last_will:
                self.last_will = ""
                self._bump()

    def begin_job(self, text: str) -> str:
        job_id = secrets.token_hex(4)
        with self._cond:
            self.job_id = job_id
            self.job_phase = "queued"
            self.last_heard = text
            self.last_will = text
            self.last_error = ""
            self.last_result = ""
            self.last_answer = ""
            self._bump()
        return job_id

    def set_phase(self, phase: str, *, will: str | None = None) -> None:
        with self._cond:
            self.job_phase = phase
            if will is not None:
                self.last_will = will
            self._bump()

    def finish_job(self, result: str, *, error: bool = False) -> None:
        from aspin.phone_ux import humanize_result

        human = humanize_result(result, error=error)
        with self._cond:
            self.job_phase = "error" if error else "done"
            self.last_result = human
            if error:
                self.last_error = human
            else:
                self.last_error = ""
            self.last_will = ""
            self._bump()

    def set_last_result(self, result: str) -> None:
        from aspin.phone_ux import humanize_result

        with self._cond:
            self.last_result = humanize_result(result)
            self._bump()

    def set_answer(self, text: str) -> None:
        with self._cond:
            self.last_answer = (text or "").strip()[:500]
            if self.last_answer:
                self.last_result = self.last_answer
            self._bump()

    def clear_answer(self) -> None:
        with self._cond:
            if self.last_answer:
                self.last_answer = ""
                self._bump()

    def wait_generation(self, seen: int, timeout: float) -> int:
        with self._cond:
            if self._gen != seen:
                return self._gen
            self._cond.wait(timeout=timeout)
            return self._gen

    def generation(self) -> int:
        with self._lock:
            return self._gen

    def _bump(self) -> None:
        self._gen += 1
        self._cond.notify_all()


_state = PhoneRemoteState()
_server: ThreadingHTTPServer | None = None
_thread: threading.Thread | None = None
_command_handler: CommandHandler | None = None
_dictate_handler: DictateHandler | None = None
_busy_checker: BusyChecker | None = None
_stop_handler: StopHandler | None = None
_rewarm_handler: RewarmHandler | None = None
_log_dir: Path | None = None


def remote_state() -> PhoneRemoteState:
    return _state


def _is_private_ipv4(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if not isinstance(addr, ipaddress.IPv4Address):
        return False
    return any(addr in net for net in _PRIVATE_NETS)


def lan_ips() -> list[str]:
    """Private IPv4 addresses available on this machine (deduped, preferred first)."""
    found: list[str] = []

    def _add(ip: str) -> None:
        if ip and _is_private_ipv4(ip) and ip not in found:
            found.append(ip)

    preferred = ""
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.connect(("1.1.1.1", 80))
            preferred = sock.getsockname()[0]
            _add(preferred)
        finally:
            sock.close()
    except OSError:
        pass

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            _add(info[4][0])
    except OSError:
        pass

    try:
        import psutil  # type: ignore

        for addrs in psutil.net_if_addrs().values():
            for addr in addrs:
                if getattr(addr, "family", None) == socket.AF_INET:
                    _add(str(addr.address))
    except Exception:  # noqa: BLE001
        pass

    if preferred and preferred in found and found[0] != preferred:
        found.remove(preferred)
        found.insert(0, preferred)
    return found


def lan_ip() -> str:
    """Best-effort LAN IPv4 (no packets sent beyond UDP connect)."""
    ips = lan_ips()
    return ips[0] if ips else "127.0.0.1"


def _tls_dir(log_dir: Path) -> Path:
    path = Path(log_dir) / "phone_remote_tls"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _load_or_create_token(log_dir: Path, *, rotate: bool = False) -> str:
    token_path = _tls_dir(log_dir) / "token.txt"
    if not rotate and token_path.is_file():
        existing = token_path.read_text(encoding="utf-8").strip()
        if existing and len(existing) >= 12:
            return existing
    token = secrets.token_urlsafe(18)
    token_path.write_text(token, encoding="utf-8")
    return token


def ensure_tls_files(log_dir: Path, host_ips: list[str] | str) -> tuple[Path, Path]:
    """Create (or reuse) a LAN self-signed cert so phone mic works (HTTPS required)."""
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID
    except ImportError as exc:
        raise RuntimeError(
            "Need cryptography for phone-remote HTTPS (mic). "
            "Run: py -m pip install cryptography"
        ) from exc

    if isinstance(host_ips, str):
        hosts = [host_ips]
    else:
        hosts = list(host_ips)
    for fallback in ("127.0.0.1",):
        if fallback not in hosts:
            hosts.append(fallback)
    meta_key = ",".join(sorted(set(hosts)))

    tls_dir = _tls_dir(log_dir)
    cert_path = tls_dir / "cert.pem"
    key_path = tls_dir / "key.pem"
    meta_path = tls_dir / "host.txt"
    if (
        cert_path.is_file()
        and key_path.is_file()
        and meta_path.is_file()
        and meta_path.read_text(encoding="utf-8").strip() == meta_key
    ):
        return cert_path, key_path

    primary = hosts[0] if hosts else "127.0.0.1"
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, f"CAST phone remote ({primary})"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "CAST local"),
        ]
    )
    san: list[x509.GeneralName] = [
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
    ]
    for host in hosts:
        if host in {"127.0.0.1", "localhost"}:
            continue
        try:
            san.append(x509.IPAddress(ipaddress.ip_address(host)))
        except ValueError:
            san.append(x509.DNSName(host))

    now = datetime.now(timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=825))
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .sign(key, hashes.SHA256())
    )
    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    meta_path.write_text(meta_key, encoding="utf-8")
    return cert_path, key_path


def _wrap_https(server: ThreadingHTTPServer, cert_path: Path, key_path: Path) -> None:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))
    server.socket = ctx.wrap_socket(server.socket, server_side=True)


def _token_ok(handler: BaseHTTPRequestHandler, query: dict[str, list[str]]) -> bool:
    header = handler.headers.get("X-Aspin-Token") or handler.headers.get("Authorization") or ""
    if header.lower().startswith("bearer "):
        header = header[7:].strip()
    q = (query.get("token") or [""])[0].strip()
    path_parts = [p for p in urlparse(handler.path).path.split("/") if p]
    path_token = ""
    if len(path_parts) >= 2 and path_parts[0] == "t":
        path_token = path_parts[1]
    provided = q or header or path_token
    return bool(_state.token) and secrets.compare_digest(provided, _state.token)


def _status_hint(agent_status: str, busy: bool, depth: int, phase: str) -> str:
    if agent_status == "STOPPED":
        return "Stopped — Send o Dictate ulit para mag-resume"
    if agent_status == "DEGRADED":
        return "Voice degraded sa PC — Retry voice o mag-type"
    if phase == "planning":
        return "Iniisip…"
    if phase == "acting":
        return "Ginagawa…"
    if phase == "queued" or (busy and depth > 0):
        return f"Busy · pila {depth}" if depth > 0 else "Nakapila…"
    if busy or agent_status in {"ACTING", "QUEUED", "PLANNING", "TRANSCRIBING"}:
        if depth > 0:
            return f"Busy · pila {depth}"
        return "Ginagawa…"
    try:
        from aspin.phone_ux import listening_hint
        from aspin.session import get_session

        return listening_hint(in_session=get_session().in_session())
    except Exception:  # noqa: BLE001
        return "Ready — hold Dictate o Send"


def _agent_snapshot() -> tuple[str, int, bool]:
    try:
        from aspin.action_queue import queue_depth
        from aspin.status import get_status

        status = get_status().value
        depth = int(queue_depth())
    except Exception:  # noqa: BLE001
        status = "LISTENING"
        depth = 0
    busy = bool(_busy_checker() if _busy_checker else False)
    if status in {"ACTING", "QUEUED", "PLANNING", "TRANSCRIBING"}:
        busy = True
    return status, depth, busy


def _status_payload() -> dict[str, object]:
    snap = _state.snapshot()
    agent_status, depth, busy = _agent_snapshot()
    phase = str(snap.get("job_phase") or "")
    if not busy and agent_status in {"LISTENING", "STOPPED"} and phase in {"", "done", "error"}:
        if snap.get("last_will"):
            _state.clear_will()
            snap = _state.snapshot()
            phase = str(snap.get("job_phase") or "")
    from aspin.phone_ux import prompt_snapshot, recovery_ctas
    from aspin.session import get_session

    prompt = prompt_snapshot()
    try:
        follow_up = bool(get_session().in_session())
    except Exception:  # noqa: BLE001
        follow_up = False
    return {
        "ok": True,
        "busy": busy,
        "agent_status": agent_status,
        "queue_depth": depth,
        "hint": _status_hint(agent_status, busy, depth, phase),
        "follow_up": follow_up,
        "last_heard": snap["last_heard"],
        "last_will": snap["last_will"],
        "last_error": snap["last_error"],
        "last_result": snap["last_result"],
        "last_answer": snap["last_answer"],
        "job_id": snap["job_id"],
        "job_phase": snap["job_phase"],
        "prompt_kind": prompt.get("kind") or "",
        "prompt_message": prompt.get("message") or "",
        "prompt_choices": prompt.get("choices") or [],
        "ctas": recovery_ctas(
            agent_status=agent_status,
            last_error=str(snap.get("last_error") or ""),
            busy=busy,
        ),
        "offline": True,
        "https": snap["https"],
        "lan_ip": snap["lan_ip"],
        "lan_ips": snap["lan_ips"],
    }


def _help_payload() -> dict[str, object]:
    phrases = [
        "CAST open Spotify",
        "CAST play About You",
        "CAST open Notepad",
        "CAST open Terminal",
        "CAST open Chrome",
        "CAST close Chrome",
        "CAST open Explorer",
        "CAST search photos of dogs",
        "CAST ano ang RAM",
        "CAST demo mode on",
        "CAST demo mode off",
        "CAST stop",
    ]
    apps: list[str] = []
    try:
        from aspin import apps as apps_mod

        specs = getattr(apps_mod, "_SPECS", {}) or {}
        apps = sorted(str(k) for k in specs.keys())[:16]
    except Exception:  # noqa: BLE001
        apps = ["spotify", "notepad", "terminal", "chrome", "explorer", "calculator"]
    for app in apps:
        line = f"CAST open {app}"
        if line not in phrases:
            phrases.append(line)
    return {
        "ok": True,
        "title": "What can I say?",
        "phrases": phrases[:24],
        "apps": apps,
        "tip": "Same Wi‑Fi lang. Hold Dictate o type + Send. Volume Down = STOP.",
    }


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: object) -> None:
        return

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Aspin-Token, Authorization")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def _json(self, code: int, payload: dict[str, object]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _bytes(self, code: int, data: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self._cors()
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0:
            return b""
        if length > 8_000_000:
            raise ValueError("payload_too_large")
        return self.rfile.read(length)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path in {"/", "/health"}:
            self._json(
                200,
                {
                    "ok": True,
                    "service": "aspin-phone-remote",
                    "https": _state.https,
                    "offline": True,
                },
            )
            return

        parts = [p for p in path.split("/") if p]
        if len(parts) >= 2 and parts[0] == "t":
            token = parts[1]
            if not _state.token or not secrets.compare_digest(token, _state.token):
                self._json(401, {"error": "invalid_token", "message": "Token expired — Re-pair via QR."})
                return
            rest = "/".join(parts[2:]) if len(parts) > 2 else ""
            if rest in {"", "index.html"}:
                return self._serve_static("index.html", "text/html; charset=utf-8")
            if rest == "style.css":
                return self._serve_static("style.css", "text/css; charset=utf-8")
            if rest == "app.js":
                return self._serve_static("app.js", "application/javascript; charset=utf-8")
            if rest == "manifest.webmanifest":
                return self._serve_static("manifest.webmanifest", "application/manifest+json")
            self._json(404, {"error": "not_found"})
            return

        if path == "/api/status":
            if not _token_ok(self, query):
                self._json(401, {"error": "invalid_token", "message": "Token expired — Re-pair via QR."})
                return
            self._json(200, _status_payload())
            return

        if path == "/api/help":
            if not _token_ok(self, query):
                self._json(401, {"error": "invalid_token", "message": "Token expired — Re-pair via QR."})
                return
            self._json(200, _help_payload())
            return

        if path == "/api/events":
            if not _token_ok(self, query):
                self._json(401, {"error": "invalid_token", "message": "Token expired — Re-pair via QR."})
                return
            self._sse_events()
            return

        self._json(404, {"error": "not_found"})

    def _sse_events(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "keep-alive")
        self._cors()
        self.end_headers()
        seen = -1
        try:
            for _ in range(600):
                gen = _state.wait_generation(seen, timeout=1.0)
                if gen == seen:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                seen = gen
                payload = json.dumps(_status_payload(), ensure_ascii=False)
                self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            return

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        if not _token_ok(self, query):
            self._json(401, {"error": "invalid_token", "message": "Token expired — Re-pair via QR."})
            return

        if path == "/api/command":
            try:
                raw = self._read_body()
                payload = json.loads(raw.decode("utf-8") or "{}")
            except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
                self._json(400, {"error": "invalid_json"})
                return
            text = str(payload.get("text") or "").strip()
            if not text:
                self._json(400, {"error": "empty_text"})
                return
            if _busy_checker and _busy_checker():
                from aspin.config import async_pipeline, load_config

                if not async_pipeline(load_config()):
                    self._json(409, {"error": "busy", "message": "Busy pa — tapusin muna yung last command."})
                    return
            if _command_handler is None:
                self._json(503, {"error": "not_ready"})
                return
            job_id = _state.begin_job(text)
            emit("heard", text=text, raw=text)

            def _run() -> None:
                try:
                    _state.set_phase("planning")
                    assert _command_handler is not None
                    code = _command_handler(text)
                    snap = _state.snapshot()
                    phase = str(snap.get("job_phase") or "")
                    # Async queue / plan_runner own done|error|queued|acting.
                    if phase in {"done", "error", "queued", "acting"}:
                        return
                    if code in {0, 120}:
                        _state.finish_job(str(snap.get("last_result") or "ok"))
                    else:
                        err = str(snap.get("last_error") or f"exit {code}")
                        _state.finish_job(err, error=True)
                except Exception as exc:  # noqa: BLE001
                    _state.set_error(str(exc))
                    emit("error", text=str(exc))

            threading.Thread(target=_run, daemon=True, name="phone-command").start()
            self._json(
                202,
                {"ok": True, "heard": text, "will": text, "busy": True, "job_id": job_id},
            )
            return

        if path == "/api/stop":
            if _stop_handler is None:
                self._json(503, {"error": "not_ready"})
                return
            try:
                _stop_handler()
            except Exception as exc:  # noqa: BLE001
                _state.set_error(str(exc))
                self._json(500, {"error": str(exc)})
                return
            _state.clear_will()
            _state.set_phase("")
            self._json(200, {"ok": True, "stopped": True})
            return

        if path == "/api/rewarm":
            if _rewarm_handler is None:
                self._json(503, {"error": "not_ready"})
                return
            try:
                ok, message = _rewarm_handler()
            except Exception as exc:  # noqa: BLE001
                _state.set_error(str(exc))
                self._json(500, {"error": str(exc)})
                return
            if ok:
                self._json(200, {"ok": True, "rewarmed": True, "message": message or "Voice ready"})
            else:
                self._json(500, {"ok": False, "error": "warmup_failed", "message": message or "Warmup failed"})
            return

        if path == "/api/dictate":
            if _dictate_handler is None:
                self._json(503, {"error": "not_ready"})
                return
            if _busy_checker and _busy_checker():
                from aspin.config import async_pipeline, load_config

                if not async_pipeline(load_config()):
                    self._json(409, {"error": "busy", "message": "Busy pa — tapusin muna yung last command."})
                    return
            try:
                raw = self._read_body()
            except ValueError:
                self._json(413, {"error": "payload_too_large"})
                return
            if len(raw) < 44:
                self._json(400, {"error": "empty_audio"})
                return
            wav_path = _write_upload_wav(raw)
            try:
                code, heard, raw_text = _dictate_handler(wav_path)
            except Exception as exc:  # noqa: BLE001
                _state.set_error(str(exc))
                self._json(500, {"error": str(exc)})
                return
            finally:
                try:
                    wav_path.unlink(missing_ok=True)
                except OSError:
                    pass
            if not (heard or "").strip():
                self._json(400, {"error": "empty_transcript", "message": "Walang narinig — ulit."})
                return
            display_raw = (raw_text or heard).strip()
            job_id = _state.begin_job(heard)
            emit("heard", text=heard, raw=display_raw)
            if _command_handler is not None:
                text = heard

                def _run() -> None:
                    try:
                        _state.set_phase("planning")
                        assert _command_handler is not None
                        code = _command_handler(text)
                        snap = _state.snapshot()
                        phase = str(snap.get("job_phase") or "")
                        if phase in {"done", "error", "queued", "acting"}:
                            return
                        if code in {0, 120}:
                            _state.finish_job(str(snap.get("last_result") or "ok"))
                        else:
                            err = str(snap.get("last_error") or f"exit {code}")
                            _state.finish_job(err, error=True)
                    except Exception as exc:  # noqa: BLE001
                        _state.set_error(str(exc))
                        emit("error", text=str(exc))

                threading.Thread(target=_run, daemon=True, name="phone-dictate").start()
            self._json(
                202,
                {
                    "ok": True,
                    "heard": heard,
                    "raw": display_raw,
                    "will": heard,
                    "code": code,
                    "busy": True,
                    "job_id": job_id,
                },
            )
            return

        self._json(404, {"error": "not_found"})

    def _serve_static(self, name: str, content_type: str) -> None:
        path = _STATIC_DIR / name
        if not path.is_file():
            self._json(404, {"error": "missing_static", "file": name})
            return
        data = path.read_bytes()
        self._bytes(200, data, content_type)


def _write_upload_wav(raw: bytes) -> Path:
    base = _log_dir or (Path.cwd() / "logs")
    audio_dir = base / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    path = audio_dir / f"phone-{time.time_ns()}.wav"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
        path.write_bytes(raw)
        return path
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(raw)
    return path


def _publish_ready(info: dict[str, object]) -> None:
    emit(
        "phone_remote",
        enabled=True,
        url=info["url"],
        lan_ip=info["lan_ip"],
        lan_ips=info.get("lan_ips") or [],
        port=info["port"],
        https=True,
    )


def start_phone_remote(
    *,
    port: int,
    log_dir: Path,
    command_handler: CommandHandler,
    dictate_handler: DictateHandler,
    busy_checker: BusyChecker,
    stop_handler: StopHandler | None = None,
    rewarm_handler: RewarmHandler | None = None,
    rotate_token: bool = False,
) -> dict[str, object]:
    """Bind LAN HTTPS server (self-signed) so phone mic / getUserMedia works."""
    global _server, _thread, _command_handler, _dictate_handler, _busy_checker
    global _stop_handler, _rewarm_handler, _log_dir
    stop_phone_remote(clear_token=False)
    _command_handler = command_handler
    _dictate_handler = dictate_handler
    _busy_checker = busy_checker
    _stop_handler = stop_handler
    _rewarm_handler = rewarm_handler
    _log_dir = log_dir
    token = _load_or_create_token(Path(log_dir), rotate=rotate_token)
    ips = lan_ips()
    ip = ips[0] if ips else "127.0.0.1"
    cert_path, key_path = ensure_tls_files(Path(log_dir), ips or [ip])
    server = ThreadingHTTPServer(("0.0.0.0", int(port)), _Handler)
    server.daemon_threads = True
    _wrap_https(server, cert_path, key_path)
    _server = server
    _state.token = token
    _state.port = int(port)
    _state.https = True
    _state.lan_ip = ip
    _state.lan_ips = list(ips)
    _state.url = f"https://{ip}:{int(port)}/t/{token}/"
    _state.enabled = True
    _state.last_heard = ""
    _state.last_will = ""
    _state.last_error = ""
    _state.last_result = ""
    _state.last_answer = ""
    _state.job_id = ""
    _state.job_phase = ""

    def _serve() -> None:
        try:
            server.serve_forever(poll_interval=0.3)
        except Exception as exc:  # noqa: BLE001
            log(f"Phone remote stopped: {exc}")

    _thread = threading.Thread(target=_serve, daemon=True, name="aspin-phone-remote")
    _thread.start()
    info = {
        "enabled": True,
        "url": _state.url,
        "lan_ip": ip,
        "lan_ips": list(ips),
        "port": int(port),
        "token": token,
        "https": True,
        "lan_loopback_only": ip.startswith("127."),
    }
    _publish_ready(info)
    warn = " (WARN: only loopback — check VPN/Wi‑Fi)" if info["lan_loopback_only"] else ""
    log(f"Phone remote: {_state.url} (HTTPS LAN{warn} — accept cert warning once for mic)")
    return info


def rotate_phone_token(
    *,
    port: int,
    log_dir: Path,
    command_handler: CommandHandler,
    dictate_handler: DictateHandler,
    busy_checker: BusyChecker,
    stop_handler: StopHandler | None = None,
    rewarm_handler: RewarmHandler | None = None,
) -> dict[str, object]:
    """Force a new pairing token and restart the phone remote server."""
    return start_phone_remote(
        port=port,
        log_dir=log_dir,
        command_handler=command_handler,
        dictate_handler=dictate_handler,
        busy_checker=busy_checker,
        stop_handler=stop_handler,
        rewarm_handler=rewarm_handler,
        rotate_token=True,
    )


def stop_phone_remote(*, clear_token: bool = True) -> None:
    global _server, _thread
    server = _server
    _server = None
    if server is not None:
        try:
            server.shutdown()
        except Exception:  # noqa: BLE001
            pass
        try:
            server.server_close()
        except Exception:  # noqa: BLE001
            pass
    if _thread is not None and _thread.is_alive():
        _thread.join(timeout=1.5)
    _thread = None
    _state.enabled = False
    _state.url = ""
    if clear_token:
        _state.token = ""
    _state.https = False
