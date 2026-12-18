"""Task-time live benchmark reconnaissance (WebSearchCrawl) & character-anchored exemplar craft extraction (work_study)."""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ...connectors.ecosystem import fetch_url_wsc, search_web_wsc
from ...kernel.doc import parse_document
from ...kernel.manifest import is_module_enabled
from ...kernel.profiles import resolve_profile

_BOUNDARY_CUE = ("boundary", re.compile(r"(?:局限|边界|不适用|前提|失败条件|但是|注意|还没测|\b(?:limitation|scope|trade-?off|fails? when|assumes?|however|caveat|not for)\b)", re.I), "Honest scope, caveat, or failure boundary.")
_PROOF_CUE = ("proof", re.compile(r"(?:\d+(?:\.\d+)?\s*(?:%|ms|s|小时|分钟|元|倍|x)|实测|截图|案例|脚本|记录|访谈|\b(?:tested|verified|measured|case study|primary|document|record)\b)", re.I), "Verifiable record, delivery, or proof anchor.")

_CRAFT_CUES: Dict[str, Sequence[tuple[str, re.Pattern[str], str]]] = {
    "fiction": (
        ("anomaly", re.compile(r"(?:不对劲|反常|却没有|唯独|少了|多出|空着|偏偏|明明|\b(?:except|strangely|missing|out of place)\b)", re.I), "Concrete detail anomaly pulling reader curiosity."),
        ("sensory", re.compile(r"(?:闻到|刺鼻|冰凉|发烫|咯吱|咔哒|指尖|喉咙|冷汗|铁锈|灯光|阴影|\b(?:smelled|cold|warm|creaked|shadow|finger|breath|sweat)\b)", re.I), "Physical sensory grounding instead of abstract telling."),
        ("turn", re.compile(r"(?:就在这时|忽然|话音未落|门开了|转身|脸色骤变|\b(?:suddenly|before he could|turned to see)\b)", re.I), "Beat turn shifting scene charge."),
    ),
    "academic_tech": (
        ("evaluation", re.compile(r"(?:基线|对照|消融|样本|置信区间|实测|延迟|吞吐|\b(?:baseline|ablation|benchmark|p99|latency|throughput|confidence interval|n\s*=)\b)", re.I), "Explicit evaluation methodology and quantitative bounds."),
        _BOUNDARY_CUE,
        ("mechanism", re.compile(r"(?:根因|机制|因为|导致|\b(?:root cause|mechanism|because|driven by)\b)", re.I), "Causal mechanism rather than correlation."),
    ),
    "deep_nonfiction": (
        _PROOF_CUE,
        ("counter_view", re.compile(r"(?:另一方|反对|反例|不过|争议|质疑|\b(?:counterexample|opposing|critics|on the other hand|disputed)\b)", re.I), "Counterexample or opposing perspective."),
        _BOUNDARY_CUE,
    ),
    "product_copy": (
        _PROOF_CUE,
        ("terms", re.compile(r"(?:包含|不含|运费|发货|续费|取消|退改|限制|价格|\b(?:bundle|shipping|renewal|cancel|exit|limit|refund|price)\b)", re.I), "Explicit offer terms, shipping, renewal, or limits."),
        _BOUNDARY_CUE,
    ),
    "everyday": (
        ("context", re.compile(r"(?:目的|背景|麻烦|确认|同步|回复|截止|\b(?:purpose|context|confirm|update|reply|deadline|follow-?up)\b)", re.I), "Direct purpose, context, or follow-up."),
        _PROOF_CUE,
        _BOUNDARY_CUE,
    ),
    "business_official": (
        ("decision", re.compile(r"(?:决策|范围|本期不做|负责人|节点|依据|\b(?:decision|in-?scope|out-?of-?scope|non-?goals?|owner|deadline)\b)", re.I), "Explicit decision scope, non-goals, or ownership."),
        _PROOF_CUE,
        _BOUNDARY_CUE,
    ),
}


def _references(values: Sequence[str]) -> Sequence[str]:
    """Keep caller slots intact. A record (including evidence metadata) is never prose."""
    if isinstance(values, str):
        return (values,)
    if not isinstance(values, Sequence) or isinstance(values, (bytes, bytearray, memoryview)) or any(
        not isinstance(s, str) for s in values
    ):
        raise ValueError("Expected exemplar text or an array of strings.")
    return values


