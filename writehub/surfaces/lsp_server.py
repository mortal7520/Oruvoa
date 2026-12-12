"""Unified Writing LSP (JSON-RPC 2.0 Content-Length stdio): merges WriteHub CJK/compliance/OSS diagnostics directly into IDEs."""

from __future__ import annotations

import bisect
from collections import OrderedDict
import json
import sys
from typing import Any, BinaryIO, Dict, List, Mapping, Optional, Tuple

from .. import __version__
from .facade import WriteHubService

_LSP_SEV = {"blocking": 1, "review_required": 2, "advisory": 3, "info": 3}


def _utf16_len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


def _line_starts(text: str) -> Tuple[int, ...]:
    starts = [0]
    idx = text.find("\n")
    while idx != -1:
        starts.append(idx + 1)
        idx = text.find("\n", idx + 1)
    return tuple(starts)


def _offset_to_lsp_pos(text: str, starts: Tuple[int, ...], offset: int) -> Dict[str, int]:
    pos = max(0, min(int(offset), len(text)))
    ln = max(0, bisect.bisect_right(starts, pos) - 1)
    prefix = text[starts[ln] : pos]
    return {"line": ln, "character": _utf16_len(prefix)}


def _to_lsp_diagnostics(findings: List[Mapping[str, Any]], *, text: str = "") -> List[Dict[str, Any]]:
    norm = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    starts = _line_starts(norm) if norm else (0,)
    lines = norm.split("\n") if norm else []
    out: List[Dict[str, Any]] = []
    for f in findings:
        if norm and f.get("start_offset") is not None:
            s_off = int(f["start_offset"])
            match = str(f.get("match") or "")
            e_off = int(f["end_offset"]) if f.get("end_offset") is not None else min(len(norm), s_off + max(1, len(match)))
            start_pos = _offset_to_lsp_pos(norm, starts, s_off)
            end_pos = _offset_to_lsp_pos(norm, starts, max(s_off + 1, e_off))
        else:
            ln = max(0, int(f.get("line") or 1) - 1)
            col_py = max(0, int(f.get("column") or 1) - 1)
            match = str(f.get("match") or "")
            if ln < len(lines):
                line_body = lines[ln]
                start_ch = _utf16_len(line_body[:col_py])
                end_ch = _utf16_len(line_body[: col_py + max(1, len(match))])
            else:
                start_ch = col_py
                end_ch = col_py + max(1, _utf16_len(match))
            start_pos = {"line": ln, "character": start_ch}
            end_pos = {"line": ln, "character": max(start_ch + 1, end_ch)}
        out.append({
            "range": {"start": start_pos, "end": end_pos},
            "severity": _LSP_SEV.get(str(f.get("severity") or "advisory").lower(), 3),
            "code": str(f.get("rule") or f.get("code") or "writehub"),
            "source": f"writehub:{f.get('engine') or 'core'}",
            "message": str(f.get("message") or ""),
        })
    return out


_DOC_BUFFERS: "OrderedDict[str, str]" = OrderedDict()
_MAX_DOC_BUFFERS = 256


def _utf16_col_to_py_idx(line_body: str, utf16_col: int) -> int:
    if utf16_col <= 0:
        return 0
    units = 0
    for idx, ch in enumerate(line_body):
        if units >= utf16_col:
            return idx
        units += 2 if ord(ch) > 0xFFFF else 1
    return len(line_body)


def _apply_lsp_change(doc: str, change: Mapping[str, Any]) -> str:
    new_text = str(change.get("text") or "")
    rng = change.get("range")
    if not isinstance(rng, Mapping):
        return new_text
    lines = doc.splitlines(keepends=True)

    def _pos_to_offset(pos: Mapping[str, Any]) -> int:
        ln = max(0, int(pos.get("line") or 0))
        ch = max(0, int(pos.get("character") or 0))
        if ln >= len(lines):
            return len(doc)
        line_full = lines[ln]
        line_body = line_full.rstrip("\r\n")
        return sum(len(x) for x in lines[:ln]) + _utf16_col_to_py_idx(line_body, ch)

    s = _pos_to_offset(rng.get("start") or {})
    e = _pos_to_offset(rng.get("end") or {})
    return doc[:s] + new_text + doc[max(s, e) :]


