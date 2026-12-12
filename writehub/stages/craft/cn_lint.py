"""Chinese & vertical compliance linter (canonical line coords, negation guards, AIGC FP audit & Origin Proof ZIP)."""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import re
import zipfile
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set

from ...kernel.doc import DocumentIR, compile_safe_user_regex, load_user_dictionary, parse_document
from ...kernel.manifest import asset_path, is_module_enabled, load_overlay
from ...kernel.profiles import resolve_profile

_DIALOGUE_EXEMPT_GATES = frozenset({"ai_tells", "novel_cliche", "buzzword_strict", "buzzword_soft", "en_hype", "claude_list"})

_NEGATION_WINDOW_RE = re.compile(r"(?:不要|禁止|避免|切忌|不得|严禁|\b(?:avoid|never|do not|don't|not use|prohibited)\b)[^。！？.;,\n]{0,18}$", re.I)
_AIGC_ZH_TMPL_RE = re.compile(r"(?:首先[，,]|其次[，,]|再次[，,]|最后[，,]|综上所述[，,]|总而言之[，,]|值得注意的是[，,]|由此可见[，,]|不难发现[，,]|一方面.{1,40}另一方面)")
_AIGC_CRUTCH_RE = re.compile(r"(?:与此同时|不仅如此|换言之|显而易见|毋庸置疑|进一步地|总体而言)")
_AIGC_PASSIVE_RE = re.compile(r"(?:进行了.{1,6}|实现了.{1,6}的(?:提升|优化)|得到了.{1,6})")
_AIGC_TRIPLE_RE = re.compile(r"(?:[^，。,\n]{2,12}[、,]\s*[^，。,\n]{2,12}[、,]\s*(?:以及|和|与)\s*[^，。,\n]{2,12})")


@lru_cache(maxsize=2)
def _load_cn_pack() -> Dict[str, Any]:
    fp = asset_path("packs", "cn_rules.json")
    raw = json.loads(fp.read_text(encoding="utf-8-sig"))
    compiled: Dict[str, List[Dict[str, Any]]] = {}
    for gate, items in (raw.get("gates") or {}).items():
        compiled[gate] = []
        for it in items:
            fl = re.IGNORECASE if "i" in str(it.get("flags", "")).lower() else 0
            compiled[gate].append({
                "id": str(it["id"]),
                "severity": str(it["severity"]),
                "regex": re.compile(str(it["pattern"]), fl),
                "message": str(it["message"]),
            })
    return {"gates": compiled, "polish_rules": raw.get("polish_rules") or []}