def extract_work_study_craft(
    exemplars: Sequence[str],
    *,
    domain_id: str = "everyday_bilingual",
) -> Dict[str, Any]:
    """Extract character-anchored craft moves & statistical rhythm bands from reference exemplars (never treated as author evidence)."""
    if not is_module_enabled("stages.intake"):
        return {"ok": True, "status": "detached", "source_role": "exemplar", "exemplar_count": 0, "moves": []}
    prof = resolve_profile(domain_id)
    fam = str(prof["family"])
    cues = _CRAFT_CUES.get(fam, _CRAFT_CUES["everyday"])

    sources: List[Dict[str, Any]] = []
    moves: List[Dict[str, Any]] = []
    sent_means: List[float] = []
    sent_cvs: List[float] = []
    para_means: List[float] = []
    dialogue_ratios: List[float] = []

    for ex_idx, txt in enumerate(_references(exemplars), 1):
        if not txt.strip():
            continue
        ir = parse_document(txt)
        # Use the parser's full LF text for both the identifier and the offsets.
        # A reader can return to an unmarked passage even if no cue fired.
        sources.append({
            "exemplar_index": ex_idx, "length": len(ir.raw_text),
            "sha256": hashlib.sha256(ir.raw_text.encode("utf-8")).hexdigest(),
        })
        sent_means.append(float(ir.metrics["sentence_mean"]))
        sent_cvs.append(float(ir.metrics["sentence_cv"]))
        dialogue_ratios.append(float(ir.metrics.get("dialogue_ratio") or 0.0))
        plens = [len(p[2]) for p in ir.paragraphs if not p[2].startswith("#")]
        if plens:
            para_means.append(sum(plens) / len(plens))
        for cue_id, rx, desc in cues:
            for m in rx.finditer(ir.masked_raw, ir.body_start):
                s, e = m.start(), m.end()
                if ir.is_protected(s, e):
                    continue  # Whitespace in a pattern can bridge masked code.
                ctx_s = max(ir.body_start, s - 24)
                ctx_e = min(len(ir.raw_text), e + 36)
                moves.append({
                    "exemplar_index": ex_idx,
                    "move": cue_id,
                    "line": ir.offset_to_line(s),
                    "char_span": [s, e],
                    "quote": ir.raw_text[s:e],
                    "excerpt": ir.masked_raw[ctx_s:ctx_e].replace("\n", " ").strip(),
                    "rationale": desc,
                })

    n = len(sources)
    calibration = {
        "exemplar_count": n,
        "sentence_mean_band": [round(min(sent_means), 1), round(max(sent_means), 1)] if sent_means else [],
        "sentence_cv_band": [round(min(sent_cvs), 3), round(max(sent_cvs), 3)] if sent_cvs else [],
        "avg_para_chars_band": [round(min(para_means), 1), round(max(para_means), 1)] if para_means else [],
        "dialogue_ratio_band": [round(min(dialogue_ratios), 3), round(max(dialogue_ratios), 3)] if dialogue_ratios else [],
    }
    return {
        "ok": True,
        "source_role": "exemplar",
        "evidence_isolation_note": "Exemplars calibrate craft and rhythm only, and their facts and numbers NEVER ground author claims.",
        "profile_id": prof["id"],
        "craft_family": fam,
        "sources": sources,
        "move_basis": "pattern_hint",
        "exemplar_count": n,
        "calibration_spec": calibration,
        "moves": moves,
    }


def run_task_recon(
    topic: str,
    *,
    domain_id: str = "everyday_bilingual",
    exemplars: Sequence[str] = (),
    allow_live: bool = False,
    limit: int = 5,
    fetch_top_n: int = 2,
) -> Dict[str, Any]:
    """Task-time live reconnaissance: search comparable high-performing works via WebSearchCrawl & extract dynamic craft signals."""
    if not is_module_enabled("stages.intake"):
        return {"ok": True, "status": "detached", "source_role": "exemplar", "results": []}
    t = (topic or "").strip()
    if not t and not exemplars:
        raise ValueError("Provide a topic or at least one exemplar for recon.")

    prof = resolve_profile(domain_id)
    live_results: List[Dict[str, Any]] = []
    fetched_texts = list(_references(exemplars))
    search_status = "offline_exemplars_only"

    if allow_live and t:
        sr = search_web_wsc(f"{t} {prof['label'].split('/')[0].strip()}", limit=limit)
        search_status = str(sr.get("status") or "unavailable")
        # A search hit is not a read. Only our own page reader can assign these fields.
        live_results = [
            {k: v for k, v in item.items() if k not in ("fetch", "exemplar_index")}
            for item in sr.get("results") or () if isinstance(item, Mapping)
        ]
        for item in live_results[: max(0, int(fetch_top_n))]:
            url = str(item.get("url") or "").strip()
            if url:
                try:
                    fr = fetch_url_wsc(url)
                except ValueError:
                    fr = {"ok": False, "status": "restricted"}
                item["fetch"] = {k: v for k, v in fr.items() if k not in ("text", "url")}
                body = fr.get("text")
                if fr.get("ok") and isinstance(body, str) and body.strip():
                    fetched_texts.append(body)
                    item["exemplar_index"] = len(fetched_texts)

    work_study = extract_work_study_craft(fetched_texts, domain_id=domain_id)
    return {
        "ok": True,
        "status": "ok",
        "source_role": "exemplar",
        "topic": t,
        "profile_id": prof["id"],
        "live_search_status": search_status,
        "live_results": live_results,
        "fetched_exemplars_count": work_study["exemplar_count"],
        "work_study": work_study,
    }


__all__ = ["extract_work_study_craft", "run_task_recon"]
