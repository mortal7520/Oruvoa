"""12 KV-cache-friendly MCP tools (JSON-RPC 2.0 stdio + confined HTTP /mcp) & SEP-1865 Studio resource."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from .. import __version__
from ..kernel.arch_audit import run_arch_audit
from ..kernel.contracts import coerce_bool
from ..kernel.manifest import asset_path, load_manifest, set_module_state, swap_slot_provider, verify_modules
from ..kernel.profiles import SUPPORTED_LOCALES, list_profiles
from ..kernel.sanitize import audit_repo_sanitization
from .facade import NARRATIVE_SECRET_VISIBILITIES, WriteHubService

_ERR_PATH_RE = re.compile(r"(?:[A-Za-z]:\\[^\s'\",;:]+|/(?:home|Users|tmp|var|etc|mnt|root)/[^\s'\",;:]+)")


def _safe_mcp_err(exc: Exception, http_confined: bool) -> str:
    msg = f"{type(exc).__name__}: {exc}"
    return _ERR_PATH_RE.sub("<path>", msg)[:240] if http_confined else msg

HTTP_FORBIDDEN_ARGS = frozenset({
    "out_path", "out_dir", "out_png", "out_wav", "out_json", "csv_path", "kb_dir", "base_dir", "repo_dir", "markdown_file",
    "execute_local", "execute_ffmpeg", "execute_tts", "confirm_draftbox", "allow_live_tools", "allow_live", "online_links", "use_qmd",
    "verify_live", "verify_live_cite",
    "cover", "server_url", "model_path", "raw_typst", "allow_local_files", "spec", "custom_bib_index", "custom_index", "extra_paths",
})

_NONBLANK_STR_SCHEMA: Dict[str, Any] = {
    "type": "string",
    "minLength": 1,
    "pattern": r"\S",
}
_NARRATIVE_CHAPTERS_SCHEMA: Dict[str, Any] = {
    "type": "array",
    "items": {"type": "string"},
}
_NARRATIVE_SECRETS_SCHEMA: Dict[str, Any] = {
    "type": "array",
    "minItems": 1,
    "items": {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "title": {"type": "string"},
            "terms": {"type": "array", "items": dict(_NONBLANK_STR_SCHEMA), "minItems": 1},
            "known_by": {"type": "array", "items": dict(_NONBLANK_STR_SCHEMA)},
            "revealed_in_chapter": {"type": "integer"},
            "visibility": {"type": "string", "enum": list(NARRATIVE_SECRET_VISIBILITIES)},
        },
        "required": ["terms"],
        "additionalProperties": True,
    },
}
_NARRATIVE_RULE_CHANGES_SCHEMA: Dict[str, Any] = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "rule_id": {"type": "string"},
            "reason": {"type": "string"},
            "changed_at_chapter": {"type": "integer"},
            "superseded_terms": {"type": "array", "items": dict(_NONBLANK_STR_SCHEMA), "minItems": 1},
        },
        "required": ["superseded_terms"],
        "additionalProperties": True,
    },
}

_TOOL_SPECS: Tuple[Tuple[str, str, Dict[str, Any]], ...] = (
    ("wh_lint", "Run Harper + Vale (8 packs incl. ai-tells/Readability/Microsoft/RedHat) + AutoCorrect + rumdl + typos + Lychee links + SARIF/rdjsonl.", {"text": "string", "domain_id": "string", "use_oss": "boolean", "check_links": "boolean", "online_links": "boolean", "sarif": "boolean", "rdjsonl": "boolean", "strict_review": "boolean"}),
    ("wh_polish", "PUA-safe idempotent polisher (Harper+AutoCorrect+typos+rumdl), stylometric drift guard, voice DNA, span lock & CIPHER diff learner.", {"text": "string", "domain_id": "string", "mode": "string", "use_oss": "boolean", "learn_before": "string", "learn_after": "string", "span_edits": "array", "voice_samples": "array", "profile_name": "string", "before_text": "string", "after_text": "string"}),
    ("wh_audit", "Unified document audit (lint + Lychee links + provenance boundary + 5-state fact verify + OpenAlex/Crossref citation check + dynamic rubric + AIGC FP + SARIF/rdjsonl). See review_summary for coverage. A pass grants no publication approval.", {"text": "string", "domain_id": "string", "evidence_text": "string", "assignment_prompt": "string", "audience": "string", "locale": {"type": "string", "enum": list(SUPPORTED_LOCALES)}, "platform": "string", "exemplars": "array", "model_family": "string", "bib_text": "string", "verify_live_cite": "boolean", "check_links": "boolean", "sarif": "boolean", "rdjsonl": "boolean", "use_oss": "boolean", "strict_review": "boolean"}),
    ("wh_fact", "Fact & citation engine: verify, provenance, cite (BibTeX/DOI + opt-in live OpenAlex/Crossref retraction), load_retractions, bind, drift, disagreement.", {"action": "string", "text": "string", "evidence_text": "string", "assignment_prompt": "string", "bib_text": "string", "csv_path": "string", "verify_live": "boolean", "use_local_llm": "boolean", "base_dir": "string", "bindings": "array", "summaries": "array"}),
    ("wh_editorial", "You are the author. Use action=work with op=compose, title, brief, text (your draft), evidence?, domain_id?, edit? {before,after,decision}, trial? {quote from final text,question}. Continue with work, base and edit. A new brief or title travels with that edit. To keep the text, supply decision only. Optional edit.method {practice,exception}. render=true adds local EPUB and private redline after checks. Never send the private result. Other operations: action=work, op=start (brief, text?, evidence?), resume (optional character window from start to exclusive end), method (revision), sample (revision, quote, question), reply (revision, quote, source, reaction), revise (base, before, after, decision), restore (base, revision, decision). Pass work from the last private result. Use top-level arguments for action=work. HTTP strips generic spec. Only sample is for readers. Also editorial playbooks, de_spin, dfquad, hostile (+optional local LLM), eq_slop, prewrite, compare, dynamic_rubric & reader_check.", {"action": "string", "topic": "string", "text": "string", "domain_id": "string", "draft_a": "string", "draft_b": "string", "evidence_text": "string", "source_text": "string", "evidence_snippets": "array", "assignment_prompt": "string", "audience": "string", "locale": {"type": "string", "enum": list(SUPPORTED_LOCALES)}, "platform": "string", "feedback_doc_id": "string", "include_outline": "boolean", "exemplars": "array", "model_family": "string", "playbook": "string", "spec": "object", "op": "string", "work": "object", "title": "string", "brief": "string", "evidence": "string", "base": "string", "revision": "string", "window": {"type": "array", "items": {"type": "integer"}}, "edit": "object", "trial": "object", "method": "object", "decision": "string", "before": "string", "after": "string", "quote": "string", "start": "integer", "question": "string", "reaction": "string", "source": "string", "render": "boolean", "nodes": "array", "edges": "array", "iterations": "integer", "persona": "string", "use_local_llm": "boolean", "target_words": "integer", "perspectives": "integer", "recon_summary": "object"}),
    ("wh_narrative", "Narrative craft: golden3, lorebook, world_state, craft_facts, propagation_debts, char_card, ink, pov_firewall, arc_plan, Fountain<->FDX, revision_pages.", {"action": "string", "text": "string", "fdx_xml": "string", "chapters": _NARRATIVE_CHAPTERS_SCHEMA, "secrets": _NARRATIVE_SECRETS_SCHEMA, "rule_changes": _NARRATIVE_RULE_CHANGES_SCHEMA, "pov_character": "string", "current_chapter": "integer", "chapter_num": "integer", "before": "string", "after": "string", "color": "string"}),
    ("wh_capture", "Intake & capture: note, voice dictation, highlights, file (Weavon/MarkItDown/Defuddle), URL (wsc/crawl), recon, work_study, prewrite, everyday, recipes.", {"action": "string", "source": "string", "topic": "string", "text": "string", "kind": "string", "title": "string", "kb_dir": "string", "domain_id": "string", "assignment_prompt": "string", "evidence_text": "string", "evidence_snippets": "array", "target_words": "integer", "perspectives": "integer", "recon_summary": "object", "intent": "string", "audience": "string", "locale": {"type": "string", "enum": list(SUPPORTED_LOCALES)}, "platform": "string", "feedback_doc_id": "string", "include_outline": "boolean", "exemplars": "array", "allow_live": "boolean", "allow_live_tools": "boolean"}),
    ("wh_kb", "Living Obsidian KB: query (FTS5/qmd), ingest, reindex, lint, graph, expand, anchors, bundle, drift, sync_anchor_wheel.", {"action": "string", "query": "string", "kb_dir": "string", "title": "string", "content": "string", "text": "string", "anchors_markdown": "string", "rel_paths": "array"}),
    ("wh_publish", "Semantic & explicit publish: pdf, svg, docx, redline, epub, slides, wechat, screenplay, latex, markdown, loss_audit, card, views, storyboard, feeds, origin_proof, critic_diff, critic_apply.", {"format": "string", "text": "string", "revised_text": "string", "title": "string", "author": "string", "template": "string", "style": "string", "theme": "string", "variant": "string", "from_fmt": "string", "to_fmt": "string", "slide_fmt": "string", "bib_text": "string", "data_json": "string", "markdown_file": "string", "views": "array", "items": "array", "edits": "array", "use_weavon": "boolean", "accept": "boolean", "out_path": "string"}),
    ("wh_draftbox", "Human-gated Draftbox: wechat_clipboard (CF_HTML), gmail_draft, feishu_tsv, cf_pages_bundle, notebooklm_pack, substack_ghost_md.", {"title": "string", "text": "string", "target": "string", "out_dir": "string", "execute_local": "boolean"}),
    ("wh_gpu", "Local Vulkan GPU perplexity, loopback local_llm, read_aloud ear-proofing, Pareto ranker, GEPA evolution & ffmpeg AV timeline.", {"action": "string", "text": "string", "candidates": "array", "evidence_text": "string", "source_text": "string", "domain_id": "string", "rounds": "integer", "use_local_llm": "boolean", "execute_ffmpeg": "boolean", "execute_tts": "boolean"}),
    ("wh_admin", "Doctor (25 local engines + 8 bridges), module verify/enable/disable/swap, profiles, memories search/upsert, ecosystem, collab_status, telemetry, arch_audit & sanitize.", {"action": "string", "module_id": "string", "slot": "string", "provider": "string", "query": "string", "slug": "string", "title": "string", "content": "string", "doc_id": "string", "platform": "string", "metrics": "object", "comments": "array"}),
)


def _build_tools() -> List[Dict[str, Any]]:
    return [
        {
            "name": name,
            "description": desc,
            "inputSchema": {
                "type": "object",
                "properties": {k: (dict(v) if isinstance(v, Mapping) else {"type": v}) for k, v in props.items()},
                "additionalProperties": True,
            },
        }
        for name, desc, props in _TOOL_SPECS
    ]


class _UnknownToolError(KeyError):
    """Raised when tools/call names an unregistered MCP tool."""


def _dispatch_tool(name: str, args: Mapping[str, Any], svc: WriteHubService, *, http_confined: bool = False) -> Dict[str, Any]:
    a = {k: v for k, v in (args or {}).items() if not (http_confined and k in HTTP_FORBIDDEN_ARGS)}
    if name == "wh_lint":
        return svc.lint(a.get("text", ""), a.get("domain_id", "everyday_bilingual"), use_oss=coerce_bool(a.get("use_oss"), True), check_links=coerce_bool(a.get("check_links"), False), online_links=coerce_bool(a.get("online_links"), False) and not http_confined, sarif=coerce_bool(a.get("sarif"), False), rdjsonl=coerce_bool(a.get("rdjsonl"), False), strict_review=coerce_bool(a.get("strict_review"), False))
    if name == "wh_polish":
        if a.get("learn_before") and a.get("learn_after"):
            return svc.learn_diff(a["learn_before"], a["learn_after"], domain_id=a.get("domain_id", "general"), rationale=a.get("rationale", ""))
        if a.get("span_edits"):
            return svc.span_edits(a.get("text", ""), a["span_edits"], raise_on_conflict=coerce_bool(a.get("raise_on_conflict"), False))
        if a.get("voice_samples"):
            return svc.voice_dna(a["voice_samples"], profile_name=a.get("profile_name", "custom"), draft_text=a.get("text", ""))
        if a.get("before_text") and a.get("after_text"):
            return svc.revision_guard(a["before_text"], a["after_text"])
        return svc.polish(a.get("text", ""), a.get("domain_id", "everyday_bilingual"), mode=a.get("mode", "auto"), use_oss=coerce_bool(a.get("use_oss"), True))
    if name == "wh_audit":
        return svc.audit(a.get("text", ""), a.get("domain_id", "everyday_bilingual"), evidence_text=a.get("evidence_text", ""), assignment_prompt=a.get("assignment_prompt", ""), exemplars=a.get("exemplars") or (), model_family=a.get("model_family", ""), bib_text=a.get("bib_text", ""), custom_bib_index=a.get("custom_bib_index"), verify_live_cite=coerce_bool(a.get("verify_live_cite"), False), check_links=coerce_bool(a.get("check_links"), False), sarif=coerce_bool(a.get("sarif"), False), rdjsonl=coerce_bool(a.get("rdjsonl"), False), use_oss=coerce_bool(a.get("use_oss"), False), strict_review=coerce_bool(a.get("strict_review"), False), audience=a.get("audience", ""), locale=a.get("locale", ""), platform=a.get("platform", ""))
    if name == "wh_fact":
        act = str(a.pop("action", "verify")).strip().lower()
        if http_confined and act in ("bind", "drift", "load_retractions"):
            raise PermissionError("Filesystem fact operations are CLI/stdio MCP only.")
        if act == "load_retractions" and not str(a.get("csv_path") or "").strip():
            raise ValueError("csv_path is required for load_retractions.")
        return svc.fact(act, **a)
    if name == "wh_editorial":
        return svc.editorial(a.pop("action", "playbook"), **a)
    if name == "wh_narrative":
        return svc.narrative(a.pop("action", "golden3"), **a)
    if name == "wh_capture":
        act = str(a.get("action") or "").strip().lower()
        if act in ("recon", "work_study", "prewrite", "everyday", "recipes"):
            a.pop("action", None)
            if http_confined:
                a["allow_live"] = False
            elif "allow_live" in a:
                a["allow_live"] = coerce_bool(a["allow_live"], False)
            return svc.intake(act, **a)
        kind = str(a.get("kind", "auto")).strip().lower()
        if http_confined and kind in ("file", "auto"):
            kind = "note"
        kb_p = Path(a["kb_dir"]) if a.get("kb_dir") else None
        return svc.capture(a.get("source", ""), kb_dir=kb_p, kind=kind, title=a.get("title", ""), tags=a.get("tags") or (), source_url=a.get("source_url", ""), allow_live_tools=coerce_bool(a.get("allow_live_tools"), False) and not http_confined)
    if name == "wh_kb":
        act = str(a.pop("action", "query")).strip().lower()
        if http_confined and act == "drift":
            raise PermissionError("Repo drift scan is CLI/stdio MCP only.")
        return svc.kb(act, **a)
    if name == "wh_publish":
        fmt = str(a.pop("format", "typst_pdf")).strip().lower()
        if http_confined and fmt == "wenyan_publish":
            raise PermissionError("WeChat publish requires CLI/stdio confirmation.")
        return svc.publish(fmt, a.pop("text", ""), **a)
    if name == "wh_draftbox":
        return svc.draftbox(a.pop("title", "Draft"), a.pop("text", ""), **a)
    if name == "wh_gpu":
        return svc.gpu(a.pop("action", "perplexity"), **a)
    if name == "wh_admin":
        act = str(a.pop("action", "doctor") or "doctor").strip().lower()
        if http_confined and act in ("enable", "disable", "swap", "memory_upsert", "sanitize"):
            raise PermissionError("Module/slot/memory mutation and repo scan are CLI/stdio MCP only.")
        if act == "doctor":
            return svc.doctor(emit_receipt=not http_confined)
        if act == "verify":
            return verify_modules(emit_receipt=not http_confined)
        if act == "profiles":
            return {"ok": True, "profiles": list_profiles()}
        if act == "enable":
            return set_module_state(a["module_id"], enabled=True)
        if act == "disable":
            return set_module_state(a["module_id"], enabled=False)
        if act == "swap":
            return swap_slot_provider(a["slot"], a["provider"])
        if act == "arch_audit":
            return run_arch_audit(strict=coerce_bool(a.get("strict"), True))
        if act == "sanitize":
            return audit_repo_sanitization(asset_path().parent if asset_path().is_file() else asset_path(), strict=coerce_bool(a.get("strict"), True))
        if act == "memory_search" and svc.store:
            return {"ok": True, "memories": svc.store.search_memories(a.get("query", ""), limit=int(a.get("limit", 8)))}
        if act == "memory_upsert" and svc.store:
            for req_k in ("slug", "title", "content"):
                if not str(a.get(req_k) or "").strip():
                    raise ValueError(f"{req_k} is required for memory_upsert.")
            return svc.store.upsert_memory(str(a["slug"]), str(a["title"]), str(a["content"]), domain=a.get("domain", "general"), tags=a.get("tags") or ())
        if act == "diff_rules" and svc.store:
            return {"ok": True, "rules": svc.store.list_diff_rules(include_disabled=True)}
        if act == "ecosystem":
            return svc.doctor(check_live_http=not http_confined).get("ecosystem") or {}
        if act == "collab_status":
            return svc.collab_status()
        if act in ("telemetry_record", "telemetry_analyze"):
            return svc.telemetry("record" if act == "telemetry_record" else "analyze", **a)
        raise ValueError(f"Unknown admin action: {act}")
    raise _UnknownToolError(f"Unknown MCP tool: {name}")


_SUPPORTED_MCP_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


def handle_jsonrpc_request(req: Any, *, service: Optional[WriteHubService] = None, http_confined: bool = False) -> Dict[str, Any]:
    """Handle one MCP JSON-RPC 2.0 request (strict JSON-RPC 2.0 + MCP 2025-11-25 error/isError semantics)."""
    if not isinstance(req, Mapping):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request: top-level JSON must be an object."}}
    rid = req.get("id")
    if req.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32600, "message": "Invalid Request: jsonrpc must equal '2.0'."}}
    raw_method = req.get("method")
    if not isinstance(raw_method, str) or not raw_method.strip():
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32600, "message": "Invalid Request: method must be a non-empty string."}}
    method = raw_method
    raw_params = req.get("params")
    if raw_params is not None and not isinstance(raw_params, Mapping):
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "Invalid params: params must be an object."}}
    params = raw_params if isinstance(raw_params, Mapping) else {}
    svc = service if service is not None else WriteHubService(with_store=False)

    if method == "initialize":
        man = load_manifest()
        req_ver = str(params.get("protocolVersion") or "").strip()
        neg_ver = req_ver if req_ver in _SUPPORTED_MCP_VERSIONS else _SUPPORTED_MCP_VERSIONS[0]
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {
                "protocolVersion": neg_ver,
                "serverInfo": {"name": "write-hub", "version": str(man.get("version", __version__))},
                "capabilities": {"tools": {}, "resources": {}},
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "notifications/initialized" or method.startswith("notifications/"):
        return {"jsonrpc": "2.0", "id": rid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"tools": _build_tools()}}
    if method == "prompts/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"prompts": []}}
    if method == "resources/templates/list":
        return {"jsonrpc": "2.0", "id": rid, "result": {"resourceTemplates": []}}
    if method == "resources/list":
        return {
            "jsonrpc": "2.0",
            "id": rid,
            "result": {"resources": [{"uri": "ui://writehub/studio.html", "name": "WriteHub v9 Studio", "mimeType": "text/html;profile=mcp-app"}]},
        }
    if method == "resources/read":
        uri = str(params.get("uri") or "ui://writehub/studio.html")
        if uri != "ui://writehub/studio.html":
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32002, "message": f"Unknown resource URI: {uri}"}}
        pub = asset_path("public")
        html_p = pub / "index.html"
        txt = html_p.read_text(encoding="utf-8", errors="replace") if html_p.is_file() else "<h1>WriteHub Studio</h1>"
        css_p, pjs_p, ajs_p = pub / "styles.css", pub / "panels.js", pub / "app.js"
        if css_p.is_file():
            css_body = css_p.read_text(encoding="utf-8").replace("</style>", "<\\/style>")
            txt = txt.replace('<link rel="stylesheet" href="styles.css">', f"<style>\n{css_body}\n</style>")
        if pjs_p.is_file():
            pjs_body = pjs_p.read_text(encoding="utf-8").replace("</script>", "<\\/script>")
            txt = txt.replace('<script src="panels.js"></script>', f"<script>\n{pjs_body}\n</script>")
        if ajs_p.is_file():
            ajs_body = ajs_p.read_text(encoding="utf-8").replace("</script>", "<\\/script>")
            txt = txt.replace('<script src="app.js"></script>', f"<script>\n{ajs_body}\n</script>")
        return {"jsonrpc": "2.0", "id": rid, "result": {"contents": [{"uri": uri, "mimeType": "text/html;profile=mcp-app", "text": txt}]}}
    if method == "tools/call":
        raw_tname = params.get("name")
        if not isinstance(raw_tname, str) or not raw_tname.strip():
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "Invalid params: tools/call requires non-empty string 'name'."}}
        tname = raw_tname
        raw_targs = params.get("arguments")
        if raw_targs is not None and not isinstance(raw_targs, Mapping):
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "Invalid params: 'arguments' must be a JSON object."}}
        targs = raw_targs if isinstance(raw_targs, Mapping) else {}
        try:
            payload = _dispatch_tool(tname, targs, svc, http_confined=http_confined)
            is_err = isinstance(payload, Mapping) and payload.get("ok") is False
            result_obj: Dict[str, Any] = {
                "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
                "structuredContent": payload,
            }
            if is_err:
                result_obj["isError"] = True
            return {"jsonrpc": "2.0", "id": rid, "result": result_obj}
        except _UnknownToolError as exc:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": _safe_mcp_err(exc, http_confined)}}
        except (ValueError, TypeError, KeyError) as exc:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": _safe_mcp_err(exc, http_confined)}}
        except PermissionError as exc:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32000, "message": _safe_mcp_err(exc, http_confined)}}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": _safe_mcp_err(exc, http_confined)}}
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def run_mcp_stdio() -> int:
    """Serve newline-delimited JSON-RPC 2.0 MCP server over stdin/stdout."""
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    svc = WriteHubService(with_store=True)
    for line in sys.stdin:
        s = line.strip()
        if not s:
            continue
        try:
            req = json.loads(s)
        except ValueError as exc:
            err_resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            sys.stdout.write(json.dumps(err_resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue
        if not isinstance(req, Mapping):
            err_resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request: expected JSON object."}}
            sys.stdout.write(json.dumps(err_resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue
        resp = handle_jsonrpc_request(req, service=svc, http_confined=False)
        if req.get("id") is not None or "error" in resp:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


__all__ = ["HTTP_FORBIDDEN_ARGS", "handle_jsonrpc_request", "run_mcp_stdio"]
