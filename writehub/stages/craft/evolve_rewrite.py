"""Evidence-gated Pareto candidate ranker & iterative GEPA reflective rewrite loop (when loopback local LLM is available)."""

from __future__ import annotations

import graphlib
import math
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from ...connectors.local_gpu import call_local_llm
from ...kernel.doc import parse_document
from ...kernel.manifest import is_module_enabled
from .editorial import (
    _extract_bare_values,
    audit_eq_slop,
    check_source_invariants,
    evaluate_draft_evidence,
    is_empty_draft,
)


def _dominates(a: Mapping[str, float], b: Mapping[str, float], axes: Sequence[str]) -> bool:
    return all(a[k] >= b[k] for k in axes) and any(a[k] > b[k] for k in axes)


def _sanitize_supplied_scores(raw_scores: Any) -> Dict[str, float]:
    if not isinstance(raw_scores, Mapping):
        return {}
    out: Dict[str, float] = {}
    for k, v in raw_scores.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        try:
            fv = float(v)
        except (OverflowError, ValueError, TypeError):
            continue
        if math.isfinite(fv):
            out[str(k)] = fv
    return out


def pareto_rank_candidates(
    candidates: Sequence[Mapping[str, Any] | str],
    *,
    evidence_text: str = "",
    reference_voice: str = "",
    source_text: str = "",
    lint_fn: Optional[Callable[[str], Dict[str, Any]]] = None,
    verify_fn: Optional[Callable[[str, str], Mapping[str, Any]]] = None,
) -> Dict[str, Any]:
    """Evidence- & invariant-gated Pareto ranker with genuine caller axes only and conservative abstention."""
    if not is_module_enabled("stages.craft"):
        return {
            "ok": True,
            "status": "detached",
            "selection_status": "module_detached",
            "recommended_index": None,
            "recommended_label": None,
            "pareto_frontier_indices": [],
            "candidates": [],
        }
    if not candidates:
        raise ValueError("Provide at least 1 candidate to rank.")

    ev = evidence_text or ""
    has_evidence = bool(ev.strip())
    has_numeric_ev = bool(has_evidence and _extract_bare_values(ev))
    src_ir = parse_document(source_text) if (source_text or "").strip() else None
    ref_ir = parse_document(reference_voice) if (reference_voice or "").strip() else None
    ref_sl = float(ref_ir.metrics.get("sentence_mean") or 0.0) if ref_ir is not None else None

    evaluated: List[Dict[str, Any]] = []
    for idx, item in enumerate(candidates):
        if isinstance(item, Mapping):
            label = str(item.get("label") or f"cand_{idx}")
            text = str(item.get("text") or "")
            supplied_scores = _sanitize_supplied_scores(item.get("scores"))
        else:
            label, text, supplied_scores = f"cand_{idx}", str(item), {}

        ir = parse_document(text)
        empty = is_empty_draft(text, ir)
        invariants_ok, invariant_issues = check_source_invariants(text, src_ir)
        allow_masked_protected = bool(src_ir is not None and invariants_ok)

        blocking = 0
        review_count = 0
        advisory_count = 0
        lint_checked = False
        if lint_fn is not None:
            lint_checked = True
            lres = lint_fn(text)
            blocking = int(lres.get("blocking_count", 0))
            review_count = int(lres.get("review_count", 0))
            advisory_count = int(lres.get("advisory_count", 0))

        ev_diag = evaluate_draft_evidence(
            text,
            evidence_text=ev,
            verify_fn=verify_fn,
            doc_ir=ir,
            allow_masked_protected=allow_masked_protected,
            source_ir=src_ir,
        )

        slop = audit_eq_slop(text)
        lines = [ln.strip() for ln in ir.masked_raw[ir.body_start :].splitlines() if ln.strip()]
        md_ratio = round(sum(1 for ln in lines if re.match(r"^(?:[-*#]|\d+\.)\s+", ln)) / max(1, len(lines)), 3)
        diagnostics: Dict[str, Any] = {
            "chars": len(text),
            "sentence_mean": float(ir.metrics.get("sentence_mean") or 0.0),
            "sentence_cv": float(ir.metrics.get("sentence_cv") or 0.0),
            "slop_flags_count": int(slop.get("findings_count", 0)),
            "markdown_density": md_ratio,
            "blocking_count": blocking,
            "review_count": review_count,
            "advisory_count": advisory_count,
            "lint_checked": lint_checked,
        }
        if ref_sl is not None:
            diagnostics["reference_sentence_mean"] = ref_sl

        failure_reasons: List[str] = []
        if empty:
            failure_reasons.append("empty_draft")
        if not invariants_ok:
            failure_reasons.extend(invariant_issues)
        if blocking > 0:
            failure_reasons.append(f"lint_blocking:{blocking}")
        if has_evidence and not ev_diag["eligible"]:
            failure_reasons.append(f"evidence_{ev_diag['status']}")

        hard_failed = empty or (not invariants_ok) or (blocking > 0) or bool(ev_diag["hard_failed"])
        if has_evidence:
            gate_passed = (not empty) and invariants_ok and (blocking == 0) and bool(ev_diag["eligible"])
        else:
            gate_passed = (not empty) and invariants_ok and (blocking == 0)

        evaluated.append({
            "index": idx,
            "label": label,
            "text": text,
            "preview": text.strip()[:140],
            "is_empty": empty,
            "invariants_preserved": invariants_ok,
            "invariant_issues": invariant_issues,
            "gate_passed": gate_passed,
            "hard_failed": hard_failed,
            "failure_reasons": failure_reasons,
            "blocking_count": blocking,
            "review_count": review_count,
            "evidence_verified": ev_diag["verified"],
            "evidence_status": ev_diag["status"],
            "exact_evidence_match": ev_diag["exact_evidence_match"],
            "verdict_counts": ev_diag["verdict_counts"],
            "claims": ev_diag["claims"],
            "caveat_warnings": ev_diag["caveat_warnings"],
            "disqualifying_reasons": ev_diag["disqualifying_reasons"],
            "evidence": ev_diag,
            "diagnostics": diagnostics,
            "scores": supplied_scores,
            "pareto_optimal": gate_passed,
            "dominated_by": [],
        })

    scored_fp_cands = [e for e in evaluated if "fact_preservation" in e["scores"]]
    legacy_scored_numeric_diag = bool(
        verify_fn is None
        and has_numeric_ev
        and len(evaluated) >= 2
        and len(scored_fp_cands) >= 2
    )
    max_fp = max((e["scores"]["fact_preservation"] for e in scored_fp_cands), default=0.0)
    if legacy_scored_numeric_diag:
        for e in evaluated:
            if (
                not e["is_empty"]
                and e["invariants_preserved"]
                and e["blocking_count"] == 0
                and bool(e["evidence"].get("exact_unmasked_match"))
                and (src_ir is None or e["text"].replace("\r\n", "\n").replace("\r", "\n") == src_ir.raw_text)
                and "fact_preservation" in e["scores"]
            ):
                e["gate_passed"] = True
                e["pareto_optimal"] = True
                e["failure_reasons"] = [r for r in e["failure_reasons"] if not r.startswith("evidence_")]

    pool = [e for e in evaluated if e["gate_passed"]]
    all_failed = len(pool) == 0

    common_axes: List[str] = []
    if len(pool) >= 2 and all(bool(e["scores"]) for e in pool):
        shared = set(pool[0]["scores"].keys())
        for e in pool[1:]:
            shared &= set(e["scores"].keys())
        common_axes = sorted(shared)

    pareto_applied = False
    has_cycle = False
    if all_failed:
        for e in evaluated:
            e["pareto_optimal"] = False
        frontier: List[Dict[str, Any]] = []
    else:
        for e in evaluated:
            if e not in pool:
                e["pareto_optimal"] = False
        if len(pool) >= 2 and common_axes and any(len({e["scores"][k] for e in pool}) > 1 for k in common_axes):
            pareto_applied = True
            for a in pool:
                for b in pool:
                    if a["index"] != b["index"] and _dominates(b["scores"], a["scores"], common_axes):
                        a["pareto_optimal"] = False
                        a["dominated_by"].append(b["index"])
            wins: Dict[int, set[int]] = {e["index"]: set() for e in pool}
            for i, a in enumerate(pool):
                for b in pool[i + 1 :]:
                    a_votes = sum(1 for k in common_axes if a["scores"][k] > b["scores"][k])
                    b_votes = sum(1 for k in common_axes if b["scores"][k] > a["scores"][k])
                    if a_votes > b_votes:
                        wins[a["index"]].add(b["index"])
                    elif b_votes > a_votes:
                        wins[b["index"]].add(a["index"])
            try:
                graphlib.TopologicalSorter(wins).prepare()
            except graphlib.CycleError:
                has_cycle = True
        frontier = [e for e in pool if e["pareto_optimal"]]

    recommended_index: Optional[int] = None
    recommended_label: Optional[str] = None
    if not has_evidence:
        selection_status = "all_candidates_failed_gate" if all_failed else "abstained_missing_evidence"
    elif all_failed:
        if any(e["evidence_status"] == "truth_detached" for e in evaluated):
            selection_status = "abstained_truth_detached"
        elif all(not e["hard_failed"] for e in evaluated):
            selection_status = "abstained_unverified"
        else:
            selection_status = "all_candidates_failed_gate"
    elif len(frontier) == 1 and not has_cycle:
        best = frontier[0]
        if best["evidence_verified"]:
            recommended_index = best["index"]
            recommended_label = best["label"]
            selection_status = "selected"
        elif (
            legacy_scored_numeric_diag
            and bool(best["evidence"].get("exact_unmasked_match"))
            and (src_ir is None or best["text"].replace("\r\n", "\n").replace("\r", "\n") == src_ir.raw_text)
            and "fact_preservation" in best["scores"]
            and best["scores"]["fact_preservation"] >= max_fp
        ):
            recommended_index = best["index"]
            recommended_label = best["label"]
            selection_status = "unverified_scored_numeric_diagnostic"
        else:
            selection_status = "abstained_unverified" if verify_fn is None else "abstained_semantic_review_required"
    elif has_cycle:
        selection_status = "abstained_pairwise_cycle"
    else:
        selection_status = "abstained_multiple_viable"

    return {
        "ok": True,
        "fcp_gating_applied": bool(lint_fn is not None or has_evidence or src_ir is not None),
        "pareto_applied": pareto_applied,
        "pareto_axes": common_axes if pareto_applied else [],
        "selection_status": selection_status,
        "all_candidates_failed_gate": all_failed,
        "pairwise_cycle_detected": has_cycle,
        "recommended_index": recommended_index,
        "recommended_label": recommended_label,
        "pareto_frontier_indices": [e["index"] for e in frontier],
        "candidates": evaluated,
    }


