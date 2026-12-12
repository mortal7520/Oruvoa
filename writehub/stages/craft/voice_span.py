"""Author Voice DNA, 2026 Stylometric AI-Edit Flattening (arXiv:2608.27855), CriticMarkup Diff, Span Lock & Revision Guard."""

from __future__ import annotations

import difflib
import math
import re
from collections import Counter
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ...kernel.doc import parse_document, strip_frontmatter
from ...kernel.manifest import is_module_enabled

_LOCK_BLOCK_RE = re.compile(r"<!--\s*lock:start\b[^>]*-->[\s\S]*?<!--\s*lock:end\s*-->", re.I)
_NUM_RE = re.compile(r"(?<![0-9A-Za-z_])\d+(?:[.,]\d+)?(?:\s*(?:%|％|ms|s|x|倍|万|亿|MB|GB|元))?")
_POV_ZH = (re.compile(r"(?:我|我们|笔者|本人)"), re.compile(r"(?:你|你们|读者)"), re.compile(r"(?:他|她|它|他们|该系统)"))
_POV_EN = (re.compile(r"\b(?:i|we|our|my)\b", re.I), re.compile(r"\b(?:you|your)\b", re.I), re.compile(r"\b(?:he|she|it|they|their)\b", re.I))
_TOK_ZH = re.compile(r"[\u4e00-\u9fff]{2,4}")
_TOK_EN = re.compile(r"\b[a-z]{4,}\b", re.I)
_WORD_ALL = re.compile(r"[A-Za-z]+|[\u4e00-\u9fff]")
_FUNC_WORDS = frozenset({
    "the", "a", "an", "and", "or", "but", "in", "on", "at", "to", "for", "of", "with", "by", "is", "are", "was", "were",
    "be", "been", "being", "that", "this", "it", "as", "from", "have", "has", "had", "not", "which", "who",
    "的", "了", "在", "是", "和", "与", "就", "都", "而", "及", "着", "或", "也", "把", "被",
})
_STOP = frozenset({"that", "this", "with", "from", "have", "were", "their", "about", "which", "我们", "这个", "那个", "可以", "进行"})
_CRITIC_RE = re.compile(r"\{\+\+([\s\S]*?)\+\+\}|\{--([\s\S]*?)--\}|\{~~([\s\S]*?)~>([\s\S]*?)~~\}|\{==([\s\S]*?)==\}|\{>>[\s\S]*?<<\}")
_CRITIC_TOK_RE = re.compile(r"\s+|[\u4e00-\u9fff]|[A-Za-z0-9_]+|[^\s\u4e00-\u9fffA-Za-z0-9_]+")
_CRITIC_COLLIDE_RE = re.compile(r"(?:\+\+\}|--\}|~~\}|==\}|<<\}|~>)")


def extract_voice_dna(samples: Sequence[str] | str, *, profile_name: str = "custom") -> Dict[str, Any]:
    """Extract statistical Voice DNA fingerprint (rhythm, CV, paragraph length, pronoun mix, punctuation & signature terms)."""
    sl = [samples] if isinstance(samples, str) else [str(s) for s in samples if str(s).strip()]
    if not sl:
        raise ValueError("Provide >= 1 non-empty writing sample.")
    fps: List[Dict[str, Any]] = []
    terms: Counter[str] = Counter()
    for s in sl:
        body = strip_frontmatter(s).strip()
        ir = parse_document(body)
        m = ir.metrics
        scale = max(1.0, len(body) / 1000.0)
        is_en = m["language"] == "en"
        p1, p2, p3 = (len(rx.findall(body)) for rx in (_POV_EN if is_en else _POV_ZH))
        ptot = max(1, p1 + p2 + p3)
        paras = [len(p[2]) for p in ir.paragraphs if not p[2].startswith("#")]
        toks = [t.lower() for t in (_TOK_EN if is_en else _TOK_ZH).findall(body) if t.lower() not in _STOP]
        terms.update(toks)
        fps.append({
            "language": m["language"],
            "sentence_mean": float(m["sentence_mean"]),
            "sentence_cv": float(m["sentence_cv"]),
            "avg_para_chars": round(sum(paras) / max(1, len(paras)), 1),
            "pronoun_mix": {"first": round(p1 / ptot, 3), "second": round(p2 / ptot, 3), "third": round(p3 / ptot, 3)},
            "punctuation_per_1k": {
                "em_dash": round((body.count("——") + body.count("--")) / scale, 2),
                "question": round((body.count("？") + body.count("?")) / scale, 2),
                "exclamation": round((body.count("！") + body.count("!")) / scale, 2),
            },
        })
    n = len(fps)
    return {
        "ok": True,
        "profile_name": profile_name,
        "sample_count": n,
        "language": fps[0]["language"],
        "sentence_mean": round(sum(f["sentence_mean"] for f in fps) / n, 2),
        "sentence_cv": round(sum(f["sentence_cv"] for f in fps) / n, 3),
        "avg_para_chars": round(sum(f["avg_para_chars"] for f in fps) / n, 1),
        "pronoun_mix": {k: round(sum(f["pronoun_mix"][k] for f in fps) / n, 3) for k in ("first", "second", "third")},
        "punctuation_per_1k": {k: round(sum(f["punctuation_per_1k"][k] for f in fps) / n, 2) for k in ("em_dash", "question", "exclamation")},
        "signature_terms": [t for t, _ in terms.most_common(10)],
    }


