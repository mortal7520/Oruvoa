"""WriteHub v9.1 CLI: orthogonal writing verbs + CI/hook/LSP operational entrypoints."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Optional, Sequence

from .. import __version__
from ..connectors.convert_oss import spawn_tinymist_lsp
from ..connectors.lint_oss import spawn_harper_ls
from ..kernel.arch_audit import run_arch_audit
from ..kernel.manifest import repo_root, set_module_state, swap_slot_provider, verify_modules
from ..kernel.profiles import SUPPORTED_LOCALES
from ..kernel.sanitize import audit_repo_sanitization
from .facade import (
    EDITORIAL_ACTIONS,
    FACT_ACTIONS,
    GPU_ACTIONS,
    INTAKE_ACTIONS,
    KB_ACTIONS,
    NARRATIVE_ACTIONS,
    PUBLISH_FORMATS,
    TELEMETRY_ACTIONS,
    WriteHubService,
)
from .hooks import build_hud, emit_hook_cli
from .http_server import serve_http
from .lsp_server import run_unified_lsp
from .mcp_server import run_mcp_stdio
from .tui import run_tui


def _load_json_arg(raw: str) -> Any:
    s = (raw or "").strip()
    if not s:
        return None
    p = Path(s)
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8-sig"))
    return json.loads(s)


def _read_text(text_arg: Optional[str], file_arg: Optional[str]) -> str:
    if file_arg:
        return Path(file_arg).read_text(encoding="utf-8-sig")
    if text_arg is not None:
        return text_arg
    if not sys.stdin.isatty():
        return sys.stdin.read()
    return ""


def _read_or_text(raw: Optional[str]) -> str:
    """If raw is a path to an existing local file, read its UTF-8 text; otherwise treat it as inline text."""
    s = raw or ""
    if not s or "\n" in s or len(s) > 260:
        return s
    try:
        p = Path(s)
        if p.is_file():
            return p.read_text(encoding="utf-8-sig")
    except OSError:
        pass
    return s


def _emit(payload: Any, as_json: bool = True) -> None:
    if as_json or isinstance(payload, (dict, list)):
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(str(payload))


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="wh", description=f"WriteHub v{__version__} thin writing orchestrator.")
    ap.add_argument("--version", action="version", version=f"write-hub {__version__}")
    sub = ap.add_subparsers(dest="cmd")

    def _add_io(p: argparse.ArgumentParser) -> None:
        p.add_argument("--text", default=None)
        p.add_argument("--file", "-f", default=None)
        p.add_argument("--domain", "-d", default="everyday_bilingual")
        p.add_argument("--json", action="store_true", default=True)

    p = sub.add_parser("lint"); _add_io(p); p.add_argument("--no-oss", action="store_true"); p.add_argument("--links", action="store_true"); p.add_argument("--online-links", action="store_true"); p.add_argument("--sarif", action="store_true"); p.add_argument("--rdjsonl", action="store_true"); p.add_argument("--strict-review", action="store_true"); p.add_argument("--project-dir", default="")
    p = sub.add_parser("polish"); _add_io(p); p.add_argument("--mode", default="auto"); p.add_argument("--no-oss", action="store_true"); p.add_argument("--project-dir", default="")
    p = sub.add_parser("audit"); _add_io(p); p.add_argument("--evidence", default=""); p.add_argument("--prompt", default=""); p.add_argument("--audience", default=""); p.add_argument("--locale", choices=list(SUPPORTED_LOCALES), default=None); p.add_argument("--platform", default=""); p.add_argument("--exemplar", action="append", default=[]); p.add_argument("--model-family", default=""); p.add_argument("--bib", default=""); p.add_argument("--oss", action="store_true"); p.add_argument("--links", action="store_true"); p.add_argument("--live-cite", action="store_true"); p.add_argument("--sarif", action="store_true"); p.add_argument("--rdjsonl", action="store_true"); p.add_argument("--strict-review", action="store_true"); p.add_argument("--project-dir", default="")
    p = sub.add_parser("intake"); p.add_argument("action", choices=list(INTAKE_ACTIONS)); _add_io(p); p.add_argument("--topic", default=""); p.add_argument("--intent", default="reply"); p.add_argument("--audience", default=""); p.add_argument("--locale", choices=list(SUPPORTED_LOCALES), default=None); p.add_argument("--platform", default=""); p.add_argument("--feedback-doc-id", default=""); p.add_argument("--recipe-id", default=""); p.add_argument("--evidence", default=""); p.add_argument("--prompt", default=""); p.add_argument("--exemplar", action="append", default=[]); p.add_argument("--live", action="store_true"); p.add_argument("--target-words", type=int, default=None)
    p = sub.add_parser("fact"); p.add_argument("action", choices=list(FACT_ACTIONS)); _add_io(p); p.add_argument("--evidence", default=""); p.add_argument("--prompt", default=""); p.add_argument("--base-dir", default="."); p.add_argument("--live-cite", action="store_true"); p.add_argument("--local-llm", action="store_true"); p.add_argument("--csv-path", default=""); p.add_argument("--bindings", default=""); p.add_argument("--summaries", default="")
    p = sub.add_parser("editorial"); p.add_argument("action", choices=list(EDITORIAL_ACTIONS)); _add_io(p); p.add_argument("--topic", default=""); p.add_argument("--playbook", default="amazon_prfaq"); p.add_argument("--persona", default="reviewer2"); p.add_argument("--target-words", type=int, default=None); p.add_argument("--draft-b", default=""); p.add_argument("--evidence", default=""); p.add_argument("--source-text", default=None); p.add_argument("--prompt", default=""); p.add_argument("--audience", default=""); p.add_argument("--locale", choices=list(SUPPORTED_LOCALES), default=None); p.add_argument("--platform", default=""); p.add_argument("--feedback-doc-id", default=""); p.add_argument("--exemplar", action="append", default=[]); p.add_argument("--model-family", default=""); p.add_argument("--nodes", default=""); p.add_argument("--edges", default=""); p.add_argument("--iterations", type=int, default=8); p.add_argument("--local-llm", action="store_true")
    p = sub.add_parser("narrative"); p.add_argument("action", choices=list(NARRATIVE_ACTIONS)); _add_io(p); p.add_argument("--platform", default="qidian"); p.add_argument("--chapter", type=int, default=1); p.add_argument("--name", default="Character"); p.add_argument("--pov", default=""); p.add_argument("--before", default=""); p.add_argument("--secrets", default=""); p.add_argument("--rule-changes", default="")
    p = sub.add_parser("capture"); p.add_argument("source"); p.add_argument("--kind", default="auto"); p.add_argument("--title", default=""); p.add_argument("--kb-dir", default=""); p.add_argument("--live", action="store_true"); p.add_argument("--json", action="store_true", default=True)
    p = sub.add_parser("kb"); p.add_argument("action", choices=list(KB_ACTIONS)); p.add_argument("--query", default=""); p.add_argument("--title", default=""); p.add_argument("--text", default=""); p.add_argument("--file", "-f", default=None); p.add_argument("--kb-dir", default=""); p.add_argument("--repo-dir", default=""); p.add_argument("--rel-path", action="append", default=[]); p.add_argument("--use-qmd", action="store_true"); p.add_argument("--stale-days", type=int, default=90); p.add_argument("--json", action="store_true", default=True)
    p = sub.add_parser("publish"); p.add_argument("format", choices=list(PUBLISH_FORMATS)); _add_io(p); p.add_argument("--title", default="Document"); p.add_argument("--out", default=""); p.add_argument("--out-png", default=""); p.add_argument("--markdown-file", default=""); p.add_argument("--theme", default="default"); p.add_argument("--template", default=""); p.add_argument("--style", default="memo"); p.add_argument("--variant", default="zh-TW"); p.add_argument("--revised", default=None); p.add_argument("--bib", default=""); p.add_argument("--bib-style", default="gb-7714-2015-numeric"); p.add_argument("--data-json", default=""); p.add_argument("--from-fmt", default=""); p.add_argument("--to-fmt", default=""); p.add_argument("--slide-fmt", default="html"); p.add_argument("--use-weavon", action="store_true"); p.add_argument("--confirm-draftbox", action="store_true"); p.add_argument("--reject", action="store_true")
    p = sub.add_parser("draftbox"); p.add_argument("target"); _add_io(p); p.add_argument("--title", default="Draft"); p.add_argument("--out-dir", default=""); p.add_argument("--execute-local", action="store_true")
    p = sub.add_parser("telemetry"); p.add_argument("action", choices=list(TELEMETRY_ACTIONS)); p.add_argument("--doc-id", default="doc"); p.add_argument("--platform", default="web"); p.add_argument("--metrics", default="{}"); p.add_argument("--comments", default="[]"); p.add_argument("--json", action="store_true", default=True)
    p = sub.add_parser("gpu"); p.add_argument("action", choices=list(GPU_ACTIONS)); _add_io(p); p.add_argument("--out-dir", default=""); p.add_argument("--out-wav", default=""); p.add_argument("--candidates", default=""); p.add_argument("--evidence", default=""); p.add_argument("--source-text", default=None); p.add_argument("--rounds", type=int, default=2); p.add_argument("--local-llm", action="store_true"); p.add_argument("--execute-ffmpeg", action="store_true"); p.add_argument("--execute-tts", action="store_true")

    pm = sub.add_parser("module")
    pm.add_argument("action", choices=["list", "verify", "enable", "disable", "swap", "doctor"])
    pm.add_argument("target", nargs="?", default="")
    pm.add_argument("value", nargs="?", default="")
    pm.add_argument("--json", action="store_true", default=True)

    pd = sub.add_parser("doctor"); pd.add_argument("--live", action="store_true"); pd.add_argument("--json", action="store_true", default=True)

    ps = sub.add_parser("serve"); ps.add_argument("--host", default="127.0.0.1"); ps.add_argument("--port", type=int, default=5292)
    sub.add_parser("mcp")
    sub.add_parser("tui")
    pl = sub.add_parser("lsp"); pl.add_argument("--engine", choices=["unified", "writehub", "harper", "tinymist"], default="unified")
    sub.add_parser("hud")
    ph = sub.add_parser("hook"); ph.add_argument("event", choices=["session-start", "post-tool-use", "stop"])

    pa = sub.add_parser("arch-audit"); pa.add_argument("path", nargs="?", default=""); pa.add_argument("--strict", action="store_true"); pa.add_argument("--json", action="store_true", default=True)
    pz = sub.add_parser("sanitize"); pz.add_argument("path", nargs="?", default="."); pz.add_argument("--strict", action="store_true"); pz.add_argument("--json", action="store_true", default=True)
    pe = sub.add_parser("eval"); pe.add_argument("--strict", action="store_true"); pe.add_argument("--json", action="store_true", default=True)
    pb = sub.add_parser("bench"); pb.add_argument("--iterations", type=int, default=60); pb.add_argument("--oss", action="store_true"); pb.add_argument("--json", action="store_true", default=True)
    pmn = sub.add_parser("manuscript"); pmn.add_argument("path", nargs="?", default="."); pmn.add_argument("--domain", "-d", default="technical_doc"); pmn.add_argument("--max-files", type=int, default=None); pmn.add_argument("--json", action="store_true", default=True)
    return ap


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = _build_parser()
    a = ap.parse_args(list(argv) if argv is not None else None)
    if not a.cmd:
        ap.print_help()
        return 0

    if a.cmd == "serve":
        return serve_http(a.host, a.port)
    if a.cmd == "mcp":
        return run_mcp_stdio()
    if a.cmd == "tui":
        return run_tui()
    if a.cmd == "lsp":
        if a.engine == "tinymist":
            return spawn_tinymist_lsp()
        if a.engine == "harper":
            return spawn_harper_ls()
        return run_unified_lsp()
    if a.cmd == "hud":
        print(build_hud())
        return 0
    if a.cmd == "hook":
        return emit_hook_cli(a.event)
    if a.cmd in ("arch-audit", "sanitize", "eval"):
        try:
            if a.cmd == "arch-audit":
                res = run_arch_audit(Path(a.path) if a.path else repo_root(), strict=a.strict)
            elif a.cmd == "sanitize":
                res = audit_repo_sanitization(Path(a.path), strict=a.strict)
            else:
                from evals.run_evals import run_all_evals
                res = run_all_evals(strict=a.strict)
            _emit(res); return 0 if res.get("passed") else 1
        except (OSError, ValueError, KeyError, PermissionError, TypeError, AttributeError, ImportError) as exc:
            _emit({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            return 1

    svc = WriteHubService(with_store=a.cmd not in ("bench", "manuscript"))
    try:
        return _dispatch_cli(a, svc)
    except (OSError, ValueError, KeyError, PermissionError, TypeError, AttributeError, sqlite3.Error) as exc:
        _emit({"ok": False, "error": f"{type(exc).__name__}: {exc}"})
        return 1


def _dispatch_cli(a: argparse.Namespace, svc: WriteHubService) -> int:
    if a.cmd == "bench":
        res = svc.bench(a.iterations, include_oss=a.oss); _emit(res); return 0 if res["passed"] else 1
    if a.cmd == "manuscript":
        res = svc.manuscript_audit(Path(a.path), a.domain, max_files=a.max_files); _emit(res); return 0 if res["passed"] else 1
    if a.cmd == "doctor":
        res = svc.doctor(check_live_http=a.live); _emit(res); return 0 if res["ok"] else 1
    if a.cmd == "module":
        if a.action == "list":
            res = verify_modules(emit_receipt=False)
            _emit({"ok": res["passed"], "version": res["version"], "modules": [{"id": m["id"], "status": m["status"]} for m in res["modules"]], "slots": {k: v["provider"] for k, v in res["slots"].items()}})
            return 0
        if a.action == "verify":
            res = verify_modules(); _emit(res); return 0 if res["passed"] else 1
        if a.action == "doctor":
            res = svc.doctor(); _emit(res); return 0 if res["ok"] else 1
        if a.action == "enable":
            _emit(set_module_state(a.target, enabled=True)); return 0
        if a.action == "disable":
            _emit(set_module_state(a.target, enabled=False)); return 0
        if a.action == "swap":
            _emit(swap_slot_provider(a.target, a.value)); return 0
    if a.cmd == "lint":
        pdir = Path(a.project_dir) if a.project_dir else None
        res = svc.lint(_read_text(a.text, a.file), a.domain, use_oss=not a.no_oss, check_links=a.links, online_links=a.online_links, sarif=a.sarif, rdjsonl=a.rdjsonl, strict_review=a.strict_review, project_dir=pdir)
        _emit(res["sarif"] if a.sarif else (res["rdjsonl"] if a.rdjsonl else res), as_json=not a.rdjsonl); return 0 if res["passed"] else 1
    if a.cmd == "polish":
        pdir = Path(a.project_dir) if a.project_dir else None
        res = svc.polish(_read_text(a.text, a.file), a.domain, mode=a.mode, use_oss=not a.no_oss, project_dir=pdir); _emit(res); return 0 if res["ok"] else 1
    if a.cmd == "audit":
        pdir = Path(a.project_dir) if a.project_dir else None
        res = svc.audit(_read_text(a.text, a.file), a.domain, evidence_text=_read_or_text(a.evidence), assignment_prompt=_read_or_text(a.prompt), exemplars=[_read_or_text(x) for x in a.exemplar], model_family=a.model_family, bib_text=_read_or_text(a.bib), verify_live_cite=a.live_cite, check_links=a.links, sarif=a.sarif, rdjsonl=a.rdjsonl, use_oss=a.oss, strict_review=a.strict_review, project_dir=pdir, audience=a.audience, locale=a.locale or "", platform=a.platform)
        _emit(res["sarif"] if a.sarif else (res["rdjsonl"] if a.rdjsonl else res), as_json=not a.rdjsonl); return 0 if res["passed"] else 1
    if a.cmd == "intake":
        txt = _read_text(a.text, a.file) if (a.text or a.file) else ""
        res = svc.intake(a.action, topic=a.topic or txt, text=txt, source=txt or a.topic, domain_id=a.domain, intent=a.intent, audience=a.audience, locale=a.locale or "", platform=a.platform, feedback_doc_id=a.feedback_doc_id, recipe_id=a.recipe_id, evidence_text=_read_or_text(a.evidence), assignment_prompt=_read_or_text(a.prompt), exemplars=[_read_or_text(x) for x in a.exemplar], allow_live=a.live, allow_live_tools=a.live, target_words=a.target_words)
        _emit(res); return 0 if res.get("ok") else 1
    if a.cmd == "fact":
        if a.action == "load_retractions":
            if not a.csv_path:
                _emit({"ok": False, "error": "--csv-path is required for load_retractions"}); return 1
            res = svc.fact(a.action, csv_path=a.csv_path)
            _emit(res); return 0 if res.get("ok") else 1
        txt = _read_text(a.text, a.file)
        bindings = _load_json_arg(a.bindings) if a.bindings else ()
        summaries = _load_json_arg(a.summaries) if a.summaries else ()
        res = svc.fact(a.action, text=txt, bib_text=txt, source_text=txt, rendered_text=txt, evidence_text=_read_or_text(a.evidence), assignment_prompt=_read_or_text(a.prompt), domain_id=a.domain, base_dir=a.base_dir, verify_live=a.live_cite, use_local_llm=a.local_llm, csv_path=a.csv_path, bindings=bindings, summaries=summaries)
        _emit(res); return 0 if res.get("passed", res.get("ok")) else 1
    if a.cmd == "editorial":
        txt = "" if ((a.action in ("dfquad", "reader_check") or (a.action == "prewrite" and a.topic)) and a.text is None and not a.file) else _read_text(a.text, a.file)
        nodes = _load_json_arg(a.nodes) if a.nodes else ()
        edges = _load_json_arg(a.edges) if a.edges else ()
        res = svc.editorial(a.action, topic=a.topic or txt, text=txt, draft_a=txt, draft_b=_read_or_text(a.draft_b), evidence_text=_read_or_text(a.evidence), source_text=_read_or_text(a.source_text), assignment_prompt=_read_or_text(a.prompt), domain_id=a.domain, audience=a.audience, locale=a.locale or "", platform=a.platform, feedback_doc_id=a.feedback_doc_id, exemplars=[_read_or_text(x) for x in a.exemplar], model_family=a.model_family, playbook=a.playbook, persona=a.persona, nodes=nodes, edges=edges, iterations=a.iterations, target_words=a.target_words, use_local_llm=a.local_llm)
        _emit(res); return 0 if res.get("passed", res.get("ok")) else 1
    if a.cmd == "narrative":
        txt = "" if (a.action in ("arc_plan", "char_card") and a.text is None and not a.file) else _read_text(a.text, a.file)
        chs = [c.strip() for c in txt.split("\n---\n") if c.strip()]
        rchanges = _load_json_arg(a.rule_changes) if a.rule_changes else ()
        secrets = _load_json_arg(a.secrets) if a.secrets else ()
        res = svc.narrative(a.action, text=txt, fdx_xml=txt, chapters=chs, secrets=secrets, rule_changes=rchanges, platform=a.platform, current_chapter=a.chapter, chapter_num=a.chapter, pov_character=a.pov, before=_read_or_text(a.before), after=txt, name=a.name, description=txt)
        _emit(res); return 0 if res.get("passed", res.get("ok")) else 1
    if a.cmd == "capture":
        res = svc.capture(a.source, kb_dir=Path(a.kb_dir) if a.kb_dir else None, kind=a.kind, title=a.title, allow_live_tools=a.live); _emit(res); return 0 if res.get("ok") else 1
    if a.cmd == "kb":
        txt = _read_text(a.text or None, a.file) if (a.file or a.text) else ""
        res = svc.kb(a.action, kb_dir=a.kb_dir or None, repo_dir=a.repo_dir or None, query=a.query, title=a.title, content=txt, text=txt, anchors_markdown=txt, rel_paths=a.rel_path, use_qmd=a.use_qmd, stale_days=a.stale_days)
        _emit(res); return 0 if res.get("passed", res.get("ok", True)) else 1
    if a.cmd == "publish":
        tpl = a.template or (a.theme if (a.format in ("pdf", "svg") or a.format.startswith("typst")) and a.theme != "default" else "default")
        pub_kw = {
            "title": a.title, "out_path": a.out or None, "out_png": a.out_png or None,
            "markdown_file": a.markdown_file or a.file or "",
            "theme": a.theme, "template": tpl, "style": a.style, "variant": a.variant,
            "revised_text": _read_or_text(a.revised) if a.revised is not None else None,
            "bib_text": _read_or_text(a.bib), "bib_style": a.bib_style,
            "data_json": _read_or_text(a.data_json), "slide_fmt": a.slide_fmt,
            "use_weavon": a.use_weavon, "confirm_draftbox": a.confirm_draftbox, "accept": not a.reject,
        }
        if a.from_fmt:
            pub_kw["from_fmt"] = a.from_fmt
        if a.to_fmt:
            pub_kw["to_fmt"] = a.to_fmt
        pub_txt = "" if (a.format == "wenyan_publish" and a.text is None and not a.file) else _read_text(a.text, a.file)
        res = svc.publish(a.format, pub_txt, **pub_kw)
        _emit(res); return 0 if res.get("ok") else 1
    if a.cmd == "draftbox":
        res = svc.draftbox(a.title, _read_text(a.text, a.file), target=a.target, out_dir=a.out_dir or None, execute_local=a.execute_local); _emit(res); return 0 if res.get("ok") else 1
    if a.cmd == "telemetry":
        res = svc.telemetry(a.action, doc_id=a.doc_id, platform=a.platform, metrics=_load_json_arg(a.metrics) or {}, comments=_load_json_arg(a.comments) or [])
        _emit(res); return 0 if res.get("ok") else 1
    if a.cmd == "gpu":
        txt = "" if (a.action == "pareto" and a.candidates and a.text is None and not a.file) else _read_text(a.text, a.file)
        cands = _load_json_arg(a.candidates) if a.candidates else ([c for c in txt.split("\n---\n") if c.strip()] if a.action == "pareto" else ())
        source_txt = (
            _read_or_text(a.source_text)
            if a.source_text is not None
            else (txt if (a.action == "pareto" and a.candidates and (a.text is not None or a.file)) else "")
        )
        res = svc.gpu(a.action, text=txt, domain_id=a.domain, candidates=cands, evidence_text=_read_or_text(a.evidence), source_text=source_txt, rounds=a.rounds, use_local_llm=a.local_llm, out_dir=a.out_dir or None, out_wav=a.out_wav or None, execute_ffmpeg=a.execute_ffmpeg, execute_tts=a.execute_tts)
        _emit(res); return 0 if res.get("ok") else 1
    return 0


__all__ = ["main"]