def _set_doc_buffer(uri: str, text: str) -> None:
    _DOC_BUFFERS[uri] = text
    _DOC_BUFFERS.move_to_end(uri)
    while len(_DOC_BUFFERS) > _MAX_DOC_BUFFERS:
        _DOC_BUFFERS.popitem(last=False)


def handle_lsp_message(msg: Mapping[str, Any], *, service: Optional[WriteHubService] = None, use_oss: bool = True) -> List[Dict[str, Any]]:
    """Process one LSP JSON-RPC message and return 0+ outgoing JSON-RPC messages (responses/notifications)."""
    if not isinstance(msg, Mapping):
        return []
    svc = service if service is not None else WriteHubService(with_store=False)
    method = str(msg.get("method") or "")
    rid = msg.get("id")
    params = msg.get("params") if isinstance(msg.get("params"), Mapping) else {}

    if method == "initialize":
        return [{
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "serverInfo": {"name": "writehub-lsp", "version": __version__},
                "capabilities": {"textDocumentSync": {"openClose": True, "change": 1, "save": {"includeText": True}}},
            },
        }]
    if method == "shutdown":
        return [{"jsonrpc": "2.0", "id": rid, "result": None}]
    if method == "textDocument/didClose":
        td = params.get("textDocument") if isinstance(params.get("textDocument"), Mapping) else {}
        uri = str(td.get("uri") or "")
        if uri:
            _DOC_BUFFERS.pop(uri, None)
            return [{"jsonrpc": "2.0", "method": "textDocument/publishDiagnostics", "params": {"uri": uri, "diagnostics": []}}]
        return []
    if method in ("textDocument/didOpen", "textDocument/didChange", "textDocument/didSave"):
        td = params.get("textDocument") if isinstance(params.get("textDocument"), Mapping) else {}
        uri = str(td.get("uri") or "")
        if not uri:
            return []
        has_text = False
        text = _DOC_BUFFERS.get(uri, "")
        if isinstance(td.get("text"), str):
            text, has_text = td["text"], True
        elif isinstance(params.get("contentChanges"), list) and params["contentChanges"]:
            for ch in params["contentChanges"]:
                if isinstance(ch, Mapping) and isinstance(ch.get("text"), str):
                    text = _apply_lsp_change(text, ch)
                    has_text = True
        elif isinstance(params.get("text"), str):
            text, has_text = params["text"], True
        if has_text:
            _set_doc_buffer(uri, text)
            rep = svc.lint(text, "everyday_bilingual", use_oss=use_oss)
            return [{
                "jsonrpc": "2.0",
                "method": "textDocument/publishDiagnostics",
                "params": {"uri": uri, "diagnostics": _to_lsp_diagnostics(list(rep.get("findings") or ()), text=text)},
            }]
    return []


def _read_lsp_frame(stream: BinaryIO) -> Optional[Dict[str, Any]]:
    headers: Dict[str, str] = {}
    while True:
        line = stream.readline()
        if not line:
            return None
        s = line.decode("ascii", errors="replace").strip()
        if not s:
            break
        if ":" in s:
            k, v = s.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    clen = int(headers.get("content-length") or "0")
    if clen <= 0 or clen > 16 * 1024 * 1024:
        return None
    body = stream.read(clen)
    return json.loads(body.decode("utf-8", errors="replace"))


def _write_lsp_frame(stream: BinaryIO, payload: Mapping[str, Any]) -> None:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    hdr = f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii")
    stream.write(hdr + raw)
    stream.flush()


def run_unified_lsp(*, use_oss: bool = True) -> int:
    """Serve unified WriteHub LSP over stdio (Content-Length framing)."""
    svc = WriteHubService(with_store=False)
    inp, outp = sys.stdin.buffer, sys.stdout.buffer
    while True:
        try:
            msg = _read_lsp_frame(inp)
        except (ValueError, OSError):
            break
        if msg is None:
            break
        if msg.get("method") == "exit":
            break
        try:
            resps = handle_lsp_message(msg, service=svc, use_oss=use_oss)
        except Exception as exc:
            rid = msg.get("id")
            resps = [{"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": f"{type(exc).__name__}: {exc}"}}] if rid is not None else []
        for resp in resps:
            _write_lsp_frame(outp, resp)
    return 0


__all__ = ["handle_lsp_message", "run_unified_lsp"]