def audit_voice_drift(text: str, reference_dna: Mapping[str, Any], *, max_drift: float = 35.0) -> Dict[str, Any]:
    """Compare a draft against all 6 dimensions of target Voice DNA (sentence mean/CV, paragraph rhythm, POV, punctuation & signature terms)."""
    live = extract_voice_dna(text, profile_name="draft")
    ref_sl = max(6.0, float(reference_dna.get("sentence_mean") or 18.0))
    sl_delta = min(1.0, abs(live["sentence_mean"] - ref_sl) / ref_sl) * 28.0
    cv_delta = min(1.0, abs(live["sentence_cv"] - float(reference_dna.get("sentence_cv") or 0.35)) / 0.5) * 22.0
    ref_para = max(20.0, float(reference_dna.get("avg_para_chars") or 120.0))
    para_delta = min(1.0, abs(live["avg_para_chars"] - ref_para) / ref_para) * 16.0
    ref_p1 = float((reference_dna.get("pronoun_mix") or {}).get("first", 0.33))
    pov_delta = min(1.0, abs(live["pronoun_mix"]["first"] - ref_p1)) * 16.0
    ref_punct = reference_dna.get("punctuation_per_1k") or {}
    punct_diffs = [
        min(1.0, abs(float(live["punctuation_per_1k"][k]) - float(ref_punct.get(k, 0.0))) / max(4.0, float(ref_punct.get(k, 0.0)) + 4.0))
        for k in ("em_dash", "question", "exclamation")
    ]
    punct_delta = (sum(punct_diffs) / 3.0) * 10.0
    ref_terms = set(str(t).lower() for t in (reference_dna.get("signature_terms") or ()) if str(t).strip())
    live_terms = set(str(t).lower() for t in (live.get("signature_terms") or ()) if str(t).strip())
    if ref_terms:
        term_overlap = len(ref_terms & live_terms) / len(ref_terms)
        term_delta = (1.0 - term_overlap) * 8.0
    else:
        term_overlap, term_delta = 1.0, 0.0
    drift = round(min(100.0, sl_delta + cv_delta + para_delta + pov_delta + punct_delta + term_delta), 2)
    return {
        "ok": True,
        "passed": drift <= max_drift,
        "drift_score": drift,
        "max_drift": max_drift,
        "dimensions": {
            "sentence_mean_delta": round(sl_delta, 2),
            "sentence_cv_delta": round(cv_delta, 2),
            "paragraph_rhythm_delta": round(para_delta, 2),
            "pronoun_delta": round(pov_delta, 2),
            "punctuation_delta": round(punct_delta, 2),
            "signature_term_overlap": round(term_overlap, 3),
        },
        "live": live,
    }