def run_gepa_evolution(
    draft_text: str,
    *,
    evidence_text: str = "",
    reference_voice: str = "",
    lint_fn: Optional[Callable[[str], Dict[str, Any]]] = None,
    verify_fn: Optional[Callable[[str, str], Mapping[str, Any]]] = None,
    rounds: int = 2,
    use_local_llm: bool = False,
) -> Dict[str, Any]:
    """Iterative GEPA reflective evolution loop: generate critique-guided rewrites via loopback LLM and preserve original when uncertain."""
    if not is_module_enabled("stages.craft"):
        return {"ok": True, "status": "detached", "mode": "detached", "best_text": draft_text}
    pool: List[Dict[str, Any]] = [{"label": "orig", "text": draft_text}]
    llm_rounds_completed = 0
    if use_local_llm and (draft_text or "").strip():
        cur = draft_text
        for r_idx in range(1, max(1, min(10, int(rounds))) + 1):
            diag_summary = ""
            if lint_fn is not None:
                lres = lint_fn(cur)
                msgs = [str(f.get("message") or "") for f in (lres.get("findings") or ())[:12]]
                if msgs:
                    diag_summary = "Fix these concrete issues without altering any verified numbers or author voice:\n- " + "\n- ".join(msgs)
            prompt = (
                f"{diag_summary or 'Tighten prose clarity while keeping every number, caveat, and personal voice intact.'}\n\n"
                f"Evidence anchors (preserve strictly):\n{evidence_text}\n\nDraft:\n{cur}\n\nReturn ONLY the revised draft."
            )
            resp = call_local_llm(
                prompt,
                system="Precise surgical editor preserving author voice and numeric fidelity.",
                preserve_whitespace=True,
            )
            raw_content = resp.get("content") if resp.get("ok") else None
            if raw_content is None or not str(raw_content).strip():
                break
            cur = str(raw_content)
            pool.append({"label": f"gepa_r{r_idx}", "text": cur})
            llm_rounds_completed += 1

    ranked = pareto_rank_candidates(
        pool,
        evidence_text=evidence_text,
        reference_voice=reference_voice,
        source_text=draft_text,
        lint_fn=lint_fn,
        verify_fn=verify_fn,
    )
    mode = "gepa_local_llm" if llm_rounds_completed > 0 else "rank_only_no_llm"
    rec_idx = ranked.get("recommended_index")
    if rec_idx is None:
        orig_cand = ranked["candidates"][0] if ranked.get("candidates") else {}
        if bool(orig_cand.get("hard_failed")):
            status = "all_candidates_failed_gate" if ranked.get("all_candidates_failed_gate") else "original_failed_no_verified_candidate"
            return {
                "ok": False,
                "status": status,
                "mode": mode,
                "rounds_completed": llm_rounds_completed,
                "recommended_label": None,
                "best_text": draft_text,
                "pareto": ranked,
            }
        legacy_preserve_label = "orig" if (verify_fn is None and lint_fn is None) else None
        return {
            "ok": True,
            "status": "preserved_original_uncertain",
            "mode": mode,
            "rounds_completed": llm_rounds_completed,
            "recommended_label": legacy_preserve_label,
            "best_text": draft_text,
            "pareto": ranked,
        }
    best_cand = ranked["candidates"][rec_idx]
    return {
        "ok": True,
        "status": "selected",
        "mode": mode,
        "rounds_completed": llm_rounds_completed,
        "recommended_label": ranked["recommended_label"],
        "best_text": best_cand["text"],
        "pareto": ranked,
    }


__all__ = ["pareto_rank_candidates", "run_gepa_evolution"]