def lint_cn_and_vertical(
    text: str,
    domain_id: str = "everyday_bilingual",
    *,
    doc_ir: Optional[DocumentIR] = None,
    project_dir: Optional[Path] = None,
    user_terms: Sequence[str] = (),
    strict_review: bool = False,
) -> Dict[str, Any]:
    """Run CJK/domain compliance gates with canonical raw-offset line mapping, dialogue exemption & soft/hard gate separation."""
    if not is_module_enabled("stages.craft"):
        return {"ok": True, "status": "detached", "passed": True, "blocking_count": 0, "review_count": 0, "advisory_count": 0, "findings": []}

    ir = doc_ir if doc_ir is not None else parse_document(text or "")
    prof = resolve_profile(domain_id)
    pack = _load_cn_pack()["gates"]
    udict: Set[str] = load_user_dictionary(project_dir=project_dir, extra_terms=user_terms)
    udict_low = {t.lower() for t in udict}

    findings: List[Dict[str, Any]] = []
    masked = ir.masked_raw
    active_gates = list(prof.get("cn_gates") or ("ai_tells",))

    for gate in active_gates:
        if gate == "aigc_fp":
            continue
        for rule in pack.get(gate, ()):
            for m in rule["regex"].finditer(masked):
                s, e = m.start(), m.end()
                tok = m.group(0).strip()
                if ir.should_ignore(s, e, rule["id"]):
                    continue
                if gate in _DIALOGUE_EXEMPT_GATES and rule["severity"] != "blocking" and ir.is_in_dialogue(s, e):
                    continue
                if tok.lower() in udict_low:
                    continue
                # Negation window guard (e.g. "avoid .5 mg", "禁止使用全网最低价")
                win_start = max(ir.body_start, s - 28)
                if _NEGATION_WINDOW_RE.search(masked[win_start:s]):
                    continue
                ln_no = ir.offset_to_line(s)
                col_no = (s - ir.line_starts[ln_no - 1]) + 1
                findings.append({
                    "engine": "cn_lint",
                    "rule": rule["id"],
                    "gate": gate,
                    "severity": rule["severity"],
                    "line": ln_no,
                    "column": col_no,
                    "start_offset": s,
                    "end_offset": e,
                    "match": tok[:80],
                    "message": rule["message"],
                })

    # Machine-local overlay enforcement (blacklist_rules + domain_overrides.forbidden_terms, never stored in public git).
    overlay_warnings: List[Dict[str, str]] = []
    ov = load_overlay()
    if ov:
        for br in (ov.get("blacklist_rules") or ()):
            if not isinstance(br, Mapping):
                continue
            bid = str(br.get("id") or "overlay-blacklist")
            breason = str(br.get("reason") or "Blocked by local overlay blacklist rule.")
            for pat in (br.get("patterns") or ()):
                try:
                    rx = compile_safe_user_regex(str(pat), re.I)
                except ValueError as exc:
                    overlay_warnings.append({"rule": bid, "pattern": str(pat)[:80], "reason": str(exc)})
                    continue
                for m in rx.finditer(masked):
                    if not ir.should_ignore(m.start(), m.end(), bid):
                        ln_no = ir.offset_to_line(m.start())
                        col_no = (m.start() - ir.line_starts[ln_no - 1]) + 1
                        findings.append({
                            "engine": "local_overlay",
                            "rule": bid,
                            "gate": "overlay_blacklist",
                            "severity": "blocking",
                            "line": ln_no,
                            "column": col_no,
                            "start_offset": m.start(),
                            "end_offset": m.end(),
                            "match": m.group(0)[:80],
                            "message": breason,
                        })
        dom_ov = (ov.get("domain_overrides") or {}).get(domain_id) or (ov.get("domain_overrides") or {}).get(prof["id"]) or {}
        if isinstance(dom_ov, Mapping):
            for term in (dom_ov.get("forbidden_terms") or ()):
                t = str(term).strip()
                if not t:
                    continue
                idx = masked.find(t, ir.body_start)
                while idx != -1:
                    if not ir.should_ignore(idx, idx + len(t), "overlay-forbidden-term") and t.lower() not in udict_low:
                        ln_no = ir.offset_to_line(idx)
                        col_no = (idx - ir.line_starts[ln_no - 1]) + 1
                        findings.append({
                            "engine": "local_overlay",
                            "rule": "overlay-forbidden-term",
                            "gate": "overlay_domain",
                            "severity": "review_required",
                            "line": ln_no,
                            "column": col_no,
                            "start_offset": idx,
                            "end_offset": idx + len(t),
                            "match": t,
                            "message": f"Term '{t}' is disallowed by local overlay for '{domain_id}'.",
                        })
                    idx = masked.find(t, idx + max(1, len(t)))

    blocking = sum(1 for f in findings if f["severity"] == "blocking")
    review = sum(1 for f in findings if f["severity"] == "review_required")
    advisory = sum(1 for f in findings if f["severity"] == "advisory")
    passed = (blocking == 0 and review == 0) if strict_review else (blocking == 0)
    return {
        "ok": True,
        "status": "ok",
        "profile_id": prof["id"],
        "domain_id": domain_id,
        "passed": passed,
        "strict_review": strict_review,
        "blocking_count": blocking,
        "review_count": review,
        "advisory_count": advisory,
        "overlay_warnings": overlay_warnings,
        "metrics": dict(ir.metrics),
        "findings": findings,
    }


