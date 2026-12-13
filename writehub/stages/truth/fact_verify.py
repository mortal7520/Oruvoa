"""Data-bound prose ({{csv/json/kv}}), 5-state atomic claim verifier & multi-compressor disagreement audit."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from ...kernel.manifest import is_module_enabled
from ...kernel.store import WriteHubStore, kb_root_id

_BIND_RE = re.compile(r"\{\{\s*(csv|json|kv)\s*:\s*([^#}\s]+)#([^}]+)\}\}")
_NUM_RE = re.compile(
    r"(?:(?P<pre_cur>[€$¥£])\s*)?(?:(?<![A-Za-z0-9])(?P<sign>[+-]))?(?P<num>\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)"
    r"\s*(?P<unit>%|％|(?:ms|us|seconds?|sec|minutes?|min|hours?|hr|KB|MB|GB|TB|EUR|USD|CNY|users?|nodes?|s|x)(?![A-Za-z])|秒|分钟|小时|倍|万|亿|元|美元|人|个节点)?",
    re.I,
)
_HTTP_NUM_RE = re.compile(r"\bHTTP\s+(\d{3})\b", re.I)
_NEG_RE = re.compile(r"(?:未|并非|没有|不支持|禁止|不能|无法|失败率|(?<![零无未不没])宕机|\b(?:not|no(?!-op)|never|cannot|can't|without|unsupported|fails? to|does not|did not|failure)\b)", re.I)
_POS_ANT_PAIRS: Tuple[Tuple[re.Pattern[str], re.Pattern[str]], ...] = (
    (re.compile(r"(?:通过率|成功率|pass(?:ed)?\s+rate)", re.I), re.compile(r"(?:失败率|错误率|fail(?:ure)?\s+rate)", re.I)),
    (re.compile(r"(?:零宕机|无宕机|zero\s+downtime)", re.I), re.compile(r"(?:导致.{0,6}宕机|节点宕机|outage|downtime)", re.I)),
    (re.compile(r"(?:上升|上涨|增长|增加|提升|提高|\b(?:increas(?:e[sd]?|ing)|ros?e|ris(?:es?|ing)|grew|grow(?:s|ing)?|higher|up\s+by)\b)", re.I), re.compile(r"(?:下降|下跌|减少|降低|缩短|骤降|\b(?:decreas(?:e[sd]?|ing)|drop(?:ped|s|ping)?|reduc(?:e[sd]?|ing)|fell|cut\s+by|lower|down\s+by)\b)", re.I)),
)
_CAVEAT_RE = re.compile(r"(?:仅在|仅限|仅适用于|仅支持|除了|除非|前提是|在.{0,10}条件下|不适用于|\b(?:only on|only when|only if|except|unless|provided that|caveat|limited to|excluding)\b)", re.I)
_FACT_CUE_RE = re.compile(r"(?:\d+|支持|兼容|通过|达成|降低|提升|采用|基于|包含|集成|高于|优于|快于|超过|\b(?:supports?|requires?|reduces?|increases?|achieves?|passes?|uses?|runs? on|compatible|provides?|delivers?|beats?|outperforms?|faster|higher|dropped|reached|served|fee)\b)", re.I)
_OPINION_RE = re.compile(r"(?:^(?:我觉得|我认为|或许|也许|欢迎|谢谢)|\b(?:in my opinion|i think|maybe|perhaps|thanks for reading)\b|[？?]\s*$)", re.I)
_AMBIG_RE = re.compile(r"(?:^(?:它|这|该方案|they|it|this)\s+(?:可能|似乎|大概|might|could|seems)\b)", re.I)
_COMP_EN_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9_.-]{1,24})\s+(?:is\s+)?(?:faster\s+than|beats?|outperforms?|exceeds?|higher\s+than)\s+([A-Za-z][A-Za-z0-9_.-]{1,24})\b", re.I)
_COMP_ZH_RE = re.compile(r"([A-Za-z0-9\u4e00-\u9fff]{2,12})(?:明显|显著|大幅)?(?:高于|优于|快于|超过|领先于)([A-Za-z0-9\u4e00-\u9fff]{2,12})")
_TOK_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{1,}|[\u4e00-\u9fff]{2,}")
_STOP = frozenset({"the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "have", "has", "into", "our", "your", "in", "on", "of", "to", "is", "an", "a", "我们", "这个", "那个", "可以", "进行", "通过"})

_UNIT_MAP: Dict[str, Tuple[str, float]] = {
    "us": ("time_s", 1e-6), "ms": ("time_s", 1e-3), "s": ("time_s", 1.0), "sec": ("time_s", 1.0), "second": ("time_s", 1.0), "seconds": ("time_s", 1.0), "秒": ("time_s", 1.0),
    "min": ("time_s", 60.0), "minute": ("time_s", 60.0), "minutes": ("time_s", 60.0), "分钟": ("time_s", 60.0),
    "hr": ("time_s", 3600.0), "hour": ("time_s", 3600.0), "hours": ("time_s", 3600.0), "小时": ("time_s", 3600.0),
    "kb": ("bytes", 1024.0), "mb": ("bytes", 1024.0 ** 2), "gb": ("bytes", 1024.0 ** 3), "tb": ("bytes", 1024.0 ** 4),
    "%": ("ratio", 0.01), "％": ("ratio", 0.01), "万": ("count", 1e4), "亿": ("count", 1e8),
    "x": ("mult", 1.0), "倍": ("mult", 1.0),
    "€": ("eur", 1.0), "eur": ("eur", 1.0), "$": ("usd", 1.0), "usd": ("usd", 1.0), "美元": ("usd", 1.0), "¥": ("cny", 1.0), "cny": ("cny", 1.0), "元": ("cny", 1.0),
    "user": ("users", 1.0), "users": ("users", 1.0), "人": ("count", 1.0),
}


def _tokens(text: str) -> Set[str]:
    out: Set[str] = set()
    for m in _TOK_RE.finditer(text or ""):
        t = m.group(0).lower()
        if t in _STOP:
            continue
        if len(t) >= 4 and all("\u4e00" <= c <= "\u9fff" for c in t):
            for i in range(len(t) - 1):
                out.add(t[i : i + 2])
        else:
            out.add(t)
    return out


def _parse_nums(text: str) -> List[Dict[str, Any]]:
    http_spans = [(m.start(1), m.end(1)) for m in _HTTP_NUM_RE.finditer(text or "")]
    out: List[Dict[str, Any]] = []
    for m in _NUM_RE.finditer(text or ""):
        ns, ne = m.start("num"), m.end("num")
        is_http = any(s <= ns and ne <= e for s, e in http_spans)
        sign = m.group("sign") or ""
        raw_num = m.group("num").replace(",", "")
        raw_unit = (m.group("unit") or "").strip()
        pre_cur = (m.group("pre_cur") or "").strip().lower()
        unit = "" if raw_unit == "US" else (raw_unit or pre_cur).lower()
        try:
            val = float(raw_num) * (-1.0 if sign == "-" else 1.0)
        except ValueError:
            continue
        if is_http:
            dim, cval = "http_status", val
        elif unit in _UNIT_MAP:
            dim, scale = _UNIT_MAP[unit]
            cval = val * scale
            if pre_cur in _UNIT_MAP and unit in ("万", "亿"):
                dim = _UNIT_MAP[pre_cur][0]
        else:
            dim, cval = "count", val
        out.append({"raw": m.group(0).strip(), "sign": sign, "unit": unit, "dim": dim, "val": cval})
    return out


def _nums_match(cn: Mapping[str, Any], ev_nums: Sequence[Mapping[str, Any]], ratio_pool: Sequence[Mapping[str, Any]]) -> Optional[bool]:
    # Explicit sign check (+20% vs -20% must contradict).
    cdim, cval, csign = cn["dim"], cn["val"], cn["sign"]
    # Derived multiplier check (e.g. 120ms -> 15ms = 8x speedup) strictly within topic-scoped ratio_pool (never unrelated cards).
    if cdim == "mult" and cval > 0:
        direct_mult = [e for e in ev_nums if e["dim"] == "mult"]
        if any(math.isclose(cval, e["val"], rel_tol=0.02) for e in direct_mult):
            return True
        same_dim_groups: Dict[str, List[float]] = {}
        for en in ratio_pool:
            if en["val"] > 0 and en["dim"] != "mult":
                same_dim_groups.setdefault(en["dim"], []).append(en["val"])
        ratios: List[float] = []
        for vals in same_dim_groups.values():
            for i in range(len(vals)):
                for j in range(i + 1, len(vals)):
                    hi, lo = max(vals[i], vals[j]), min(vals[i], vals[j])
                    if lo > 0:
                        ratios.append(hi / lo)
        if ratios:
            return any(math.isclose(cval, r, rel_tol=0.03) for r in ratios)

    # HTTP status code never matches user/count claims.
    compatible_ev = [e for e in ev_nums if e["dim"] == cdim or (cdim in ("count", "users") and e["dim"] in ("count", "users"))]
    if not compatible_ev:
        if cdim in ("users", "count") and any(e["dim"] == "http_status" for e in ev_nums):
            return False
        return None
    for en in compatible_ev:
        if csign and en["sign"] and csign != en["sign"]:
            continue
        if cdim == "http_status":
            if int(round(cval)) == int(round(en["val"])):
                return True
            continue
        if math.isclose(cval, en["val"], rel_tol=0.02, abs_tol=1e-6):
            return True
    return False


_STANDALONE_NEG_STEMS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("unsupported", ("support",)),
    ("failure", ("pass", "succeed", "success", "ok")),
    ("宕机", ("正常", "稳定", "运行", "可用", "零宕机", "无宕机")),
)


def _negated_scope_overlaps(neg_seg: str, other_seg: str) -> bool:
    """Return True when the predicate/object negated in neg_seg actually appears in other_seg."""
    other_low = other_seg.lower()
    other_toks = _tokens(other_seg)
    for m in _NEG_RE.finditer(neg_seg):
        neg_word = m.group(0).strip().lower()
        tail = re.split(r"[，,。！？!?;；]|\b(?:in|on|at|for|during|under|when|while|with|by)\b", neg_seg[m.end() : m.end() + 40], maxsplit=1, flags=re.I)[0]
        tail_toks = _tokens(tail)
        if not tail_toks:
            for nw, stems in _STANDALONE_NEG_STEMS:
                if nw in neg_word and any(st in other_low for st in stems):
                    return True
            continue
        matched = 0
        for tk in tail_toks:
            if tk in other_toks or (len(tk) >= 4 and tk[:4] in other_low):
                matched += 1
        if matched == len(tail_toks):
            return True
    return False


def _polarity_conflict(claim_seg: str, ev_seg: str) -> bool:
    for pos_re, neg_re in _POS_ANT_PAIRS:
        if (pos_re.search(claim_seg) and neg_re.search(ev_seg)) or (neg_re.search(claim_seg) and pos_re.search(ev_seg)):
            return True
    c_neg = bool(_NEG_RE.search(claim_seg))
    e_neg = bool(_NEG_RE.search(ev_seg))
    if c_neg == e_neg:
        return False
    return _negated_scope_overlaps(claim_seg, ev_seg) if c_neg else _negated_scope_overlaps(ev_seg, claim_seg)


_TRANSITION_NUM_RE = re.compile(
    r"(?:(?:from|从)\s*\d+(?:[.,]\d+)?\s*[A-Za-z%％]*\s*(?:to|至|降到|降至|降低到|降低至|下降到|下降至|升至|升到|上升到|上升至|提升至|提升到|增长到|增长至|缩短至|缩短到)了?\s*\d+|between\s+\d+\s+and\s+\d+)",
    re.I,
)
_APPOSITIVE_RATIO_RE = re.compile(r"^(?:an?\s+|约|高达|带来|实现|即)?\d+(?:\.\d+)?\s*(?:x|倍)\b", re.I)


def _same_clause_wording(a: str, b: str) -> bool:
    return (a or "").strip() == (b or "").strip()


def _split_clauses(text: str) -> List[Tuple[int, str]]:
    """Split text into verifiable claims while keeping conditional caveat & appositive ratio clauses attached."""
    out: List[Tuple[int, str]] = []
    for ln_no, raw_ln in enumerate((text or "").replace("\r\n", "\n").splitlines(), start=1):
        st = raw_ln.strip()
        if not st or st.startswith(("#", "```", "---", "<!--")):
            continue
        # Sentence-level split first; only split on commas when neither side carries a caveat/contrast marker.
        for sent in re.split(r"[。！？!?；;]+|\.(?=\s|$)", st):
            s = sent.strip()
            if len(s) < 4:
                continue
            if _CAVEAT_RE.search(s):
                out.append((ln_no, s))
                continue
            parts = [p.strip() for p in re.split(r"，+|(?<!\d),(?!\d)", s) if len(p.strip()) >= 4]
            if len(parts) <= 1 or any(len(p) < 8 for p in parts):
                out.append((ln_no, s))
            else:
                merged: List[str] = []
                for p in parts:
                    if merged and _APPOSITIVE_RATIO_RE.search(p):
                        merged[-1] = f"{merged[-1]}, {p}"
                    else:
                        merged.append(p)
                for p in merged:
                    out.append((ln_no, p))
    return out


def verify_claims(
    draft_text: str,
    evidence_text: str = "",
    *,
    kb_dir: Optional[Path] = None,
    store: Optional[WriteHubStore] = None,
    kb_query_fn: Optional[Callable[..., Dict[str, Any]]] = None,
    allow_kb: Optional[bool] = None,
    scope_keywords: Sequence[str] = (),
    use_local_llm: bool = False,
) -> Dict[str, Any]:
    """5-state atomic claim verifier with evidence quote attribution, scoped numeric checking & optional local-LLM NLI."""
    if not is_module_enabled("stages.truth"):
        return {"ok": True, "status": "detached", "passed": True, "counts": {}, "claims": []}

    combined_ev = evidence_text or ""
    kb_allowed = is_module_enabled("stages.knowledge") if allow_kb is None else bool(allow_kb)
    if kb_dir is not None and kb_allowed and not combined_ev.strip():
        q_tokens = " ".join(list(_tokens(draft_text or ""))[:24]) or (draft_text or "")[:240]
        if kb_query_fn is not None:
            q = kb_query_fn(kb_dir, q_tokens, limit=6, store=store)
            hits = q.get("hits") or ()
        elif store is not None:
            hits = store.search_kb_fts(q_tokens, limit=6, kb_id=kb_root_id(kb_dir))
        else:
            hits = ()
        kb_parts = [f"[{h['rel_path']}]\n{h.get('excerpt', '')}" for h in hits]
        if kb_parts:
            combined_ev = "\n\n".join(kb_parts)

    ev_cards: List[Dict[str, Any]] = []
    all_ev_nums: List[Dict[str, Any]] = []
    for ln_no, seg in _split_clauses(combined_ev):
        nums = _parse_nums(seg)
        toks = _tokens(seg)
        if not nums and len(toks) < 2:
            continue
        all_ev_nums.extend(nums)
        m_cav = _CAVEAT_RE.search(seg)
        ev_cards.append({
            "card_id": f"E{len(ev_cards) + 1:02d}",
            "line": ln_no,
            "text": seg,
            "tokens": toks,
            "nums": nums,
            "comps": [(m.group(1).lower(), m.group(2).lower()) for rx in (_COMP_EN_RE, _COMP_ZH_RE) for m in rx.finditer(seg)],
            "caveat": m_cav.group(0) if m_cav else "",
        })

    scope_set = {k.strip().lower() for k in scope_keywords if str(k).strip()}
    counts = {"SUPPORTED": 0, "PARTIALLY_SUPPORTED": 0, "CONTRADICTED": 0, "UNVERIFIED": 0, "ABSTAINED": 0}
    claims: List[Dict[str, Any]] = []
    caveat_warnings: List[Dict[str, Any]] = []

    for ln_no, seg in _split_clauses(draft_text):
        c_toks = _tokens(seg)
        c_nums = _parse_nums(seg)
        c_comps = [(m.group(1).lower(), m.group(2).lower()) for rx in (_COMP_EN_RE, _COMP_ZH_RE) for m in rx.finditer(seg)]
        needs_review = False
        if _OPINION_RE.search(seg) and not c_nums:
            verdict, reason, best = "ABSTAINED", "Non-factual opinion or question.", None
        elif _AMBIG_RE.search(seg) and not c_nums:
            verdict, reason, best = "ABSTAINED", "Ambiguous/unanchored pronoun claim (Claimify abstention).", None
        elif scope_set and not (c_toks & scope_set) and not c_nums:
            verdict, reason, best = "ABSTAINED", "Outside declared scope_keywords.", None
        elif not _FACT_CUE_RE.search(seg) and not c_nums:
            verdict, reason, best = "ABSTAINED", "No verifiable factual assertion.", None
        else:
            best, best_score = None, 0.0
            for card in ev_cards:
                if not c_toks or not card["tokens"]:
                    continue
                inter = c_toks & card["tokens"]
                # Score by exact entity/token overlap; distinguish shared prefix vs distinguishing tokens.
                ov = len(inter) / max(1, min(len(c_toks), len(card["tokens"])))
                if len(inter) == len(c_toks) and len(c_toks) >= 2:
                    ov += 0.25
                if ov > best_score:
                    best_score, best = ov, card
            if best is None or best_score < 0.25:
                verdict, reason, best = "UNVERIFIED", "No topically aligned evidence card found.", None

            if best is not None:
                swapped = any((b, a) in best["comps"] and (a, b) not in best["comps"] for a, b in c_comps)
                # Pool numbers ONLY across topic-related evidence cards (prevents cross-document unrelated number false positives).
                topic_cards = [c for c in ev_cards if (c_toks & c["tokens"])]
                topic_nums = [n for c in topic_cards for n in c["nums"]]
                scoped_ratio_pool = topic_nums if topic_nums else best["nums"]
                if c_nums and _TRANSITION_NUM_RE.search(seg):
                    num_checks = [_nums_match(cn, topic_nums or best["nums"], scoped_ratio_pool) for cn in c_nums]
                else:
                    num_checks = [_nums_match(cn, best["nums"], scoped_ratio_pool) for cn in c_nums] if c_nums else []
                if num_checks and all(x is None for x in num_checks) and topic_nums:
                    num_checks = [_nums_match(cn, topic_nums, topic_nums) for cn in c_nums]
                if swapped:
                    verdict, reason = "CONTRADICTED", f"Entity comparative reversed vs {best['card_id']}."
                elif any(x is False for x in num_checks):
                    verdict, reason = "CONTRADICTED", f"Numeric/unit conflict against {best['card_id']} (L{best['line']})."
                elif _polarity_conflict(seg, best["text"]):
                    verdict, reason = "CONTRADICTED", f"Polarity/antonym conflict against {best['card_id']} (L{best['line']})."
                elif num_checks and any(x is None for x in num_checks) and any(x is True for x in num_checks):
                    verdict, reason = "PARTIALLY_SUPPORTED", f"Partially aligned with {best['card_id']}; some numbers unverified."
                elif num_checks and all(x is None for x in num_checks):
                    verdict, reason = "UNVERIFIED", "Numeric assertion has no matching unit in evidence."
                else:
                    verdict = "SUPPORTED"
                    if best["caveat"] and not _CAVEAT_RE.search(seg):
                        caveat_warnings.append({"line": ln_no, "card_id": best["card_id"], "missing_caveat": best["caveat"]})
                    if _same_clause_wording(seg, best["text"]):
                        reason = f"Verified against {best['card_id']} (L{best['line']})."
                    else:
                        needs_review = True
                        reason = f"Only deterministic checks passed against {best['card_id']} (L{best['line']}); wording differs and needs semantic review."

        used_llm = False
        if use_local_llm and verdict == "UNVERIFIED" and combined_ev.strip():
            from ...connectors.local_gpu import call_local_llm
            nli = call_local_llm(f"Evidence:\n{combined_ev}\n\nClaim: {seg}\nRespond ONLY with SUPPORTED, CONTRADICTED, or UNVERIFIED.", system="Strict factual NLI judge.")
            raw_tok = str(nli.get("content") or "").strip().upper().split()[0] if nli.get("ok") and nli.get("content") else ""
            tok_v = re.sub(r"[^A-Z]", "", raw_tok)
            if tok_v in ("SUPPORTED", "CONTRADICTED"):
                verdict, reason, used_llm = tok_v, f"Verified via loopback local LLM NLI ({tok_v}).", True
        counts[verdict] += 1
        claims.append({
            "line": ln_no,
            "claim": seg[:160],
            "verdict": verdict,
            "reason": reason,
            "evidence_card_id": best["card_id"] if best else "",
            "evidence_line": best["line"] if best else 0,
            "evidence_quote": best["text"][:160] if best else "",
            "needs_semantic_review": needs_review,
            "via_local_llm": used_llm,
        })

    passed = counts["CONTRADICTED"] == 0 and counts["UNVERIFIED"] == 0
    return {
        "ok": True,
        "passed": passed,
        "needs_semantic_review": any(c["needs_semantic_review"] for c in claims),
        "verification_mode": "local_llm+deterministic" if any(c["via_local_llm"] for c in claims) else "deterministic",
        "cards_count": len(ev_cards),
        "counts": counts,
        "caveat_warnings": caveat_warnings,
        "claims": claims,
    }


def _resolve_confined(base_dir: Path, rel: str) -> Path:
    root = Path(base_dir).resolve()
    cand = (root / rel.strip()).resolve()
    if cand != root and root not in cand.parents:
        raise ValueError(f"Data binding path escapes base_dir: {rel}")
    if not cand.is_file():
        raise FileNotFoundError(f"Bound data file not found: {rel}")
    return cand


def _eval_binding(kind: str, fp: Path, expr: str) -> str:
    if kind == "csv":
        params = dict(kv.split("=", 1) for kv in expr.split(",") if "=" in kv)
        col = params.get("col", "").strip()
        with fp.open("r", encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        if "where" in params and ":" in params["where"]:
            wk, wv = params["where"].split(":", 1)
            rows = [r for r in rows if str(r.get(wk.strip(), "")).strip() == wv.strip()]
        if not rows or not col:
            raise ValueError(f"CSV query returned 0 rows or missing col: {expr}")
        agg = params.get("agg", "").strip().lower()
        if agg:
            vals = [float(str(r[col]).strip().rstrip("%")) for r in rows if r.get(col) not in (None, "")]
            if agg == "count":
                return str(len(vals))
            if not vals:
                raise ValueError(f"CSV agg '{agg}' has 0 numeric values in column '{col}'.")
            if agg == "sum":
                return f"{sum(vals):g}"
            if agg == "mean":
                return f"{round(sum(vals) / len(vals), 3):g}"
            if agg == "min":
                return f"{min(vals):g}"
            if agg == "max":
                return f"{max(vals):g}"
            raise ValueError(f"Unsupported agg: {agg}")
        row_i = int(params.get("row", "0"))
        if row_i < 0 or row_i >= len(rows) or col not in rows[row_i]:
            raise ValueError(f"CSV row/col not found: row={row_i}, col={col}")
        return str(rows[row_i][col]).strip()
    if kind == "json":
        cur: Any = json.loads(fp.read_text(encoding="utf-8-sig"))
        for part in (p.strip() for p in expr.split(".") if p.strip()):
            cur = cur[int(part)] if isinstance(cur, list) else cur[part]
        return json.dumps(cur, ensure_ascii=False) if isinstance(cur, (dict, list)) else str(cur)
    for ln in fp.read_text(encoding="utf-8-sig").splitlines():
        if "=" in ln and not ln.strip().startswith("#"):
            k, v = ln.split("=", 1)
            if k.strip() == expr.strip():
                return v.strip().strip('"').strip("'")
    raise ValueError(f"KV key '{expr}' not found")


def compile_data_bound_prose(markdown_text: str, *, base_dir: Path, strict: bool = True) -> Dict[str, Any]:
    """Compile {{csv:...}}, {{json:...}}, {{kv:...}} placeholders with SHA-256 and positional context receipts."""
    root = Path(base_dir).resolve()
    src = markdown_text or ""
    bindings: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    out_parts: List[str] = []
    pos = 0
    cur_len = 0

    for m in _BIND_RE.finditer(src):
        before = src[pos : m.start()]
        out_parts.append(before)
        cur_len += len(before)
        kind, rel, expr = m.group(1).lower(), m.group(2).strip(), m.group(3).strip()
        try:
            fp = _resolve_confined(root, rel)
            val = _eval_binding(kind, fp, expr)
            b_start = cur_len
            b_end = cur_len + len(val)
            out_parts.append(val)
            cur_len = b_end
            bindings.append({
                "binding_id": f"B{len(bindings) + 1:02d}",
                "kind": kind,
                "source_rel": fp.relative_to(root).as_posix(),
                "expr": expr,
                "value": val,
                "start": b_start,
                "end": b_end,
                "source_sha256": hashlib.sha256(fp.read_bytes()).hexdigest()[:16],
            })
        except Exception as exc:
            errors.append({"placeholder": m.group(0), "error": str(exc)})
            if strict:
                raise
            out_parts.append(m.group(0))
            cur_len += len(m.group(0))
        pos = m.end()
    out_parts.append(src[pos:])
    rendered = "".join(out_parts)
    for b in bindings:
        s, e = int(b["start"]), int(b["end"])
        b["prefix"] = rendered[max(0, s - 16) : s]
        b["suffix"] = rendered[e : min(len(rendered), e + 16)]
    return {"ok": not errors, "passed": not errors, "bindings_count": len(bindings), "bindings": bindings, "errors": errors, "rendered_text": rendered}


def _bound_value_present(rendered_text: str, b: Mapping[str, Any], old: str) -> bool:
    if not old:
        return True
    s = b.get("start")
    e = b.get("end")
    prefix = str(b.get("prefix") or "")
    suffix = str(b.get("suffix") or "")
    if s is not None and e is not None:
        si, ei = int(s), int(e)
        if 0 <= si <= ei <= len(rendered_text) and rendered_text[si:ei] == old:
            # Verify numeric/token boundaries so '12' edited to '120' fails even if prefix stayed at si.
            if old[-1].isalnum() and ei < len(rendered_text) and rendered_text[ei].isalnum() and not (suffix and suffix[0] == rendered_text[ei]):
                return False
            if old[0].isalnum() and si > 0 and rendered_text[si - 1].isalnum() and not (prefix and prefix[-1] == rendered_text[si - 1]):
                return False
            return True
    if prefix or suffix:
        if (prefix + old + suffix) in rendered_text:
            return True
    # Strict token-boundary fallback when prose shifted or legacy receipt lacks offsets.
    pat = re.escape(old)
    if old[0].isalnum():
        pat = r"(?<![0-9A-Za-z_.])" + pat
    if old[-1].isalnum():
        pat = pat + r"(?![0-9A-Za-z_.])"
    return bool(re.search(pat, rendered_text))


def check_bound_prose_drift(rendered_text: str, bindings: Sequence[Mapping[str, Any]], *, base_dir: Path) -> Dict[str, Any]:
    """Verify live CSV/JSON/KV values still match compiled prose at their bound positions."""
    if not bindings:
        raise ValueError("check_bound_prose_drift requires at least 1 binding receipt.")
    root = Path(base_dir).resolve()
    drifts: List[Dict[str, Any]] = []
    for b in bindings:
        try:
            fp = _resolve_confined(root, str(b["source_rel"]))
            live = _eval_binding(str(b["kind"]), fp, str(b["expr"]))
        except (KeyError, IndexError, TypeError, ValueError, FileNotFoundError) as exc:
            err = f"Missing binding field: {exc}" if isinstance(exc, KeyError) else str(exc)
            drifts.append({"code": "data-binding-eval-error", "severity": "blocking", "source_rel": str(b.get("source_rel", "")), "error": err})
            continue
        old = str(b.get("value", ""))
        if live != old:
            drifts.append({"code": "data-binding-value-drift", "severity": "blocking", "source_rel": b["source_rel"], "bound": old, "live": live})
        elif old and not _bound_value_present(rendered_text, b, old):
            drifts.append({"code": "data-binding-missing-in-prose", "severity": "review_required", "source_rel": b["source_rel"], "bound": old})
    return {"ok": True, "passed": not drifts, "checked": len(bindings), "drifts": drifts}


def audit_summary_disagreement(source_text: str, summaries: Sequence[str]) -> Dict[str, Any]:
    """Multi-compressor disagreement audit (arXiv:2606.29251): detect caveat drops or conflicting verdicts across >=2 summaries."""
    if len(summaries) < 2:
        return {"ok": False, "passed": False, "summaries_checked": len(summaries), "decision_flip": False, "caveat_dropped_indices": [], "reports": [], "error": "Require >= 2 summaries for disagreement audit."}
    src_caveats = [m.group(0) for m in _CAVEAT_RE.finditer(source_text or "")]
    reports = [verify_claims(s, source_text) for s in summaries]
    dropped = [i for i, s in enumerate(summaries) if src_caveats and not _CAVEAT_RE.search(s or "")]
    polarities = [bool(_NEG_RE.search(s or "")) for s in summaries]
    decision_flip = len(set(polarities)) > 1 if len(summaries) >= 2 else False
    passed = (not decision_flip) and (not dropped) and all(r["passed"] for r in reports)
    return {"ok": True, "passed": passed, "summaries_checked": len(summaries), "decision_flip": decision_flip, "caveat_dropped_indices": dropped, "reports": reports}


__all__ = ["audit_summary_disagreement", "check_bound_prose_drift", "compile_data_bound_prose", "verify_claims"]
