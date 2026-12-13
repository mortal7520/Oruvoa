"""All-domain Assignment-vs-Evidence Provenance Boundary Guard & Exemplar Isolation (restored Turn 13 writing-purpose core)."""

from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ...kernel.contracts import normalize_evidence_items
from ...kernel.doc import DocumentIR, parse_document
from ...kernel.manifest import is_module_enabled

_ZH_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_ZH_PCT_RE = re.compile(r"百分之([一二三四五六七八九十百零两\d]+(?:\.\d+)?)")
_NUM_UNIT_RE = re.compile(
    r"(?:(?<![A-Za-z0-9])(?P<sign>[+-]))?(?P<num>\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*"
    r"(?P<unit>%|％|倍|x|小时|hr|hrs|hours?|分钟|min|mins|minutes?|秒|sec|s|ms|元|美元|usd|cny|万|亿|人|家|台|名|字|词|words?|年)?",
    re.I,
)
_WORD_BUDGET_RE = re.compile(r"(?:\d+\s*(?:字|词|words?)\s*(?:左右|以内|以上|预算)?|(?:约|控制在)\s*\d+\s*(?:字|词|words?))", re.I)
_DISCLAIMER_RE = re.compile(
    r"(?:尚未实测|还没(?:做)?(?:对照)?测试|未(?:做|经)(?:实测|对照|验证)|仅供参考|因人而异|视个人|按你自己|目标(?:为|是)|预期|希望|计划|"
    r"不含虚构|不虚构|虚构的|暂无|未提供|尚未获得|"
    r"\b(?:not\s+yet\s+measured|untested|not\s+benchmarked|target|goal|aim\s+to|estimated|varies\s+by|no\s+fabricated|not\s+provided)\b)",
    re.I,
)
_NEED_RE = re.compile(r"\[NEED:[^\]]*\]", re.I)
_UNIT_NORM: Dict[str, Tuple[str, float]] = {
    "%": ("ratio", 0.01), "％": ("ratio", 0.01),
    "倍": ("mult", 1.0), "x": ("mult", 1.0),
    "小时": ("time_s", 3600.0), "hr": ("time_s", 3600.0), "hrs": ("time_s", 3600.0), "hour": ("time_s", 3600.0), "hours": ("time_s", 3600.0),
    "分钟": ("time_s", 60.0), "min": ("time_s", 60.0), "mins": ("time_s", 60.0), "minute": ("time_s", 60.0), "minutes": ("time_s", 60.0),
    "秒": ("time_s", 1.0), "sec": ("time_s", 1.0), "s": ("time_s", 1.0), "ms": ("time_s", 1e-3),
    "元": ("cny", 1.0), "cny": ("cny", 1.0), "美元": ("usd", 1.0), "usd": ("usd", 1.0),
    "万": ("count", 1e4), "亿": ("count", 1e8),
}


def _zh_to_float(raw: str) -> Optional[float]:
    s = raw.strip()
    try:
        return float(s)
    except ValueError:
        pass
    if not s:
        return None
    total = 0
    rem = s
    if "百" in rem:
        h_part, rem = rem.split("百", 1)
        if not h_part:
            total += 100
        elif h_part in _ZH_DIGITS:
            total += _ZH_DIGITS[h_part] * 100
        else:
            return None
        if not rem:
            return float(total)
        if rem.startswith("零"):
            rem = rem[1:]
        elif len(rem) == 1 and rem in _ZH_DIGITS:
            return float(total + _ZH_DIGITS[rem] * 10)
    if "十" in rem:
        a, b = rem.split("十", 1)
        if a:
            if a not in _ZH_DIGITS:
                return None
            tens = _ZH_DIGITS[a]
        else:
            tens = 1
        if b:
            if b not in _ZH_DIGITS:
                return None
            ones = _ZH_DIGITS[b]
        else:
            ones = 0
        return float(total + tens * 10 + ones)
    if rem in _ZH_DIGITS:
        return float(total + _ZH_DIGITS[rem])
    return None