def audit_aigc_fp_risk(text: str, *, doc_ir: Optional[DocumentIR] = None) -> Dict[str, Any]:
    """6-signal structural audit for genuine human CJK drafts facing unreliable AIGC detectors."""
    ir = doc_ir if doc_ir is not None else parse_document(text or "")
    body = ir.masked_raw[ir.body_start :]
    m = ir.metrics
    tmpl_hits = _AIGC_ZH_TMPL_RE.findall(body)
    crutch_hits = _AIGC_CRUTCH_RE.findall(body)
    passive_hits = _AIGC_PASSIVE_RE.findall(body)
    triple_hits = _AIGC_TRIPLE_RE.findall(body)
    cv = float(m.get("sentence_cv") or 0.4)
    sc = int(m.get("sentence_count") or 0)
    plen = [len(p[2]) for p in ir.paragraphs if len(p[2]) >= 20]
    para_cv = 1.0
    if len(plen) >= 4:
        mu = sum(plen) / len(plen)
        para_cv = round(math.sqrt(sum((x - mu) ** 2 for x in plen) / (len(plen) - 1)) / max(1.0, mu), 3)

    risks: List[Dict[str, Any]] = []
    if len(tmpl_hits) >= 3:
        risks.append({"code": "aigc-fp-rigid-enumeration", "severity": "review_required", "hits": tmpl_hits[:8], "message": f"{len(tmpl_hits)} rigid enumeration signposts ('首先/其次/综上所述')."})
    if sc >= 5 and cv < 0.28:
        risks.append({"code": "aigc-fp-uniform-sentence-rhythm", "severity": "review_required", "sentence_cv": cv, "message": f"Sentence length CV={cv:.2f} (<0.28 across {sc} sentences)."})
    if len(plen) >= 4 and para_cv < 0.22:
        risks.append({"code": "aigc-fp-uniform-paragraph-blocks", "severity": "advisory", "para_cv": para_cv, "message": f"Uniform paragraph block CV={para_cv:.2f} (<0.22)."})
    if len(crutch_hits) >= 3:
        risks.append({"code": "aigc-fp-transition-crutches", "severity": "advisory", "hits": crutch_hits[:6], "message": f"{len(crutch_hits)} stock transition crutches."})
    if len(triple_hits) >= 3:
        risks.append({"code": "aigc-fp-parallel-triplets", "severity": "advisory", "count": len(triple_hits), "message": f"{len(triple_hits)} parallel 3-item lists ('A、B 以及 C')."})
    if len(passive_hits) >= 4:
        risks.append({"code": "aigc-fp-nominalized-passive", "severity": "advisory", "count": len(passive_hits), "message": f"{len(passive_hits)} bureaucratic nominalizations ('进行了.../实现了...')."})

    level = "high" if sum(1 for r in risks if r["severity"] == "review_required") >= 2 or len(risks) >= 3 else ("medium" if risks else "low")
    return {
        "ok": True,
        "false_positive_risk": level,
        "sentence_cv": cv,
        "paragraph_cv": para_cv,
        "signals_triggered": len(risks),
        "risks": risks,
    }


def build_origin_proof_bundle(
    doc_id: str,
    current_text: str,
    *,
    trail_events: Sequence[Mapping[str, Any]] = (),
    snapshots: Sequence[Mapping[str, Any]] = (),
    source_notes: Sequence[Mapping[str, Any]] = (),
    out_zip: Optional[Path] = None,
) -> Dict[str, Any]:
    """Assemble verifiable Human Origin Proof ZIP (hash-chained edit trail, dated snapshots, source notes)."""
    now_iso = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    doc_sha = hashlib.sha256((current_text or "").encode("utf-8")).hexdigest()
    snaps = []
    prev_n = 0
    for i, sn in enumerate(snapshots, 1):
        stxt = str(sn.get("text") or "")
        snaps.append({"index": i, "timestamp": str(sn.get("timestamp") or ""), "chars": len(stxt), "char_delta": len(stxt) - prev_n, "sha256": hashlib.sha256(stxt.encode("utf-8")).hexdigest()[:16]})
        prev_n = len(stxt)
    manifest = {
        "schema": "writehub-origin-proof/v2",
        "doc_id": doc_id,
        "generated_at": now_iso,
        "current_text_sha256": doc_sha,
        "trail_events_count": len(trail_events),
        "snapshots_count": len(snaps),
        "source_notes_count": len(source_notes),
        "snapshots": snaps,
        "trail_events": [dict(e) for e in trail_events],
    }
    m_json = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    b_sha = hashlib.sha256(m_json.encode("utf-8")).hexdigest()[:16]
    if out_zip is not None:
        out_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("origin_manifest.json", m_json)
            zf.writestr("current_draft.md", current_text or "")
            for i, sn in enumerate(snapshots, 1):
                zf.writestr(f"snapshots/snap_{i:02d}.md", str(sn.get("text") or ""))
            for i, nt in enumerate(source_notes, 1):
                zf.writestr(f"sources/note_{i:02d}.md", str(nt.get("content") or ""))
    return {"ok": True, "doc_id": doc_id, "bundle_sha256": b_sha, "out_zip": str(out_zip) if out_zip else "", "manifest": manifest}


__all__ = ["audit_aigc_fp_risk", "build_origin_proof_bundle", "lint_cn_and_vertical"]