def reconcile_span_edits(
    source_text: str,
    edits: Sequence[Mapping[str, Any]],
    *,
    raise_on_conflict: bool = True,
) -> Dict[str, Any]:
    """Apply non-overlapping multi-agent span edits while rejecting conflicts on <!-- lock:start --> blocks & protected spans."""
    if not is_module_enabled("stages.craft"):
        return {"ok": True, "status": "detached", "text": source_text, "applied": 0}
    ir = parse_document(source_text or "")
    locked: List[Tuple[int, int, str]] = []
    if ir.body_start > 0:
        locked.append((0, ir.body_start, "frontmatter"))
    locked.extend((sp.start, sp.end, sp.kind) for sp in ir.spans)
    locked.extend((m.start(), m.end(), "author_lock") for m in _LOCK_BLOCK_RE.finditer(ir.raw_text))

    norm: List[Dict[str, Any]] = []
    for idx, ed in enumerate(edits):
        eid = str(ed.get("edit_id") or f"edit-{idx}")
        if "start" in ed and "end" in ed:
            s, e = int(ed["start"]), int(ed["end"])
        elif ed.get("matched_text"):
            mt = str(ed["matched_text"])
            pos = ir.raw_text.find(mt)
            if pos < 0:
                raise ValueError(f"Edit '{eid}' matched_text not found.")
            s, e = pos, pos + len(mt)
        else:
            raise ValueError(f"Edit '{eid}' requires (start, end) or matched_text.")
        if s < 0 or e < s or e > len(ir.raw_text):
            raise ValueError(f"Edit '{eid}' out of bounds.")
        norm.append({"edit_id": eid, "start": s, "end": e, "replacement": str(ed.get("replacement", ""))})

    conflicts: List[Dict[str, Any]] = []
    for ed in norm:
        es, ee = ed["start"], ed["end"]
        for ls, le, lk in locked:
            if es == ee:
                hit = (es < le) if lk == "frontmatter" else (ls < es < le)
            else:
                hit = max(es, ls) < min(ee, le)
            if hit:
                msg = f"Edit '{ed['edit_id']}' overlaps locked {lk} span ({ls}, {le})."
                if raise_on_conflict:
                    raise ValueError(msg)
                conflicts.append({"code": "locked-span-conflict", "edit_id": ed["edit_id"], "message": msg})

    ordered = sorted(norm, key=lambda x: (x["start"], x["end"]))
    for a, b in zip(ordered, ordered[1:]):
        if a["end"] > b["start"]:
            msg = f"Overlapping span edits '{a['edit_id']}' and '{b['edit_id']}'."
            if raise_on_conflict:
                raise ValueError(msg)
            conflicts.append({"code": "overlapping-edits", "edits": [a["edit_id"], b["edit_id"]], "message": msg})

    if conflicts:
        return {"ok": False, "passed": False, "text": ir.raw_text, "applied": 0, "conflicts": conflicts}

    out = ir.raw_text
    for ed in reversed(ordered):
        out = out[: ed["start"]] + ed["replacement"] + out[ed["end"] :]
    return {"ok": True, "passed": True, "text": out, "applied": len(ordered), "conflicts": []}


def audit_revision_integrity(before_text: str, after_text: str, *, max_bloat_ratio: float = 1.35) -> Dict[str, Any]:
    """Revision Guard: detect AI over-editing (bloat inflation, dropped numeric anchors, or collapsed rhythm CV)."""
    b_ir = parse_document(before_text or "")
    a_ir = parse_document(after_text or "")
    b_len = max(1, len((before_text or "").strip()))
    a_len = len((after_text or "").strip())
    ratio = round(a_len / b_len, 3)
    b_nums = set(_NUM_RE.findall(before_text or ""))
    a_nums = set(_NUM_RE.findall(after_text or ""))
    dropped = sorted(b_nums - a_nums)
    findings: List[Dict[str, Any]] = []
    if ratio > max_bloat_ratio:
        findings.append({"code": "revision-bloat", "severity": "review_required", "ratio": ratio, "message": f"Revised draft inflated {ratio:.2f}x (> {max_bloat_ratio:.2f}x ceiling)."})
    if dropped:
        findings.append({"code": "revision-dropped-numbers", "severity": "blocking", "dropped": dropped, "message": f"Revision dropped concrete numeric anchors: {dropped}"})
    b_cv, a_cv = float(b_ir.metrics["sentence_cv"]), float(a_ir.metrics["sentence_cv"])
    if b_cv >= 0.30 and a_cv < b_cv * 0.55 and int(a_ir.metrics["sentence_count"]) >= 4:
        findings.append({"code": "revision-rhythm-flattened", "severity": "advisory", "before_cv": b_cv, "after_cv": a_cv, "message": f"Sentence rhythm CV collapsed from {b_cv:.2f} to {a_cv:.2f}."})
    return {"ok": True, "passed": not any(f["severity"] == "blocking" for f in findings), "length_ratio": ratio, "dropped_numbers": dropped, "findings": findings}


