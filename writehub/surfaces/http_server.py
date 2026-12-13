"""Hardened local-only HTTP server (:5292) with Host+Origin+Sec-Fetch-Site+JSON CSRF guards, path confinement & /mcp."""

from __future__ import annotations

import json
import mimetypes
import re
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict
from urllib.parse import urlparse

from .. import __version__
from ..kernel.contracts import coerce_bool
from ..kernel.manifest import asset_path
from ..kernel.profiles import list_profiles
from .facade import WriteHubService
from .hooks import run_hook
from .mcp_server import HTTP_FORBIDDEN_ARGS, handle_jsonrpc_request

_ALLOWED_HOST_RE = re.compile(r"^(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$", re.I)
_LOOPBACK_BIND_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_ALLOWED_ORIGIN_RE = re.compile(r"^https?://(?:127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$", re.I)
_MAX_BODY_BYTES = 4 * 1024 * 1024
_FORBIDDEN_HTTP_KEYS = HTTP_FORBIDDEN_ARGS


def _as_str(val: Any, default: str = "") -> str:
    if val is None:
        return default
    if not isinstance(val, str):
        raise ValueError(f"Expected string, got {type(val).__name__}")
    return val


def _strip_unconfined(body: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in body.items() if k not in _FORBIDDEN_HTTP_KEYS}


def _safe_err(exc: Exception) -> str:
    msg = re.sub(r"(?:[A-Za-z]:\\|/(?:home|Users|mnt|tmp|etc|var)/)[^\s'\",;)]+", "<path>", str(exc))
    return f"{type(exc).__name__}: {msg[:240]}"


class _PayloadTooLargeError(ValueError):
    """Raised when request body exceeds _MAX_BODY_BYTES."""


class _LengthRequiredError(ValueError):
    """Raised when request uses unsupported Transfer-Encoding without Content-Length."""


def _read_exact(stream: Any, clen: int) -> bytes:
    buf = bytearray()
    while len(buf) < clen:
        chunk = stream.read(clen - len(buf))
        if not chunk:
            raise ValueError(f"Truncated request body: expected {clen} bytes, got {len(buf)}.")
        buf.extend(chunk)
    return bytes(buf)


