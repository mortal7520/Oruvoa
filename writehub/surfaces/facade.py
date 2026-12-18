"""Thin stage aggregator (WriteHubService) coordinating L1 kernel, L2 connectors & L3 6 lifecycle stages via DI."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .. import __version__
from ..connectors.convert_oss import compile_ink
from ..connectors.ecosystem import probe_ecosystem, request_collab_status
from ..connectors.lint_oss import run_english_oss_lint, run_lychee_check
from ..connectors.local_gpu import build_av_timeline, call_local_llm, read_aloud_proof, score_gpu_perplexity
from ..connectors.registry import probe_engines
from ..kernel.contracts import coerce_bool, normalize_diagnostic
from ..kernel.doc import format_diagnostics_rdjsonl, format_diagnostics_sarif, parse_document
from ..kernel.manifest import is_module_enabled, verify_modules
from ..kernel.profiles import list_profiles, resolve_profile
from ..kernel.store import WriteHubStore
from ..stages.craft.cn_lint import audit_aigc_fp_risk, build_origin_proof_bundle, lint_cn_and_vertical
from ..stages.craft.cn_polish import learn_from_diff, polish_text
from ..stages.craft.dynamic_rubric import calibrate_dynamic_rubric
from ..stages.craft.editorial import (
    analyze_de_spin,
    audit_eq_slop,
    build_reader_check,
    compare_drafts_style_controlled,
    evaluate_dfquad,
    run_editorial_playbook,
    run_hostile_review,
)
from ..stages.craft.evolve_rewrite import pareto_rank_candidates, run_gepa_evolution
from ..stages.craft.work import author_work
from ..stages.craft.voice_span import (
    apply_criticmarkup,
    audit_revision_integrity,
    audit_voice_drift,
    build_criticmarkup_diff,
    detect_ai_edit_drift,
    extract_voice_dna,
    reconcile_span_edits,
)
from ..stages.intake.capture import capture_to_kb, clean_voice_dictation, parse_highlights
from ..stages.intake.prewrite import build_prewrite_plan
from ..stages.intake.recipes import compose_everyday_blueprint, get_recipe, list_recipes
from ..stages.intake.recon import extract_work_study_craft, run_task_recon
from ..stages.knowledge.evolution import sync_anchor_wheel_to_cipher
from ..stages.knowledge.kb import (
    build_closed_bundle,
    build_kb_graph,
    check_docs_drift,
    default_kb_dir,
    expand_human_anchors,
    expand_partials,
    ingest_note,
    lint_kb,
    query_kb,
    reindex_kb,
)
from ..stages.longform.manuscript import audit_manuscript
from ..stages.longform.narrative import (
    audit_golden_three,
    audit_narrative_craft_facts,
    build_revision_pages,
    build_rolling_arc_plan,
    check_pov_firewall,
    collect_propagation_debts,
    export_character_card_v3,
    extract_lorebook,
    fdx_to_fountain,
    fountain_to_fdx,
    verify_world_state,
)
from ..stages.publish.draftbox import prepare_draftbox
from ..stages.publish.pipeline import PUBLISH_FORMATS, SEMANTIC_FORMATS, publish_document
from ..stages.publish.telemetry import analyze_publish_telemetry, record_publish_telemetry
from ..stages.truth.cite_check import load_retraction_watch_csv, verify_bibliography
from ..stages.truth.fact_verify import audit_summary_disagreement, check_bound_prose_drift, compile_data_bound_prose, verify_claims
from ..stages.truth.provenance import audit_provenance_boundary, filter_evidence_only

INTAKE_ACTIONS = ("capture", "recon", "work_study", "prewrite", "everyday", "recipes")
FACT_ACTIONS = ("verify", "provenance", "cite", "load_retractions", "bind", "drift", "disagreement")
EDITORIAL_ACTIONS = ("work", "playbook", "de_spin", "dfquad", "hostile", "eq_slop", "prewrite", "compare", "dynamic_rubric", "reader_check")
NARRATIVE_ACTIONS = ("golden3", "lorebook", "world_state", "craft_facts", "propagation_debts", "char_card", "ink", "pov_firewall", "arc_plan", "fountain_to_fdx", "fdx_to_fountain", "revision_pages")
NARRATIVE_SECRET_VISIBILITIES = ("always", "detected", "exclude_when_detected", "never")
KB_ACTIONS = ("query", "ingest", "reindex", "lint", "graph", "expand", "anchors", "bundle", "drift", "sync_anchor_wheel")
GPU_ACTIONS = ("perplexity", "local_llm", "read_aloud", "pareto", "gepa", "av_timeline")
TELEMETRY_ACTIONS = ("record", "analyze")

_UNRUN_STATUSES = frozenset({"detached", "module_detached", "skipped", "skipped_no_prompt", "unavailable"})


def _check_ran(rep: Optional[Mapping[str, Any]], *, module_id: str = "") -> bool:
    if not isinstance(rep, Mapping):
        return False
    if module_id and not is_module_enabled(module_id):
        return False
    return str(rep.get("status") or "").strip().lower() not in _UNRUN_STATUSES


def _review_summary(
    checks: List[str], evidence_status: str, facts: Optional[Mapping[str, Any]],
    citations: Optional[Mapping[str, Any]], *, risk_checked: bool,
) -> Dict[str, Any]:
    """Report coverage separately from the legacy blocking decision."""
    facts = facts or {}
    citations = citations or {}
    counts = facts.get("counts") or {}
    semantic = bool(facts.get("needs_semantic_review") or facts.get("caveat_warnings"))
    if "fact_verify" not in checks:
        status = "detached" if evidence_status == "truth_detached" else "no_evidence"
    elif counts.get("CONTRADICTED"):
        status = "contradicted"
    elif (not counts.get("SUPPORTED") or counts.get("UNVERIFIED")
          or counts.get("PARTIALLY_SUPPORTED") or counts.get("ABSTAINED")):
        status = "insufficient_evidence"
    elif semantic:
        status = "needs_semantic_review"
    else:
        status = "matched_to_source"
    scope = "automated_checks" if checks or risk_checked else "no_checks"
    if checks == ["lint"] and not risk_checked:
        scope = "lint_only"
    return {
        "scope": scope,
        "aigc_risk_checked": risk_checked,
        "citations": citations.get("verification_status") or citations.get("status") or "not_checked",
        "facts": status,
        "needs_semantic_review": semantic,
        "reader_check": "self_check",
        "reader_feedback": "not_collected",
        "publication_authorized": False,
    }


def _is_seq_list(value: Any) -> bool:
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray))


def _require_int(value: Any, path: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{path} must be an integer.")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    raise ValueError(f"{path} must be an integer.")


def _validate_term_list(value: Any, path: str, *, require_non_empty: bool) -> List[str]:
    if not _is_seq_list(value) or (require_non_empty and not value):
        kind = "non-empty list" if require_non_empty else "list"
        raise ValueError(f"{path} must be a {kind} of strings.")
    out: List[str] = []
    for idx, item in enumerate(value):
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"{path}[{idx}] must be a non-empty string.")
        out.append(item)
    return out


def _validate_narrative_records(
    raw: Any,
    *,
    field: str,
    terms_key: str,
    chapter_key: str,
    str_keys: Sequence[str],
    require_non_empty: bool = False,
    allow_known_by: bool = False,
    enum_keys: Optional[Mapping[str, Sequence[str]]] = None,
) -> List[Mapping[str, Any]]:
    if not _is_seq_list(raw) or (require_non_empty and not raw):
        kind = "non-empty list" if require_non_empty else "list"
        raise ValueError(f"{field} must be a {kind} of objects.")
    records: List[Mapping[str, Any]] = []
    for idx, rec in enumerate(raw):
        prefix = f"{field}[{idx}]"
        if not isinstance(rec, Mapping):
            raise ValueError(f"{prefix} must be an object.")
        if not rec:
            raise ValueError(f"{prefix} must be a non-empty object.")
        if terms_key not in rec:
            raise ValueError(f"{prefix}.{terms_key} is required.")
        _validate_term_list(rec[terms_key], f"{prefix}.{terms_key}", require_non_empty=True)
        if allow_known_by and "known_by" in rec:
            _validate_term_list(rec["known_by"], f"{prefix}.known_by", require_non_empty=False)
        if chapter_key in rec:
            _require_int(rec[chapter_key], f"{prefix}.{chapter_key}")
        for sk in str_keys:
            if sk in rec and not isinstance(rec[sk], str):
                raise ValueError(f"{prefix}.{sk} must be a string.")
        if enum_keys:
            for ek, allowed in enum_keys.items():
                if ek in rec and rec[ek] not in allowed:
                    raise ValueError(f"{prefix}.{ek} must be one of: {', '.join(allowed)}.")
        records.append(rec)
    return records


def _validate_narrative_chapters(raw: Any) -> Sequence[str] | Mapping[str, str]:
    if isinstance(raw, Mapping):
        for k, v in raw.items():
            if not isinstance(k, str) or not isinstance(v, str):
                raise ValueError("chapters mapping must have string keys and values.")
        return raw
    if not _is_seq_list(raw):
        raise ValueError("chapters must be a list of strings.")
    for idx, ch in enumerate(raw):
        if not isinstance(ch, str):
            raise ValueError(f"chapters[{idx}] must be a string.")
    return raw


class WriteHubService:
    """Thin stage aggregator shared by CLI, HTTP (:5292), MCP, unified LSP & TUI."""

    def __init__(self, *, store: Optional[WriteHubStore] = None, with_store: bool = True) -> None:
        self.store_error: str = ""
        if store is not None:
            self.store: Optional[WriteHubStore] = store
        elif with_store and is_module_enabled("kernel.store"):
            try:
                self.store = WriteHubStore()
            except (sqlite3.Error, OSError) as exc:
                self.store = None
                self.store_error = f"{type(exc).__name__}: {exc}"
        else:
            self.store = None

    def lint(
        self,
        text: str,
        domain_id: str = "everyday_bilingual",
        *,
        use_oss: bool = True,
        check_links: bool = False,
        online_links: bool = False,
        sarif: bool = False,
        rdjsonl: bool = False,
        strict_review: bool = False,
        project_dir: Optional[Path] = None,
    ) -> Dict[str, Any]:
        ir = parse_document(text or "")
        prof = resolve_profile(domain_id)
        if not is_module_enabled("stages.craft"):
            out_det: Dict[str, Any] = {
                "ok": True,
                "status": "detached",
                "profile_id": prof["id"],
                "domain_id": domain_id,
                "passed": True,
                "strict_review": strict_review,
                "blocking_count": 0,
                "review_count": 0,
                "advisory_count": 0,
                "metrics": dict(ir.metrics),
                "oss_english": {"skipped": True},
                "findings": [],
                "diagnostics": [],
            }
            if sarif:
                out_det["sarif"] = format_diagnostics_sarif([], tool_version=__version__)
            if rdjsonl:
                out_det["rdjsonl"] = format_diagnostics_rdjsonl([])
            return out_det
        cn = lint_cn_and_vertical(text, domain_id, doc_ir=ir, project_dir=project_dir, strict_review=strict_review)
        findings = list(cn.get("findings") or ())
        oss_info: Dict[str, Any] = {"skipped": True}
        has_latin = int(ir.metrics.get("word_count") or 0) >= 3
        if use_oss:
            oss = run_english_oss_lint(
                text,
                use_harper=bool(has_latin and prof.get("use_harper")),
                use_vale=bool(has_latin and prof.get("use_vale")),
                use_autocorrect=True,
                use_rumdl=True,
                use_typos=has_latin,
                profile_id=prof["id"],
                project_dir=project_dir,
            )
            oss_info = {"status": oss["status"], "available": oss["available"], "cached": oss.get("cached", False), "engines": oss["engines"], "findings_count": oss["findings_count"]}
            findings.extend(oss.get("findings") or ())
        link_rep: Optional[Dict[str, Any]] = None
        if check_links:
            link_rep = run_lychee_check(text, offline=not online_links, base_dir=project_dir)
            findings.extend(link_rep.get("findings") or ())
        diagnostics = [normalize_diagnostic(f, default_stage="craft").to_dict() for f in findings]
        blocking = sum(1 for f in findings if f.get("severity") == "blocking")
        review = sum(1 for f in findings if f.get("severity") == "review_required")
        advisory = sum(1 for f in findings if f.get("severity") == "advisory")
        passed = (blocking == 0 and review == 0) if strict_review else (blocking == 0)
        cn_ran = is_module_enabled("stages.craft") and str(cn.get("status") or "").strip().lower() not in ("detached", "module_detached")
        oss_ran = bool(use_oss and oss_info.get("status") == "ok" and oss_info.get("available"))
        link_ran = bool(link_rep is not None and str(link_rep.get("status") or "").strip().lower() not in _UNRUN_STATUSES)
        lint_status = "ok" if (cn_ran or oss_ran or link_ran) else (
            "detached" if str(cn.get("status") or "").strip().lower() in ("detached", "module_detached") else "unavailable"
        )
        out: Dict[str, Any] = {
            "ok": True,
            "status": lint_status,
            "profile_id": prof["id"],
            "domain_id": domain_id,
            "passed": passed,
            "strict_review": strict_review,
            "blocking_count": blocking,
            "review_count": review,
            "advisory_count": advisory,
            "metrics": dict(ir.metrics),
            "oss_english": oss_info,
            "findings": findings,
            "diagnostics": diagnostics,
        }
        if link_rep is not None:
            out["link_check"] = {k: v for k, v in link_rep.items() if k != "findings"}
        if sarif:
            out["sarif"] = format_diagnostics_sarif(findings, tool_version=__version__)
        if rdjsonl:
            out["rdjsonl"] = format_diagnostics_rdjsonl(findings)
        return out

    def polish(self, text: str, domain_id: str = "everyday_bilingual", *, mode: str = "auto", use_oss: bool = True, project_dir: Optional[Path] = None) -> Dict[str, Any]:
        prof = resolve_profile(domain_id)
        eff_mode = prof.get("polish_mode", "balanced") if (not mode or mode == "auto") else mode
        res = polish_text(text, domain_id=domain_id, mode=eff_mode, use_oss=use_oss, project_dir=project_dir, store=self.store)
        res.setdefault("profile_id", prof["id"])
        res.setdefault("mode", eff_mode)
        return res

    def audit(
        self,
        text: str,
        domain_id: str = "everyday_bilingual",
        *,
        evidence_text: str = "",
        assignment_prompt: str = "",
        exemplars: Sequence[str] = (),
        model_family: str = "",
        bib_text: str = "",
        custom_bib_index: Optional[Sequence[Mapping[str, Any]]] = None,
        verify_live_cite: bool = False,
        check_links: bool = False,
        sarif: bool = False,
        rdjsonl: bool = False,
        use_oss: bool = False,
        strict_review: bool = False,
        project_dir: Optional[Path] = None,
        audience: str = "",
        locale: str = "",
        platform: str = "",
    ) -> Dict[str, Any]:
        ir = parse_document(text or "")
        lint_rep = self.lint(text, domain_id, use_oss=use_oss, check_links=check_links, sarif=sarif, rdjsonl=rdjsonl, strict_review=strict_review, project_dir=project_dir)
        prov_rep = (
            audit_provenance_boundary(text, assignment_prompt=assignment_prompt, evidence_text=evidence_text, domain_id=domain_id, doc_ir=ir)
            if (assignment_prompt or "").strip()
            else None
        )
        # Exemplars are strictly isolated and NEVER feed into evidence_text.
        grounded_ev = filter_evidence_only([evidence_text]) if (evidence_text or "").strip() else ""
        fact_rep = verify_claims(text, grounded_ev, store=self.store) if grounded_ev else None
        cite_rep = verify_bibliography(bib_text, custom_index=custom_bib_index, verify_live=verify_live_cite, store=self.store) if (bib_text or "").strip() else None
        prof = resolve_profile(domain_id)
        aigc_rep = audit_aigc_fp_risk(text, doc_ir=ir) if ("aigc_fp" in (prof.get("cn_gates") or ()) and is_module_enabled("stages.craft")) else None
        dyn_rep = calibrate_dynamic_rubric(text, exemplars=exemplars, domain_id=domain_id, model_family=model_family) if (exemplars or model_family) else None
        executed_checks: List[str] = []
        lint_external_engines: List[str] = []
        if _check_ran(lint_rep, module_id="stages.craft"):
            executed_checks.append("lint")
            oss_block = lint_rep.get("oss_english")
            if isinstance(oss_block, Mapping) and not oss_block.get("skipped"):
                for eng_name, eng_rep in (oss_block.get("engines") or {}).items():
                    eng_st = str(eng_rep.get("status") or "").strip().lower() if isinstance(eng_rep, Mapping) else ""
                    if isinstance(eng_rep, Mapping) and eng_rep.get("available") and eng_st not in _UNRUN_STATUSES and eng_st not in ("error", "timeout"):
                        lint_external_engines.append(str(eng_name))
            link_block = lint_rep.get("link_check")
            link_st = str(link_block.get("status") or "").strip().lower() if isinstance(link_block, Mapping) else ""
            if isinstance(link_block, Mapping) and link_block.get("available") and link_st not in _UNRUN_STATUSES and link_st not in ("error", "timeout"):
                lint_external_engines.append("lychee")
        if _check_ran(fact_rep, module_id="stages.truth"):
            executed_checks.append("fact_verify")
        if _check_ran(prov_rep, module_id="stages.truth"):
            executed_checks.append("provenance_boundary")
        cite_entries_count = int(cite_rep.get("entries_count") or 0) if isinstance(cite_rep, Mapping) else 0
        cite_status = str(cite_rep.get("status") or "").strip().lower() if isinstance(cite_rep, Mapping) else ""
        if _check_ran(cite_rep, module_id="stages.truth") and cite_status != "no_entries_parsed" and cite_entries_count > 0:
            executed_checks.append("cite_check")
        dyn_exemplar_count = int(dyn_rep.get("exemplar_count") or 0) if isinstance(dyn_rep, Mapping) else 0
        if _check_ran(dyn_rep, module_id="stages.craft") and dyn_exemplar_count > 0:
            executed_checks.append("dynamic_rubric")
        strict_ev = bool(prof.get("strict_evidence"))
        if grounded_ev:
            if "fact_verify" not in executed_checks:
                evidence_status = "truth_detached"
            else:
                total_claims = len(fact_rep.get("claims") or ())
                abstained = int((fact_rep.get("counts") or {}).get("ABSTAINED") or 0)
                if total_claims <= abstained:
                    evidence_status = "no_claims_checked"
                elif abstained > 0:
                    evidence_status = "partially_checked"
                elif fact_rep.get("passed") and fact_rep.get("needs_semantic_review"):
                    evidence_status = "needs_semantic_review"
                else:
                    evidence_status = "checked"
        elif strict_ev:
            evidence_status = "strict_profile_missing_evidence"
        else:
            evidence_status = "not_supplied"
        reader_check = build_reader_check(
            domain_id,
            text=ir.body_text or text,
            has_evidence=bool(grounded_ev),
            has_assignment_prompt=bool((assignment_prompt or "").strip()),
            has_exemplars=dyn_exemplar_count > 0,
            audience=audience,
            locale=locale,
            platform=platform,
            executed_checks=executed_checks,
            lint_external_engines=lint_external_engines,
        )

        # Aggregate diagnostics across ALL audit stages (lint, provenance, fact_verify, cite_check) for SARIF/rdjsonl & blocking_count.
        all_findings: List[Dict[str, Any]] = list(lint_rep.get("findings") or ())
        if prov_rep is not None:
            for pf in (prov_rep.get("findings") or ()):
                all_findings.append({
                    "engine": "provenance",
                    "rule": str(pf.get("code") or "provenance-violation"),
                    "severity": str(pf.get("severity") or "blocking"),
                    "line": int(pf.get("line") or 1),
                    "column": int(pf.get("column") or 1),
                    "message": str(pf.get("message") or "Provenance boundary violation."),
                })
        if fact_rep is not None:
            for cl in (fact_rep.get("claims") or ()):
                vd = str(cl.get("verdict") or "")
                if vd in ("CONTRADICTED", "UNVERIFIED", "PARTIALLY_SUPPORTED"):
                    sev = "blocking" if vd in ("CONTRADICTED", "UNVERIFIED") else "review_required"
                    all_findings.append({
                        "engine": "fact_verify",
                        "rule": f"fact-{vd.lower()}",
                        "severity": sev,
                        "line": int(cl.get("line") or 1),
                        "column": 1,
                        "message": f"[{vd}] {cl.get('claim', '')} — {cl.get('reason', '')}".strip(),
                    })
        if cite_rep is not None:
            for ent in (cite_rep.get("entries") or ()):
                vd = str(ent.get("verdict") or "")
                if vd not in ("verified", "unverified_offline"):
                    all_findings.append({
                        "engine": "cite_check",
                        "rule": f"cite-{vd}",
                        "severity": "blocking",
                        "line": 1,
                        "column": 1,
                        "message": f"[{vd}] {ent.get('doi') or ent.get('cite_key') or ''}: {ent.get('reason') or ''}".strip(),
                    })

        unified_diagnostics = [normalize_diagnostic(f, default_stage="audit").to_dict() for f in all_findings]
        total_blocking = sum(1 for f in all_findings if f.get("severity") == "blocking")
        passed = (
            bool(lint_rep["passed"])
            and (prov_rep is None or bool(prov_rep["passed"]))
            and (fact_rep is None or bool(fact_rep["passed"]))
            and (cite_rep is None or bool(cite_rep["passed"]))
        )
        if self.store is not None:
            self.store.record_audit_run(domain_id, passed, total_blocking, {"findings": len(all_findings)})
        out: Dict[str, Any] = {
            "ok": passed,
            "passed": passed,
            "domain_id": domain_id,
            "profile_id": prof["id"],
            "strict_evidence_profile": strict_ev,
            "evidence_status": evidence_status,
            "review_summary": _review_summary(
                executed_checks, evidence_status, fact_rep, cite_rep, risk_checked=_check_ran(aigc_rep),
            ),
            "executed_checks": executed_checks,
            "blocking_count": total_blocking,
            "diagnostics": unified_diagnostics,
            "lint": lint_rep,
            "provenance_boundary": prov_rep,
            "fact_verify": fact_rep,
            "cite_check": cite_rep,
            "dynamic_rubric": dyn_rep,
            "aigc_fp_risk": aigc_rep,
            "reader_check": reader_check,
        }
        if sarif:
            out["sarif"] = format_diagnostics_sarif(all_findings, tool_version=__version__)
        if rdjsonl:
            out["rdjsonl"] = format_diagnostics_rdjsonl(all_findings)
        return out

    def intake(self, action: str, **kw: Any) -> Dict[str, Any]:
        act = (action or "prewrite").strip().lower()
        if act == "capture":
            return self.capture(
                kw.get("source") or kw.get("text", ""),
                kb_dir=Path(kw["kb_dir"]) if kw.get("kb_dir") else None,
                kind=kw.get("kind", "auto"),
                title=kw.get("title", ""),
                tags=kw.get("tags") or (),
                source_url=kw.get("source_url", ""),
                allow_live_tools=coerce_bool(kw.get("allow_live_tools"), False),
            )
        if act == "recon":
            return run_task_recon(
                kw.get("topic") or kw.get("text", ""),
                domain_id=kw.get("domain_id", "everyday_bilingual"),
                exemplars=kw.get("exemplars", ()),
                allow_live=coerce_bool(kw.get("allow_live"), False),
                limit=int(kw.get("limit", 5)),
            )
        if act == "work_study":
            references = kw.get("exemplars", ())
            if isinstance(references, (list, tuple)) and not references:
                references = (kw.get("text", ""),)
            return extract_work_study_craft(references, domain_id=kw.get("domain_id", "everyday_bilingual"))
        if act == "prewrite":
            raw_fb_doc = kw.get("feedback_doc_id")
            if raw_fb_doc is not None and not isinstance(raw_fb_doc, str):
                raise ValueError("feedback_doc_id must be a string.")
            fb_doc_id = raw_fb_doc.strip() if isinstance(raw_fb_doc, str) else ""
            raw_plat = kw.get("platform", "")
            fb_platform = raw_plat.strip() if isinstance(raw_plat, str) else ""
            reader_feedback: Optional[Dict[str, Any]] = None
            if fb_doc_id and is_module_enabled("stages.intake"):
                if not fb_platform:
                    raise ValueError("feedback_doc_id requires an explicit non-blank platform.")
                reader_feedback = {
                    "doc_id": fb_doc_id,
                    "platform": fb_platform,
                    "records_count": 0,
                    "signal_counts": {},
                }
                if self.store is None or not is_module_enabled("kernel.store"):
                    reader_feedback["status"] = "store_disabled"
                elif not is_module_enabled("stages.publish"):
                    reader_feedback["status"] = "telemetry_detached"
                else:
                    tel = analyze_publish_telemetry(self.store, doc_id=fb_doc_id, platform=fb_platform)
                    reader_feedback["records_count"] = int(tel.get("records_count") or 0)
                    reader_feedback["signal_counts"] = {
                        str(item["signal"]): item.get("count")
                        for item in (tel.get("top_reader_frictions") or ())
                        if isinstance(item, Mapping) and item.get("signal")
                    }
            return build_prewrite_plan(
                kw.get("topic") or kw.get("text", ""),
                domain_id=kw.get("domain_id", "everyday_bilingual"),
                assignment_prompt=kw.get("assignment_prompt", ""),
                evidence_snippets=kw.get("evidence_snippets") or (),
                evidence_text=kw.get("evidence_text", ""),
                recon_summary=kw.get("recon_summary"),
                target_words=kw.get("target_words"),
                perspectives=int(kw.get("perspectives", 3)),
                audience=kw.get("audience", ""),
                locale=kw.get("locale", ""),
                platform=kw.get("platform", ""),
                reader_feedback=reader_feedback,
                include_outline=kw.get("include_outline", True),
            )
        if act == "everyday":
            return compose_everyday_blueprint(
                kw.get("intent", "reply"),
                audience=kw.get("audience", ""),
                tone=kw.get("tone", "direct"),
                facts=kw.get("facts") or (),
            )
        if act == "recipes":
            rid = str(kw.get("recipe_id") or "").strip()
            return {"ok": True, "recipe": get_recipe(rid)} if rid else {"ok": True, "recipes": list_recipes(kw.get("domain_id", ""))}
        raise ValueError(f"Unknown intake action: {action}")

    def fact(self, action: str, **kw: Any) -> Dict[str, Any]:
        act = (action or "verify").strip().lower()
        if not is_module_enabled("stages.truth"):
            return {"ok": True, "status": "module_detached", "module": "stages.truth"}
        if act == "verify":
            ev_txt = kw.get("evidence_text", "")
            kb_enabled = is_module_enabled("stages.knowledge")
            kb = Path(kw["kb_dir"]) if kw.get("kb_dir") else (default_kb_dir() if (kb_enabled and not str(ev_txt).strip()) else None)
            kb_fn = query_kb if kb_enabled else None
            report = verify_claims(kw.get("text", ""), ev_txt, kb_dir=kb, store=self.store, kb_query_fn=kb_fn, allow_kb=kb_enabled, scope_keywords=kw.get("scope_keywords") or (), use_local_llm=coerce_bool(kw.get("use_local_llm"), False))
            # Internal verifiers use ok for availability. Public gates report the decision.
            return {**report, "ok": report["passed"]}
        if act == "provenance":
            return audit_provenance_boundary(kw.get("text", ""), assignment_prompt=kw.get("assignment_prompt", ""), evidence_text=kw.get("evidence_text", ""), domain_id=kw.get("domain_id", "everyday_bilingual"))
        if act == "cite":
            return verify_bibliography(kw.get("bib_text") or kw.get("text", ""), custom_index=kw.get("custom_index"), verify_live=coerce_bool(kw.get("verify_live"), False), store=self.store)
        if act == "load_retractions":
            if self.store is None:
                return {"ok": False, "error": "Store disabled"}
            return load_retraction_watch_csv(Path(kw["csv_path"]), self.store)
        if act == "bind":
            return compile_data_bound_prose(kw.get("text", ""), base_dir=Path(kw["base_dir"]), strict=coerce_bool(kw.get("strict"), True))
        if act == "drift":
            return check_bound_prose_drift(kw.get("rendered_text", ""), kw.get("bindings") or (), base_dir=Path(kw["base_dir"]))
        if act == "disagreement":
            return audit_summary_disagreement(kw.get("source_text", ""), kw.get("summaries") or ())
        raise ValueError(f"Unknown fact action: {action}")

    def _verify_draft_evidence(self, draft_text: str, evidence_text: str) -> Dict[str, Any]:
        return verify_claims(draft_text, evidence_text, allow_kb=False, use_local_llm=False)

    def editorial(self, action: str, **kw: Any) -> Dict[str, Any]:
        if not is_module_enabled("stages.craft"):
            return {"ok": True, "status": "module_detached", "module": "stages.craft"}
        act = (action or "playbook").strip().lower()
        if act == "work":
            # HTTP deliberately strips the generic playbook spec. Accept
            # ordinary work arguments on all transports, keeping the private
            # CLI and stdio envelope compatible. Never forward request options
            # to a renderer or to an audit.
            if "spec" in kw and "op" in kw:
                raise ValueError("Use one author request per call.")
            spec = kw.get("spec", kw)
            result = author_work(spec)
            if spec["op"] not in ("compose", "sample"):
                return result
            if spec["op"] == "sample":
                # Inspect the whole version the reader would see, not today's
                # head or the excerpt alone. Never send private diagnostics.
                draft = next(v for v in spec["work"]["versions"] if v["id"] == spec["revision"])
            else:
                versions = result["work"]["versions"]
                draft = versions[-1]
            audit = self.audit(draft["text"], draft.get("domain_id") or "everyday_bilingual",
                               assignment_prompt=draft["brief"], evidence_text=draft["evidence"],
                               strict_review=True, use_oss=False)
            # A private draft can survive an inconclusive check. Its reading
            # copy and any excerpt must make the same decision about evidence.
            summary = audit.get("review_summary") or {}
            pending = bool(draft["evidence"].strip()) and (
                summary.get("facts") != "matched_to_source" or summary.get("needs_semantic_review")
            )
            blockers = [d for d in audit.get("diagnostics", ()) if d.get("severity") == "blocking"]
            only_unverified = bool(blockers) and len(blockers) == audit.get("blocking_count") and all(
                d.get("engine") == "fact_verify" and d.get("rule") == "fact-unverified" for d in blockers
            )
            if (pending and summary.get("facts") != "contradicted"
                    and (only_unverified or (audit.get("passed") is True and not blockers))):
                release = "needs_review"
            elif audit.get("passed") is not True or blockers or summary.get("facts") == "contradicted":
                release = "blocked"
            else:
                release = "local_draft_only"
            if spec["op"] == "sample":
                if release != "local_draft_only":
                    return {"ok": False, "release": release}
                return result
            result["review"] = {k: audit.get(k) for k in (
                "passed", "evidence_status", "blocking_count", "diagnostics", "review_summary")}
            result["release"] = release
            result["ok"] = release == "local_draft_only"
            result["review"]["passed"] = result["ok"]
            if pending:
                result["review"]["evidence_status"] = summary.get("facts") or "insufficient_evidence"
            if not result["ok"]:
                for key in ("sample", "epub_base64", "docx_base64"):
                    result.pop(key, None)
                return result
            if spec.get("render") is True:
                opts = dict(title=result["title"], author="AI", use_weavon=False)
                result["epub_base64"] = self.publish("epub3", draft["text"], **opts)["epub_base64"]
                if len(versions) > 1:
                    result["docx_base64"] = self.publish(
                        "redline", versions[-2]["text"], revised_text=draft["text"], **opts)["docx_base64"]
            return result
        if act == "playbook":
            return run_editorial_playbook(kw.get("text", ""), kw.get("playbook", "amazon_prfaq"), spec=kw.get("spec"))
        if act == "de_spin":
            return analyze_de_spin(kw.get("text", ""))
        if act == "dfquad":
            nodes = kw.get("nodes") or ()
            if not nodes:
                raise ValueError("dfquad requires non-empty nodes.")
            return evaluate_dfquad(nodes, kw.get("edges") or (), iterations=int(kw.get("iterations", 8)))
        if act == "hostile":
            return run_hostile_review(kw.get("text", ""), persona=kw.get("persona", "reviewer2"), use_local_llm=coerce_bool(kw.get("use_local_llm"), False))
        if act == "eq_slop":
            return audit_eq_slop(kw.get("text", ""))
        if act == "prewrite":
            return self.intake("prewrite", **kw)
        if act == "compare":
            draft_a = kw["draft_a"] if ("draft_a" in kw and kw["draft_a"] is not None) else kw.get("text", "")
            dom = kw.get("domain_id") or "everyday_bilingual"
            return compare_drafts_style_controlled(
                draft_a,
                kw.get("draft_b", ""),
                evidence_text=kw.get("evidence_text", ""),
                source_text=kw.get("source_text", ""),
                lint_fn=lambda t: self.lint(t, dom, use_oss=False),
                verify_fn=self._verify_draft_evidence,
            )
        if act == "dynamic_rubric":
            return calibrate_dynamic_rubric(kw.get("text", ""), exemplars=kw.get("exemplars") or (), domain_id=kw.get("domain_id", "everyday_bilingual"), model_family=kw.get("model_family", ""))
        if act == "reader_check":
            return build_reader_check(
                kw.get("domain_id", "everyday_bilingual"),
                text=kw.get("text", ""),
                has_evidence=bool(kw.get("evidence_text") or kw.get("evidence_snippets")),
                has_assignment_prompt=bool(kw.get("assignment_prompt")),
                has_exemplars=bool(kw.get("exemplars")),
                audience=kw.get("audience", ""),
                locale=kw.get("locale", ""),
                platform=kw.get("platform", ""),
            )
        raise ValueError(f"Unknown editorial action: {action}")

    def narrative(self, action: str, **kw: Any) -> Dict[str, Any]:
        if not is_module_enabled("stages.longform"):
            return {"ok": True, "status": "module_detached", "module": "stages.longform"}
        act = (action or "golden3").strip().lower()
        if act == "golden3":
            return audit_golden_three(kw.get("chapters") or (), platform=kw.get("platform", "qidian"))
        if act == "lorebook":
            return extract_lorebook(kw.get("chapters") or ())
        if act == "world_state":
            return verify_world_state(kw.get("chapters") or ())
        if act == "craft_facts":
            return audit_narrative_craft_facts(kw.get("chapters") or ())
        if act == "propagation_debts":
            chapters = _validate_narrative_chapters(kw["chapters"] if "chapters" in kw else ())
            rule_changes = _validate_narrative_records(
                kw["rule_changes"] if "rule_changes" in kw else (),
                field="rule_changes",
                terms_key="superseded_terms",
                chapter_key="changed_at_chapter",
                str_keys=("reason", "rule_id"),
                require_non_empty=False,
            )
            return collect_propagation_debts(chapters, rule_changes)
        if act == "char_card":
            return export_character_card_v3(kw.get("name", "Character"), description=kw.get("description", ""), personality=kw.get("personality", ""), scenario=kw.get("scenario", ""), lorebook_entries=kw.get("lorebook_entries") or (), tags=kw.get("tags") or ())
        if act == "ink":
            return compile_ink(kw.get("text", ""), out_json=Path(kw["out_json"]) if kw.get("out_json") else None)
        if act == "pov_firewall":
            secrets = _validate_narrative_records(
                kw.get("secrets"),
                field="secrets",
                terms_key="terms",
                chapter_key="revealed_in_chapter",
                str_keys=("id", "title", "visibility"),
                require_non_empty=True,
                allow_known_by=True,
                enum_keys={"visibility": NARRATIVE_SECRET_VISIBILITIES},
            )
            if "pov_character" in kw:
                pov_character = kw["pov_character"]
                if not isinstance(pov_character, str):
                    raise ValueError("pov_character must be a string.")
            else:
                pov_character = ""
            chapter_num = _require_int(kw["chapter_num"], "chapter_num") if "chapter_num" in kw else 1
            return check_pov_firewall(kw.get("text", ""), pov_character=pov_character, chapter_num=chapter_num, secrets=secrets)
        if act == "arc_plan":
            ch = kw.get("current_chapter") if kw.get("current_chapter") is not None else kw.get("chapter_num", 1)
            return build_rolling_arc_plan(int(ch), arc_length=int(kw.get("arc_length", 12)), active_threads=kw.get("active_threads") or ())
        if act == "fountain_to_fdx":
            return fountain_to_fdx(kw.get("text", ""), title=kw.get("title", "Untitled Script"), out_path=Path(kw["out_path"]) if kw.get("out_path") else None)
        if act == "fdx_to_fountain":
            return fdx_to_fountain(str(kw.get("fdx_xml") or kw.get("text") or ""))
        if act == "revision_pages":
            return build_revision_pages(kw.get("before", ""), kw.get("after", ""), color=kw.get("color", "Blue"))
        raise ValueError(f"Unknown narrative action: {action}")

    def publish(self, fmt: str, text: str, **kw: Any) -> Dict[str, Any]:
        def _origin(txt: str, **okw: Any) -> Dict[str, Any]:
            trail = self.store.get_trail(okw.get("doc_id", "doc")) if self.store else ()
            out_p = Path(okw["out_path"]) if okw.get("out_path") else None
            return build_origin_proof_bundle(okw.get("doc_id", "doc"), txt, trail_events=okw.get("trail_events") or trail, snapshots=okw.get("snapshots") or (), source_notes=okw.get("source_notes") or (), out_zip=out_p)

        return publish_document(fmt, text, origin_proof_fn=_origin, critic_diff_fn=build_criticmarkup_diff, critic_apply_fn=apply_criticmarkup, **kw)

    def voice_dna(self, samples: Sequence[str] | str, *, profile_name: str = "custom", draft_text: str = "") -> Dict[str, Any]:
        dna = extract_voice_dna(samples, profile_name=profile_name)
        return {"ok": True, "reference": dna, "audit": audit_voice_drift(draft_text, dna)} if draft_text.strip() else dna

    def span_edits(self, source_text: str, edits: Sequence[Mapping[str, Any]], *, raise_on_conflict: bool = True, doc_id: str = "doc") -> Dict[str, Any]:
        res = reconcile_span_edits(source_text, edits, raise_on_conflict=raise_on_conflict)
        if res.get("passed") and self.store is not None:
            self.store.append_trail_event(doc_id, "span_edit", char_delta=len(res.get("text", "")) - len(source_text or ""))
        return res

    def revision_guard(self, before_text: str, after_text: str, *, max_bloat_ratio: float = 1.35) -> Dict[str, Any]:
        rep = audit_revision_integrity(before_text, after_text, max_bloat_ratio=max_bloat_ratio)
        rep["stylometric_drift"] = detect_ai_edit_drift(before_text, after_text)
        return rep

    def capture(self, source: str, *, kb_dir: Optional[Path] = None, kind: str = "auto", title: str = "", tags: Sequence[str] = (), source_url: str = "", allow_live_tools: bool = False) -> Dict[str, Any]:
        ing_fn = ingest_note if is_module_enabled("stages.knowledge") else None
        return capture_to_kb(source, kb_dir or default_kb_dir(), kind=kind, title=title, tags=tags, source_url=source_url, allow_live_tools=allow_live_tools, store=self.store, ingest_fn=ing_fn)

    def kb(self, action: str, **kw: Any) -> Dict[str, Any]:
        if not is_module_enabled("stages.knowledge"):
            return {"ok": False, "status": "module_detached", "module": "stages.knowledge", "error": "stages.knowledge is detached"}
        kb_d = Path(kw["kb_dir"]) if kw.get("kb_dir") else default_kb_dir()
        act = (action or "query").strip().lower()
        if act == "query":
            return query_kb(kb_d, kw.get("query", ""), limit=int(kw.get("limit", 6)), store=self.store, use_qmd=coerce_bool(kw.get("use_qmd"), False))
        if act == "ingest":
            return ingest_note(kb_d, title=kw.get("title", "Note"), content=kw.get("content", ""), source_url=kw.get("source_url", ""), tags=kw.get("tags") or (), store=self.store)
        if act == "reindex":
            return reindex_kb(kb_d, self.store) if self.store is not None else {"ok": False, "error": "Store disabled"}
        if act == "lint":
            return lint_kb(kb_d)
        if act == "graph":
            return build_kb_graph(kb_d, stale_days=int(kw.get("stale_days", 90)))
        if act == "expand":
            return expand_partials(kw.get("text", ""), kb_d)
        if act == "anchors":
            return expand_human_anchors(kw.get("anchors_markdown", ""), kb_d, store=self.store)
        if act == "bundle":
            return build_closed_bundle(kb_d, kw.get("rel_paths") or ())
        if act == "drift":
            return check_docs_drift(Path(kw.get("repo_dir") or kb_d), glossary_pairs=kw.get("glossary_pairs") or ())
        if act == "sync_anchor_wheel":
            paths = [Path(p) for p in (kw.get("extra_paths") or ()) if p]
            return sync_anchor_wheel_to_cipher(self.store, extra_paths=paths, domain_id=kw.get("domain_id", "general"))
        raise ValueError(f"Unknown kb action: {action}")

    def draftbox(self, title: str, text: str, **kw: Any) -> Dict[str, Any]:
        return prepare_draftbox(title, text, target=kw.get("target", "wechat_clipboard"), out_dir=Path(kw["out_dir"]) if kw.get("out_dir") else None, recipient=kw.get("recipient", ""), subject=kw.get("subject", ""), wechat_theme=kw.get("wechat_theme", "default"), tags=kw.get("tags") or (), execute_local=coerce_bool(kw.get("execute_local"), False))

    def telemetry(self, action: str, **kw: Any) -> Dict[str, Any]:
        act = (action or "analyze").strip().lower()
        if act == "record":
            return record_publish_telemetry(self.store, str(kw.get("doc_id") or "doc"), str(kw.get("platform") or "web"), kw.get("metrics") or {}, comments=kw.get("comments") or ())
        if act == "analyze":
            return analyze_publish_telemetry(self.store, doc_id=str(kw.get("doc_id") or ""), platform=str(kw.get("platform") or ""), limit=int(kw.get("limit", 50)))
        raise ValueError(f"Unknown telemetry action: {action}")

    def gpu(self, action: str, **kw: Any) -> Dict[str, Any]:
        act = (action or "perplexity").strip().lower()
        if not is_module_enabled("connectors.local_gpu") and act not in ("pareto", "gepa"):
            return {"ok": True, "status": "module_detached", "module": "connectors.local_gpu"}
        if act == "perplexity":
            return score_gpu_perplexity(kw.get("text", ""), server_url=kw.get("server_url", ""), model_path=kw.get("model_path", ""))
        if act == "local_llm":
            return call_local_llm(kw.get("text", ""), system=kw.get("system", "You are a precise technical editor."), server_url=kw.get("server_url", ""), model=kw.get("model", "local"))
        if act == "read_aloud":
            return read_aloud_proof(kw.get("text", ""), out_wav=Path(kw["out_wav"]) if kw.get("out_wav") else None, execute_tts=coerce_bool(kw.get("execute_tts"), False))
        if act == "pareto":
            dom = kw.get("domain_id", "everyday_bilingual")
            return pareto_rank_candidates(
                kw.get("candidates") or (),
                evidence_text=kw.get("evidence_text", ""),
                reference_voice=kw.get("reference_voice", ""),
                source_text=kw.get("source_text", ""),
                lint_fn=lambda t: self.lint(t, dom, use_oss=False),
                verify_fn=self._verify_draft_evidence,
            )
        if act == "gepa":
            dom = kw.get("domain_id", "everyday_bilingual")
            return run_gepa_evolution(
                kw.get("text", ""),
                evidence_text=kw.get("evidence_text", ""),
                reference_voice=kw.get("reference_voice", ""),
                lint_fn=lambda t: self.lint(t, dom, use_oss=False),
                verify_fn=self._verify_draft_evidence,
                rounds=int(kw.get("rounds", 2)),
                use_local_llm=coerce_bool(kw.get("use_local_llm"), False),
            )
        if act == "av_timeline":
            return build_av_timeline(kw.get("text", ""), title=kw.get("title", "Segment"), out_dir=Path(kw["out_dir"]) if kw.get("out_dir") else None, execute_ffmpeg=coerce_bool(kw.get("execute_ffmpeg"), False))
        raise ValueError(f"Unknown gpu action: {action}")

    def manuscript_audit(self, root_dir: Path, domain_id: str = "technical_doc", *, max_files: Optional[int] = None) -> Dict[str, Any]:
        return audit_manuscript(root_dir, domain_id=domain_id, lint_fn=lambda txt, dom: self.lint(txt, dom, use_oss=False), max_files=max_files)

    def bench(self, iterations: int = 60, *, include_oss: bool = False) -> Dict[str, Any]:
        """Measure local core lint latency (cold/warm/unseen-batch) plus optional OSS subprocess timing."""
        sample = "# Latency Report\n\nRoot cause was bucket contention at 12,000 QPS. Moving hot keys cut P99 from 48ms to 2.4ms.\n"
        n = max(1, int(iterations))
        # Cold uncached pass (unique text)
        t_cold0 = time.perf_counter()
        self.lint(f"{sample}\nRun {t_cold0}.", "tech_security_report", use_oss=False)
        cold_ms = (time.perf_counter() - t_cold0) * 1000.0
        # Warm cached iterations
        t0 = time.perf_counter()
        for _ in range(n):
            self.lint(sample, "tech_security_report", use_oss=False)
        warm_total = (time.perf_counter() - t0) * 1000.0
        warm_ms = warm_total / n
        # Unseen batch iterations
        t_b0 = time.perf_counter()
        bn = min(n, 25)
        for i in range(bn):
            self.lint(f"{sample}\nBatch item {i} measured {10 + i}ms.", "tech_security_report", use_oss=False)
        batch_ms = ((time.perf_counter() - t_b0) * 1000.0) / bn

        timings_scope: Dict[str, str] = {
            "cold_ms": "single unseen short doc, core lint (use_oss=False)",
            "ms_per_doc": f"warm repeated short doc mean over {n} iterations, core lint (use_oss=False)",
            "batch_unseen_ms_per_doc": f"unseen short doc batch mean over {bn} docs, core lint (use_oss=False)",
        }
        out: Dict[str, Any] = {
            "ok": True,
            "passed": warm_ms < 10.0,
            "measurement_scope": "core_lint_and_oss_subprocesses" if include_oss else "core_lint_only",
            "timings_scope": timings_scope,
            "iterations": n,
            "cold_ms": round(cold_ms, 4),
            "ms_per_doc": round(warm_ms, 4),
            "batch_unseen_ms_per_doc": round(batch_ms, 4),
            "total_ms": round(warm_total, 2),
        }
        if include_oss:
            t_o0 = time.perf_counter()
            self.lint(sample, "tech_security_report", use_oss=True)
            t_o1 = time.perf_counter()
            self.lint(sample, "tech_security_report", use_oss=True)
            t_o2 = time.perf_counter()
            out["oss_parallel_cold_ms"] = round((t_o1 - t_o0) * 1000.0, 2)
            out["oss_cached_warm_ms"] = round((t_o2 - t_o1) * 1000.0, 3)
            timings_scope["oss_parallel_cold_ms"] = "single short doc cold pass with OSS lint subprocesses (use_oss=True)"
            timings_scope["oss_cached_warm_ms"] = "single short doc warm cached pass with OSS lint (use_oss=True)"
        return out

    def doctor(self, *, check_live_http: bool = False, emit_receipt: bool = True) -> Dict[str, Any]:
        mods = verify_modules(emit_receipt=emit_receipt)
        oss = probe_engines()
        eco = probe_ecosystem(check_live_http=check_live_http)
        return {"ok": mods["passed"], "version": __version__, "modules": mods, "oss_engines": oss, "ecosystem": eco, "profiles_count": len(list_profiles())}

    def collab_status(self) -> Dict[str, Any]:
        return request_collab_status()

    def learn_diff(self, before: str, after: str, *, domain_id: str = "general", rationale: str = "", doc_id: str = "doc") -> Dict[str, Any]:
        res = learn_from_diff(before, after, domain_id=domain_id, rationale=rationale, store=self.store)
        if self.store is not None:
            self.store.append_trail_event(doc_id, "human_diff_learn", char_delta=len(after or "") - len(before or ""), meta={"domain": domain_id})
        return res


__all__ = [
    "EDITORIAL_ACTIONS",
    "FACT_ACTIONS",
    "GPU_ACTIONS",
    "INTAKE_ACTIONS",
    "KB_ACTIONS",
    "NARRATIVE_ACTIONS",
    "NARRATIVE_SECRET_VISIBILITIES",
    "PUBLISH_FORMATS",
    "SEMANTIC_FORMATS",
    "TELEMETRY_ACTIONS",
    "WriteHubService",
    "clean_voice_dictation",
    "parse_highlights",
]