def compute_stylometrics(text: str) -> Dict[str, Any]:
    """Pure-stdlib stylometric fingerprint: Shannon word entropy, windowed TTR & lexical density (arXiv:2608.27855)."""
    body = strip_frontmatter(text or "").strip()
    ir = parse_document(body)
    toks = [t.lower() for t in _WORD_ALL.findall(ir.masked_raw[ir.body_start :])]
    n = len(toks)
    if n == 0:
        return {"tokens": 0, "shannon_entropy": 0.0, "lexical_diversity": 0.0, "lexical_density": 0.0, "sentence_cv": 0.0}
    cnt = Counter(toks)
    ent = -sum((c / n) * math.log2(c / n) for c in cnt.values())
    win = 50
    if n <= win:
        div = len(cnt) / n
    else:
        divs = [len(set(toks[i : i + win])) / win for i in range(0, n - win + 1, 25)]
        div = sum(divs) / len(divs)
    content_n = sum(1 for t in toks if t not in _FUNC_WORDS)
    dens = content_n / n
    return {
        "tokens": n,
        "shannon_entropy": round(ent, 3),
        "lexical_diversity": round(div, 3),
        "lexical_density": round(dens, 3),
        "sentence_cv": float(ir.metrics["sentence_cv"]),
    }


def detect_ai_edit_drift(before_text: str, after_text: str) -> Dict[str, Any]:
    """Detect AI-Edit Flattening (entropy drop + density spike) vs AI-Gen Slop Spike (arXiv:2608.27855)."""
    b = compute_stylometrics(before_text)
    a = compute_stylometrics(after_text)
    d_ent = round(a["shannon_entropy"] - b["shannon_entropy"], 3)
    d_div = round(a["lexical_diversity"] - b["lexical_diversity"], 3)
    d_den = round(a["lexical_density"] - b["lexical_density"], 3)
    flags: List[Dict[str, Any]] = []
    if b["tokens"] >= 16 and a["tokens"] >= 16:
        if d_ent <= -0.35 and d_den >= 0.04:
            flags.append({"code": "AI_EDIT_FLATTENING", "severity": "review_required", "message": f"AI edit flattened prose: entropy {d_ent:+.3f} while lexical density spiked {d_den:+.3f}."})
        elif d_ent >= 0.45 and d_div >= 0.08:
            flags.append({"code": "AI_GEN_SLOP_SPIKE", "severity": "advisory", "message": f"Joint entropy ({d_ent:+.3f}) + diversity ({d_div:+.3f}) spike resembles AI rewrite drift."})
    return {"ok": True, "passed": not any(f["severity"] == "review_required" for f in flags), "before": b, "after": a, "delta": {"entropy": d_ent, "diversity": d_div, "density": d_den}, "flags": flags}


def build_criticmarkup_diff(before_text: str, after_text: str) -> Dict[str, Any]:
    """Emit plaintext CriticMarkup track-changes with CJK-granular tokens & delimiter collision guard."""
    b_s, a_s = before_text or "", after_text or ""
    if _CRITIC_COLLIDE_RE.search(b_s) or _CRITIC_COLLIDE_RE.search(a_s):
        return {"ok": False, "status": "delimiter_collision", "changes_count": 0, "criticmarkup": "", "error": "Input contains literal CriticMarkup closing tokens."}
    a_toks = _CRITIC_TOK_RE.findall(b_s)
    b_toks = _CRITIC_TOK_RE.findall(a_s)
    sm = difflib.SequenceMatcher(None, a_toks, b_toks)
    parts: List[str] = []
    changes = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        old_s, new_s = "".join(a_toks[i1:i2]), "".join(b_toks[j1:j2])
        if tag == "equal":
            parts.append(old_s)
        elif tag == "insert":
            parts.append(f"{{++{new_s}++}}")
            changes += 1
        elif tag == "delete":
            parts.append(f"{{--{old_s}--}}")
            changes += 1
        elif tag == "replace":
            parts.append(f"{{~~{old_s}~>{new_s}~~}}")
            changes += 1
    return {"ok": True, "changes_count": changes, "criticmarkup": "".join(parts)}


def apply_criticmarkup(critic_text: str, *, accept: bool = True) -> Dict[str, Any]:
    """Accept or reject all CriticMarkup hunks (add/del/sub/highlight/comment) cleanly into plain Markdown."""
    def _sub(m: re.Match[str]) -> str:
        ins, dele, old_s, new_s, hi = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
        if ins is not None:
            return ins if accept else ""
        if dele is not None:
            return "" if accept else dele
        if old_s is not None:
            return (new_s or "") if accept else old_s
        if hi is not None:
            return hi
        return ""

    out = _CRITIC_RE.sub(_sub, critic_text or "")
    return {"ok": True, "accepted": accept, "text": out}


__all__ = [
    "apply_criticmarkup",
    "audit_revision_integrity",
    "audit_voice_drift",
    "build_criticmarkup_diff",
    "compute_stylometrics",
    "detect_ai_edit_drift",
    "extract_voice_dna",
    "reconcile_span_edits",
]