def create_http_server(host: str = "127.0.0.1", port: int = 5292, *, with_store: bool = True, allow_remote: bool = False) -> ThreadingHTTPServer:
    """Create a hardened loopback WriteHub v9 HTTP server preserving /health, /api/health, Host/CSRF 403 & confined /mcp."""
    bind_host = (host or "127.0.0.1").strip()
    if not allow_remote and bind_host.lower() not in _LOOPBACK_BIND_HOSTS:
        raise ValueError(f"Refusing non-loopback HTTP bind '{bind_host}' (SECURITY.md loopback policy).")
    svc = WriteHubService(with_store=with_store)
    pub_root = asset_path("public").resolve()

    class _WriteHubHTTPServer(ThreadingHTTPServer):
        address_family = socket.AF_INET6 if ":" in bind_host else socket.AF_INET
        daemon_threads = True
        allow_reuse_address = True
        request_queue_size = 64

    class _Handler(BaseHTTPRequestHandler):
        def setup(self) -> None:
            super().setup()
            try:
                self.request.settimeout(30.0)
            except OSError:
                pass

        def log_message(self, fmt: str, *args: Any) -> None:
            _ = (fmt, args)

        def _check_host(self) -> bool:
            h = (self.headers.get("Host") or "").strip()
            if not h or not _ALLOWED_HOST_RE.match(h):
                self._send_json(403, {"ok": False, "error": "Forbidden Host header (DNS rebinding guard)."})
                return False
            return True

        def _drain_small_body(self) -> None:
            try:
                clen = int(self.headers.get("Content-Length") or "0")
                if 0 < clen <= 8192:
                    self.rfile.read(clen)
            except (ValueError, OSError):
                pass

        def _check_post_csrf(self) -> bool:
            origin = (self.headers.get("Origin") or "").strip()
            if origin and not _ALLOWED_ORIGIN_RE.match(origin):
                self._drain_small_body()
                self._send_json(403, {"ok": False, "error": "Forbidden Origin header (CSRF guard)."})
                return False
            sfs = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
            if sfs and sfs not in ("same-origin", "none"):
                self._drain_small_body()
                self._send_json(403, {"ok": False, "error": "Forbidden cross-site request (CSRF guard)."})
                return False
            ctype = (self.headers.get("Content-Type") or "").strip().lower()
            if not ctype.startswith("application/json"):
                self._drain_small_body()
                self._send_json(415, {"ok": False, "error": "POST requests require Content-Type: application/json."})
                return False
            return True

        def _send_bytes(self, status: int, data: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if data:
                self.wfile.write(data)

        def _send_json(self, status: int, obj: Any) -> None:
            raw = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
            self._send_bytes(status, raw, "application/json; charset=utf-8")

        def _read_json(self) -> Dict[str, Any]:
            te = str(self.headers.get("Transfer-Encoding") or "").strip().lower()
            if te:
                raise _LengthRequiredError(f"Unsupported Transfer-Encoding '{te}'; send explicit Content-Length.")
            raw_cl = self.headers.get("Content-Length")
            if raw_cl is None or not str(raw_cl).strip():
                return {}
            try:
                clen = int(str(raw_cl).strip())
            except ValueError as exc:
                raise ValueError("Invalid Content-Length header.") from exc
            if clen < 0:
                raise ValueError("Negative Content-Length header.")
            if clen == 0:
                return {}
            if clen > _MAX_BODY_BYTES:
                raise _PayloadTooLargeError(f"Request body exceeds {_MAX_BODY_BYTES} bytes limit.")
            raw_bytes = _read_exact(self.rfile, clen)
            try:
                raw = raw_bytes.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ValueError(f"Invalid UTF-8 request body: {exc}") from exc
            data = json.loads(raw) if raw.strip() else {}
            if not isinstance(data, dict):
                raise ValueError("JSON body must be an object.")
            return data

        def _serve_static(self, rel_path: str) -> None:
            rel = "index.html" if rel_path in ("", "/") else rel_path.lstrip("/")
            cand = (pub_root / rel).resolve()
            if (cand != pub_root and pub_root not in cand.parents) or not cand.is_file():
                self._send_json(404, {"ok": False, "error": f"Not found: {rel}"})
                return
            mime, _ = mimetypes.guess_type(str(cand))
            ct = mime or "application/octet-stream"
            if ct.startswith(("text/", "application/javascript", "application/json")):
                ct += "; charset=utf-8"
            self._send_bytes(200, cand.read_bytes(), ct)

        def do_GET(self) -> None:
            if not self._check_host():
                return
            try:
                path = urlparse(self.path).path
                if path in ("/health", "/api/health"):
                    self._send_json(200, {"ok": True, "service": "writehub", "version": __version__})
                elif path == "/api/doctor":
                    self._send_json(200, svc.doctor(check_live_http=True, emit_receipt=False))
                elif path == "/api/ecosystem":
                    self._send_json(200, svc.doctor(check_live_http=True, emit_receipt=False).get("ecosystem") or {})
                elif path == "/api/collab":
                    self._send_json(200, svc.collab_status())
                elif path == "/api/recipes":
                    self._send_json(200, svc.intake("recipes"))
                elif path == "/.well-known/agent-card.json":
                    self._send_json(200, {
                        "name": "write-hub",
                        "version": __version__,
                        "description": "5-layer 6-stage writing orchestrator with 25 local OSS engines",
                        "capabilities": ["intake", "knowledge", "truth", "craft", "longform", "publish"],
                        "endpoints": {"health": "/api/health", "audit": "/api/audit", "fact": "/api/fact", "mcp": "/mcp"},
                    })
                elif path == "/api/profiles":
                    self._send_json(200, {"ok": True, "profiles": list_profiles()})
                elif path == "/api/diff-rules":
                    rules = svc.store.list_diff_rules(include_disabled=True) if svc.store else []
                    self._send_json(200, {"ok": True, "rules": rules})
                elif path == "/mcp":
                    self._send_json(405, {"ok": False, "error": "Use POST /mcp for JSON-RPC requests; SSE GET stream is not enabled."})
                elif path == "/llms.txt":
                    self._serve_static("llms.txt")
                else:
                    self._serve_static(path)
            except Exception as exc:
                self._send_json(500, {"ok": False, "error": _safe_err(exc)})

        def do_POST(self) -> None:
            if not self._check_host() or not self._check_post_csrf():
                return
            path = urlparse(self.path).path
            try:
                body = self._read_json()
                safe = _strip_unconfined(body)
                if path == "/mcp":
                    if body.get("id") is None and str(body.get("method") or "").startswith("notifications/"):
                        self._send_bytes(202, b"", "application/json; charset=utf-8")
                    else:
                        self._send_json(200, handle_jsonrpc_request(body, service=svc, http_confined=True))
                elif path == "/api/hook":
                    self._send_json(200, run_hook(str(safe.get("event") or "session-start"), stdin_text=str(safe.get("stdin") or "")))
                elif path == "/api/lint":
                    self._send_json(200, svc.lint(_as_str(safe.get("text")), _as_str(safe.get("domain_id"), "everyday_bilingual"), use_oss=coerce_bool(safe.get("use_oss"), True), check_links=coerce_bool(safe.get("check_links"), False), sarif=coerce_bool(safe.get("sarif"), False), rdjsonl=coerce_bool(safe.get("rdjsonl"), False), strict_review=coerce_bool(safe.get("strict_review"), False)))
                elif path == "/api/polish":
                    self._send_json(200, svc.polish(_as_str(safe.get("text")), _as_str(safe.get("domain_id"), "everyday_bilingual"), mode=_as_str(safe.get("mode"), "auto"), use_oss=coerce_bool(safe.get("use_oss"), True)))
                elif path == "/api/audit":
                    self._send_json(200, svc.audit(_as_str(safe.get("text")), _as_str(safe.get("domain_id"), "everyday_bilingual"), evidence_text=_as_str(safe.get("evidence_text")), assignment_prompt=_as_str(safe.get("assignment_prompt")), exemplars=safe.get("exemplars") or (), model_family=_as_str(safe.get("model_family")), bib_text=_as_str(safe.get("bib_text")), custom_bib_index=safe.get("custom_bib_index"), verify_live_cite=False, check_links=coerce_bool(safe.get("check_links"), False), sarif=coerce_bool(safe.get("sarif"), False), rdjsonl=coerce_bool(safe.get("rdjsonl"), False), use_oss=coerce_bool(safe.get("use_oss"), True), strict_review=coerce_bool(safe.get("strict_review"), False), audience=_as_str(safe.get("audience")), locale=_as_str(safe.get("locale")), platform=_as_str(safe.get("platform"))))
                elif path == "/api/intake":
                    act = str(safe.pop("action", "prewrite")).lower()
                    if act in ("capture", "recon"):
                        safe["allow_live"] = False
                        safe["allow_live_tools"] = False
                    if act == "capture":
                        kind = str(safe.get("kind") or "note").strip().lower()
                        if kind in ("file", "auto"):
                            safe["kind"] = "note"
                    self._send_json(200, svc.intake(act, **safe))
                elif path == "/api/telemetry":
                    self._send_json(200, svc.telemetry(safe.pop("action", "analyze"), **safe))
                elif path == "/api/fact":
                    act = str(safe.pop("action", "verify")).lower()
                    if act in ("bind", "drift", "load_retractions"):
                        self._send_json(403, {"ok": False, "error": "Filesystem data-binding/import is CLI/MCP only."})
                    else:
                        self._send_json(200, svc.fact(act, **safe))
                elif path == "/api/editorial":
                    self._send_json(200, svc.editorial(safe.pop("action", "playbook"), **safe))
                elif path == "/api/narrative":
                    self._send_json(200, svc.narrative(safe.pop("action", "golden3"), **safe))
                elif path == "/api/capture":
                    kind = str(safe.get("kind") or "note").strip().lower()
                    if kind in ("file", "auto"):
                        kind = "note"
                    self._send_json(200, svc.capture(safe.get("source", ""), kind=kind, title=safe.get("title", ""), tags=safe.get("tags") or (), source_url=safe.get("source_url", ""), allow_live_tools=False))
                elif path == "/api/kb":
                    act = str(safe.pop("action", "query")).lower()
                    if act == "drift":
                        self._send_json(403, {"ok": False, "error": "Repo drift scan is CLI/MCP only."})
                    else:
                        self._send_json(200, svc.kb(act, **safe))
                elif path == "/api/publish":
                    fmt = str(safe.pop("format", "typst_pdf")).lower()
                    if fmt == "wenyan_publish":
                        self._send_json(403, {"ok": False, "error": "WeChat publish requires CLI confirmation."})
                    else:
                        self._send_json(200, svc.publish(fmt, safe.pop("text", ""), **safe))
                elif path == "/api/draftbox":
                    self._send_json(200, svc.draftbox(safe.pop("title", "Draft"), safe.pop("text", ""), **safe))
                elif path == "/api/gpu":
                    self._send_json(200, svc.gpu(safe.pop("action", "perplexity"), **safe))
                elif path == "/api/diff-rules/learn":
                    if not svc.store:
                        self._send_json(503, {"ok": False, "error": "Store disabled."})
                    else:
                        self._send_json(200, svc.learn_diff(safe.get("before", ""), safe.get("after", ""), domain_id=safe.get("domain_id", "general"), rationale=safe.get("rationale", "")))
                elif path == "/api/diff-rules/toggle":
                    if not svc.store:
                        self._send_json(503, {"ok": False, "error": "Store disabled."})
                    else:
                        self._send_json(200, svc.store.toggle_diff_rule(str(safe["rule_key"]), enabled=coerce_bool(safe.get("enabled"), True)))
                elif path == "/api/diff-rules/delete":
                    if not svc.store:
                        self._send_json(503, {"ok": False, "error": "Store disabled."})
                    else:
                        self._send_json(200, svc.store.delete_diff_rule(str(safe["rule_key"])))
                else:
                    self._send_json(404, {"ok": False, "error": f"Unknown API endpoint: {path}"})
            except _PayloadTooLargeError as exc:
                self._send_json(413, {"ok": False, "error": _safe_err(exc)})
            except _LengthRequiredError as exc:
                self._send_json(411, {"ok": False, "error": _safe_err(exc)})
            except (ValueError, KeyError, TypeError, AttributeError, json.JSONDecodeError) as exc:
                self._send_json(400, {"ok": False, "error": _safe_err(exc)})
            except PermissionError as exc:
                self._send_json(403, {"ok": False, "error": _safe_err(exc)})
            except Exception as exc:
                self._send_json(500, {"ok": False, "error": _safe_err(exc)})

    return _WriteHubHTTPServer((bind_host, int(port)), _Handler)


def serve_http(host: str = "127.0.0.1", port: int = 5292) -> int:
    srv = create_http_server(host, port, with_store=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


__all__ = ["create_http_server", "serve_http"]