def _extract_quantities(text: str) -> List[Dict[str, Any]]:
    cleaned = _NEED_RE.sub(lambda m: " " * len(m.group(0)), text or "")
    cleaned = _WORD_BUDGET_RE.sub(lambda m: " " * len(m.group(0)), cleaned)
    out: List[Dict[str, Any]] = []
    for m in _ZH_PCT_RE.finditer(cleaned):
        val = _zh_to_float(m.group(1))
        if val is not None:
            out.append({"raw": m.group(0), "dim": "ratio", "val": val * 0.01, "start": m.start(), "end": m.end()})
    for m in _NUM_UNIT_RE.finditer(cleaned):
        unit = (m.group("unit") or "").strip().lower()
        if unit in ("字", "词", "word", "words"):
            continue
        raw_num = m.group("num").replace(",", "")
        try:
            val = float(raw_num) * (-1.0 if m.group("sign") == "-" else 1.0)
        except ValueError:
            continue
        if unit in ("", "年") and 1900 <= abs(val) <= 2099 and float(val).is_integer():
            continue
        if unit in _UNIT_NORM:
            dim, scale = _UNIT_NORM[unit]
            cval = val * scale
        else:
            dim, cval = "count", val
        out.append({"raw": m.group(0).strip(), "dim": dim, "val": cval, "start": m.start(), "end": m.end()})
    return out


def _matches_any(q: Mapping[str, Any], pool: Sequence[Mapping[str, Any]]) -> bool:
    for p in pool:
        if p["dim"] == q["dim"] and math.isclose(float(q["val"]), float(p["val"]), rel_tol=0.02, abs_tol=1e-6):
            return True
    return False


def _split_sentences(text: str) -> List[Tuple[int, int, str]]:
    out: List[Tuple[int, int, str]] = []
    for m in re.finditer(r"(?:[^。！？!?\n.]|\.(?!\s|$))+(?:[。！？!?]|\.(?=\s|$)|$)", text or ""):
        raw = m.group(0)
        s = raw.strip()
        if s:
            lead = len(raw) - len(raw.lstrip())
            out.append((m.start() + lead, m.start() + lead + len(s), s))
    return out


def filter_evidence_only(items: Sequence[Mapping[str, Any] | str] | Mapping[str, Any] | str | None) -> str:
    """Strictly separate author-grounded evidence from non-evidence records (only explicit evidence mappings or plain strings)."""
    return "\n\n".join(normalize_evidence_items(items))


def audit_provenance_boundary(
    draft_text: str,
    *,
    assignment_prompt: str = "",
    evidence_text: str = "",
    domain_id: str = "everyday_bilingual",
    doc_ir: Optional[DocumentIR] = None,
) -> Dict[str, Any]:
    """Catch unmeasured assignment goals smuggled into the draft as proven facts while exempting honest disclaimers."""
    if not is_module_enabled("stages.truth"):
        return {"ok": True, "status": "detached", "passed": True, "findings": []}
    if not (assignment_prompt or "").strip():
        return {"ok": True, "status": "skipped_no_prompt", "passed": True, "domain_id": domain_id, "findings": []}

    ir = doc_ir if doc_ir is not None else parse_document(draft_text or "")
    prompt_qs = _extract_quantities(assignment_prompt)
    if not prompt_qs:
        return {"ok": True, "status": "ok", "passed": True, "domain_id": domain_id, "findings": []}

    # Exclude sentences inside evidence that themselves say "goal / not yet measured".
    grounded_ev_sents = [s for _, _, s in _split_sentences(evidence_text) if not _DISCLAIMER_RE.search(s)]
    ev_qs = _extract_quantities("\n".join(grounded_ev_sents))

    unmeasured_targets = [q for q in prompt_qs if not _matches_any(q, ev_qs)]
    if not unmeasured_targets:
        return {"ok": True, "status": "ok", "passed": True, "domain_id": domain_id, "findings": []}

    findings: List[Dict[str, Any]] = []
    masked_body = ir.masked_raw[ir.body_start :]
    for s_off, _e_off, sent in _split_sentences(masked_body):
        if _DISCLAIMER_RE.search(sent) or _NEED_RE.search(sent):
            continue
        for q in _extract_quantities(sent):
            abs_s = ir.body_start + s_off + int(q["start"])
            abs_e = ir.body_start + s_off + int(q["end"])
            if ir.should_ignore(abs_s, abs_e, "provenance-unmeasured-target"):
                continue
            if _matches_any(q, unmeasured_targets) and not _matches_any(q, ev_qs):
                findings.append({
                    "engine": "provenance_boundary",
                    "stage": "truth",
                    "rule": "provenance-unmeasured-target",
                    "severity": "blocking",
                    "line": ir.offset_to_line(abs_s),
                    "match": str(q["raw"]),
                    "message": (
                        f"Quantity '{q['raw']}' originates from assignment_prompt (goal/target) "
                        "without grounded support in evidence_text; qualify honestly as untested or add real measurements."
                    ),
                })
    return {
        "ok": True,
        "status": "ok",
        "passed": len(findings) == 0,
        "domain_id": domain_id,
        "unmeasured_targets_count": len(unmeasured_targets),
        "findings": findings,
    }


__all__ = ["audit_provenance_boundary", "filter_evidence_only"]
