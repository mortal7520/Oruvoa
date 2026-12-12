"""FCP-gated Pareto candidate ranker & iterative GEPA reflective rewrite loop (when loopback local LLM is available)."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from ...connectors.local_gpu import call_local_llm
from ...kernel.doc import parse_document
from ...kernel.manifest import is_module_enabled

_NUM_RE = re.compile(r"(?<![0-9A-Za-z_])\d+(?:[.,]\d+)?(?:\s*(?:%|％|ms|s|x|倍|万|亿|MB|GB|元))?")


def _dominates(a: Mapping[str, float], b: Mapping[str, float], axes: Sequence[str]) -> bool:
    return all(a[k] >= b[k] for k in axes) and any(a[k] > b[k] for k in axes)


def pareto_rank_candidates(
    candidates: Sequence[Mapping[str, Any] | str],
    *,
    evidence_text: str = "",
    reference_voice: str = "",
    source_text: str = "",
    lint_fn: Optional[Callable[[str], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """FCP-gated Pareto ranker (arXiv:2606.03361 + pairwise Condorcet cycle detection arXiv:2510.15514)."""
    if not is_module_enabled("stages.craft"):
        return {"ok": True, "status": "detached", "candidates": []}
    if not candidates:
        raise ValueError("Provide at least 1 candidate to rank.")
    base_nums = set(_NUM_RE.findall(evidence_text or ""))
    src_ir = parse_document(source_text) if source_text else None
    src_spans = [(sp.kind, sp.raw) for sp in src_ir.spans] if src_ir is not None else None
    src_fm = src_ir.raw_text[: src_ir.body_start] if src_ir is not None else ""
    src_nums = set(_NUM_RE.findall(source_text or "")) if source_text else set()
    anchor_nums = base_nums or src_nums
    ref_ir = parse_document(reference_voice or "")
    ref_sl = float(ref_ir.metrics.get("sentence_mean") or 18.0)

    evaluated: List[Dict[str, Any]] = []
    for idx, item in enumerate(candidates):
        if isinstance(item, Mapping):
            label = str(item.get("label") or f"cand_{idx}")
            text = str(item.get("text") or "")
            explicit_scores = item.get("scores") if isinstance(item.get("scores"), Mapping) else None
        else:
            label, text, explicit_scores = f"cand_{idx}", str(item), None

        ir = parse_document(text)
        c_nums = set(_NUM_RE.findall(text))
        invariants_ok = True
        if src_spans is not None:
            if src_fm and not ir.raw_text.startswith(src_fm):
                invariants_ok = False
            elif [(sp.kind, sp.raw) for sp in ir.spans] != src_spans:
                invariants_ok = False

        if anchor_nums:
            kept = len(anchor_nums & c_nums) / len(anchor_nums)
            invented = len(c_nums - anchor_nums)
            fact_s = max(0.0, round(100.0 * kept - 25.0 * invented, 1))
        else:
            fact_s = 100.0
        if not invariants_ok:
            fact_s = 0.0

        blocking = 0
        clean_s = 100.0
        if lint_fn is not None:
            lres = lint_fn(text)
            blocking = int(lres.get("blocking_count", 0))
            clean_s = max(0.0, round(100.0 - 35.0 * blocking - 10.0 * int(lres.get("review_count", 0)), 1))

        sl = float(ir.metrics.get("sentence_mean") or 18.0)
        cv = float(ir.metrics.get("sentence_cv") or 0.35)
        voice_s = round(max(0.0, min(100.0, 100.0 - 45.0 * min(1.0, abs(sl - ref_sl) / max(8.0, ref_sl)) + min(12.0, cv * 20.0))), 1)
        scores = {
            "fact_preservation": float(explicit_scores.get("fact_preservation", fact_s)) if explicit_scores else fact_s,
            "rule_cleanliness": float(explicit_scores.get("rule_cleanliness", clean_s)) if explicit_scores else clean_s,
            "voice_fidelity": float(explicit_scores.get("voice_fidelity", voice_s)) if explicit_scores else voice_s,
        }
        gate_passed = invariants_ok and blocking == 0 and scores["fact_preservation"] >= 90.0
        evaluated.append({
            "index": idx,
            "label": label,
            "text": text,
            "preview": text.strip()[:140],
            "invariants_preserved": invariants_ok,
            "gate_passed": gate_passed,
            "blocking_count": blocking,
            "scores": scores,
            "pareto_optimal": True,
            "dominated_by": [],
        })

    axes = ("fact_preservation", "rule_cleanliness", "voice_fidelity")
    all_failed = not any(e["gate_passed"] for e in evaluated)
    if all_failed:
        inv_pool = [e for e in evaluated if e["invariants_preserved"]]
        pool = inv_pool if inv_pool else evaluated
    else:
        pool = [e for e in evaluated if e["gate_passed"]]
    for a in pool:
        for b in pool:
            if a["index"] != b["index"] and _dominates(b["scores"], a["scores"], axes):
                a["pareto_optimal"] = False
                a["dominated_by"].append(b["index"])
    for e in evaluated:
        if e not in pool:
            e["pareto_optimal"] = False

    wins: Dict[int, set[int]] = {e["index"]: set() for e in pool}
    for i, a in enumerate(pool):
        for b in pool[i + 1 :]:
            a_votes = sum(1 for k in axes if a["scores"][k] > b["scores"][k])
            b_votes = sum(1 for k in axes if b["scores"][k] > a["scores"][k])
            if a_votes > b_votes:
                wins[a["index"]].add(b["index"])
            elif b_votes > a_votes:
                wins[b["index"]].add(a["index"])
    has_cycle = any(c in wins[b] and a in wins[c] for a in wins for b in wins[a] for c in wins[b])

    frontier = [e for e in pool if e["pareto_optimal"]]
    frontier.sort(key=lambda e: (-e["scores"]["fact_preservation"], -e["scores"]["rule_cleanliness"], -e["scores"]["voice_fidelity"]))
    best = frontier[0] if frontier else pool[0]
    return {
        "ok": True,
        "fcp_gating_applied": bool(lint_fn is not None or anchor_nums or src_spans is not None),
        "all_candidates_failed_gate": all_failed,
        "pairwise_cycle_detected": has_cycle,
        "recommended_index": best["index"],
        "recommended_label": best["label"],
        "pareto_frontier_indices": [e["index"] for e in frontier],
        "candidates": evaluated,
    }


def run_gepa_evolution(
    draft_text: str,
    *,
    evidence_text: str = "",
    reference_voice: str = "",
    lint_fn: Optional[Callable[[str], Dict[str, Any]]] = None,
    rounds: int = 2,
    use_local_llm: bool = False,
) -> Dict[str, Any]:
    """Iterative GEPA reflective evolution loop: generate critique-guided rewrites via loopback LLM and select on Pareto frontier."""
    if not is_module_enabled("stages.craft"):
        return {"ok": True, "status": "detached", "mode": "detached", "best_text": draft_text}
    pool: List[Dict[str, Any]] = [{"label": "orig", "text": draft_text}]
    llm_rounds_completed = 0
    if use_local_llm:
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
            resp = call_local_llm(prompt, system="Precise surgical editor preserving author voice and numeric fidelity.")
            if not resp.get("ok") or not resp.get("content"):
                break
            cur = str(resp["content"]).strip()
            pool.append({"label": f"gepa_r{r_idx}", "text": cur})
            llm_rounds_completed += 1

    ranked = pareto_rank_candidates(
        pool,
        evidence_text=evidence_text,
        reference_voice=reference_voice,
        source_text=draft_text,
        lint_fn=lint_fn,
    )
    if ranked.get("all_candidates_failed_gate"):
        return {
            "ok": False,
            "status": "all_candidates_failed_gate",
            "mode": "gepa_local_llm" if llm_rounds_completed > 0 else "rank_only_no_llm",
            "rounds_completed": llm_rounds_completed,
            "recommended_label": "orig",
            "best_text": draft_text,
            "pareto": ranked,
        }
    best_cand = ranked["candidates"][ranked["recommended_index"]]
    return {
        "ok": True,
        "mode": "gepa_local_llm" if llm_rounds_completed > 0 else "rank_only_no_llm",
        "rounds_completed": llm_rounds_completed,
        "recommended_label": ranked["recommended_label"],
        "best_text": best_cand["text"],
        "pareto": ranked,
    }


__all__ = ["pareto_rank_candidates", "run_gepa_evolution"]
