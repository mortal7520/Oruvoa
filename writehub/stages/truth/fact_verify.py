"""Data-bound prose ({{csv/json/kv}}), 5-state atomic claim verifier & multi-compressor disagreement audit."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from collections import Counter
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
_AFTER_TOK_RE = re.compile(r"\s*([A-Za-z][A-Za-z0-9_-]+)")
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
    src = text or ""
    http_spans = [(m.start(1), m.end(1)) for m in _HTTP_NUM_RE.finditer(src)]
    out: List[Dict[str, Any]] = []
    for m in _NUM_RE.finditer(src):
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
        bare = not (unit or pre_cur or is_http)
        prev_c = src[ns - 1] if ns > 0 else ""
        next_c = src[ne] if ne < len(src) else ""
        embedded_id = (
            (prev_c.isascii() and (prev_c.isalpha() or prev_c == "_"))
            or (bare and prev_c == "-" and ns >= 2 and src[ns - 2].isascii() and src[ns - 2].isalpha())
            or (bare and next_c.isascii() and (next_c.isalpha() or next_c == "_"))
        )
        m_after = _AFTER_TOK_RE.match(src, ne)
        after_tok = m_after.group(1).lower() if m_after else ""
        if after_tok in _STOP:
            after_tok = ""
        out.append({
            "raw": m.group(0).strip(),
            "sign": sign,
            "unit": unit,
            "dim": dim,
            "val": cval,
            "embedded_id": embedded_id,
            "after_tok": after_tok,
        })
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
_NEG_TAIL_SPLIT_RE = re.compile(r"[，,。！？!?;；]|\b(?:in|on|at|for|during|under|when|while|with|by)\b", re.I)
_POSS_NO_RE = re.compile(r"\b(?:has|have|had)\s+no(?!-op)\b", re.I)
_POS_REQ_RE = re.compile(r"(?<!n't\s)\brequires?\b(?!\s+no\b)", re.I)


def _tail_matches(tail_toks: Set[str], target_toks: Set[str], target_low: str) -> bool:
    if not tail_toks:
        return False
    return all(tk in target_toks or (len(tk) >= 4 and tk[:4] in target_low) for tk in tail_toks)


def _has_literal_wei_toggle(a: str, b: str) -> bool:
    a_h = re.split(r"[，,]", (a or "").strip(), maxsplit=1)[0].strip().rstrip("。！？!?;；.")
    b_h = re.split(r"[，,]", (b or "").strip(), maxsplit=1)[0].strip().rstrip("。！？!?;；.")
    if not a_h or not b_h or abs(len(a_h) - len(b_h)) != 1:
        return False
    long_s, short_s = (a_h, b_h) if len(a_h) > len(b_h) else (b_h, a_h)
    i = 0
    while i < len(short_s) and long_s[i] == short_s[i]:
        i += 1
    if i >= len(short_s) or long_s[i] != "未":
        return False
    nxt = long_s[i + 1]
    if nxt == "来" or not ("\u4e00" <= nxt <= "\u9fff" or (nxt.isascii() and nxt.isalpha())):
        return False
    return long_s[i + 1 :] == short_s[i:]


def _negated_scope_overlaps(neg_seg: str, other_seg: str) -> bool:
    """Return True when the predicate/object negated in neg_seg actually appears in other_seg."""
    other_low = other_seg.lower()
    other_toks = _tokens(other_seg)
    for m in _NEG_RE.finditer(neg_seg):
        neg_word = m.group(0).strip().lower()
        tail = _NEG_TAIL_SPLIT_RE.split(neg_seg[m.end() : m.end() + 40], maxsplit=1)[0]
        tail_toks = _tokens(tail)
        if not tail_toks:
            for nw, stems in _STANDALONE_NEG_STEMS:
                if nw in neg_word and any(st in other_low for st in stems):
                    return True
            continue
        if _tail_matches(tail_toks, other_toks, other_low):
            return True
    return False


def _is_requirement_vs_missing_resource(claim_seg: str, ev_seg: str) -> bool:
    c_poss, e_poss = _POSS_NO_RE.search(claim_seg), _POSS_NO_RE.search(ev_seg)
    if bool(c_poss) == bool(e_poss):
        return False
    no_seg, no_m, req_seg = (claim_seg, c_poss, ev_seg) if c_poss else (ev_seg, e_poss, claim_seg)
    if _NEG_RE.search(req_seg) or any(m.end() != no_m.end() for m in _NEG_RE.finditer(no_seg)):
        return False
    no_toks = _tokens(_NEG_TAIL_SPLIT_RE.split(no_seg[no_m.end() : no_m.end() + 40], maxsplit=1)[0])
    if not no_toks:
        return False
    for m in _POS_REQ_RE.finditer(req_seg):
        rt = _NEG_TAIL_SPLIT_RE.split(req_seg[m.end() : m.end() + 40], maxsplit=1)[0]
        if _tail_matches(no_toks, _tokens(rt), rt.lower()):
            return True
    return False


def _polarity_conflict(claim_seg: str, ev_seg: str) -> bool:
    if _same_clause_wording(claim_seg, ev_seg):
        return False
    for pos_re, neg_re in _POS_ANT_PAIRS:
        if (pos_re.search(claim_seg) and neg_re.search(ev_seg)) or (neg_re.search(claim_seg) and pos_re.search(ev_seg)):
            return True
    if _has_literal_wei_toggle(claim_seg, ev_seg):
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


_PrefacedCtx = Dict[Tuple[str, str], Tuple[str, str, str, Dict[str, Any], Set[Tuple[str, float]]]]


def _zh_single_qty_item(text: str) -> Optional[Tuple[Dict[str, Any], str, str]]:
    if len(text) < 4 or _APPOSITIVE_RATIO_RE.search(text):
        return None
    nums = _parse_nums(text)
    if len(nums) != 1 or nums[0]["embedded_id"] or nums[0]["dim"] == "mult":
        return None
    m = _NUM_RE.search(text)
    if m is None:
        return None
    ns, ne = m.span("num")
    prefix = text[:ns].strip()
    return (nums[0], prefix, text[ne:].strip()) if _tokens(prefix) else None


def _split_zh_prefaced_clauses(sent: str, prefaced_ctx: Optional[_PrefacedCtx] = None) -> Optional[List[str]]:
    if "，" not in sent or _NEG_RE.search(sent):
        return None
    parts = _zh_comma_parts(sent)
    lead = parts[0] if parts else ""
    if (
        len(parts) < 3
        or len(lead) >= 8
        or not (lead.endswith(("后", "时", "前")) or lead.startswith("按"))
        or _FACT_CUE_RE.search(lead)
        or not (_tokens(lead) and any("\u4e00" <= c <= "\u9fff" for c in lead))
    ):
        return None
    items = [_zh_single_qty_item(p) for p in parts[1:]]
    if any(it is None for it in items) or len({it[0]["dim"] for it in items if it}) != 1:
        return None
    segs = [f"{lead}，{parts[1]}", *parts[2:]]
    if prefaced_ctx is not None:
        sent_vals = {(it[0]["unit"], it[0]["val"]) for it in items if it is not None}
        for seg, it in zip(segs, items):
            if it is not None:
                prefaced_ctx[(sent, seg)] = (lead, it[1], it[2], it[0], sent_vals)
    return segs


_CLAUSE_COMMA = re.compile(r"，+|(?<!\d),(?!\d)")


def _split_clauses(text: str, prefaced_ctx: Optional[_PrefacedCtx] = None) -> List[Tuple[int, str, str, bool]]:
    """Split text into verifiable claims while keeping conditional caveat & appositive ratio clauses attached."""
    out: List[Tuple[int, str, str, bool]] = []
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
                out.append((ln_no, s, s, False))
                continue
            zh_prefaced = _split_zh_prefaced_clauses(s, prefaced_ctx)
            if zh_prefaced is not None:
                for idx, p in enumerate(zh_prefaced):
                    out.append((ln_no, p, s, idx > 0))
                continue
            parts = [p.strip() for p in _CLAUSE_COMMA.split(s) if len(p.strip()) >= 4]
            if len(parts) <= 1 or any(len(p) < 8 for p in parts):
                out.append((ln_no, s, s, False))
            else:
                merged: List[str] = []
                for p in parts:
                    if merged and _APPOSITIVE_RATIO_RE.search(p):
                        merged[-1] = f"{merged[-1]}, {p}"
                    else:
                        merged.append(p)
                for idx, p in enumerate(merged):
                    out.append((ln_no, p, s, idx > 0))
    return out


def _has_real_num(text: str) -> bool:
    return any(not n["embedded_id"] for n in _parse_nums(text))


def _zh_comma_parts(text: str) -> List[str]:
    return [p.strip() for p in re.split(r"，+", text or "") if p.strip()]


def _paired_count_issue(claim: str, sentence: str, whole: str) -> Optional[str]:
    """A quantity in a neighbouring clause does not support a different action."""
    if not _CLAUSE_COMMA.search(sentence) or _same_clause_wording(claim, sentence):
        return None

    def count(part: str) -> Optional[Tuple[str, str, float]]:
        part = re.sub(r'^\s*\{\s*"[^"]+"\s*:\s*"', '', part)
        item = _zh_single_qty_item(part.strip(' “「『"’”」』}'))
        if not item:
            return None
        number, head, tail = item
        if number["dim"] != "count" or number["sign"] or not re.match(r"[\u4e00-\u9fff]", tail):
            return None
        key = head.removeprefix("并").removesuffix("了")
        return (key, tail, number["val"]) if key else None

    parts = [part.strip() for part in _CLAUSE_COMMA.split(sentence)]
    rows = [row for part in parts if (row := count(part))]
    if len(rows) < 2:
        return None
    # Compare actions locally, but keep qualifiers from the original sentence
    # even when the splitter extracted them into a separate segment.
    issues = set()
    bound = False
    local = {part.strip() for part in _CLAUSE_COMMA.split(claim)}
    for part in _CLAUSE_COMMA.split(whole):
        part = part.strip()
        item = count(part)
        if not item:
            nums = _parse_nums(part)
            if nums and part.removeprefix("在") not in parts and part not in parts:
                # Only a standalone rate is an independent measure. Treat
                # other unmatched numeric context as potentially limiting
                # the scope, including unfamiliar time and cohort formats.
                rate = len(nums) == 1 and nums[0]["dim"] == "ratio"
                exact = re.fullmatch(r"(?:\d{4}年|[\u4e00-\u9fff]*[比率]\s*\d+(?:\.\d+)?[%％])", part)
                slot = re.sub(r"\d+(?:\.\d+)?", "#", part)
                matches = [p for p in parts if re.sub(r"\d+(?:\.\d+)?", "#", p) == slot]
                if exact and len(matches) == 1 and not _NEG_RE.search(part):
                    if nums[0]["val"] != _parse_nums(matches[0])[0]["val"]:
                        issues.add("measure" if rate else "scope")
                else:
                    issues.add("unknown" if rate else "unresolved_scope")
            continue
        if part not in local:
            continue
        head, obj, value = item
        peers = [row for row in rows if row[1][0] == obj[0]]
        names = {target for _, target, _ in peers if len(target) > 1}
        values = set()
        inferred = False
        opposite = False
        for i, (key, target, n) in enumerate(peers):
            if target != obj and not (target == obj[0] and names == {obj}):
                continue
            if key != head:
                if (n == value and _NEG_RE.sub("", key) == _NEG_RE.sub("", head)
                        and len(_NEG_RE.findall(key)) + len(_NEG_RE.findall(head)) == 1):
                    opposite = True
                    continue
                actor = head.removesuffix(key)
                if not (i and actor and actor != head and peers[0][0].startswith(actor)):
                    continue
                # The second quantity is explicit. Its subject is not.
                inferred = True
            values.add(n)
        if opposite:
            issues.add("unknown" if values else "polarity")
        elif len(values) != 1 or (value not in values and _NEG_RE.search(head)):
            issues.add("unknown")
        elif inferred:
            issues.add("partial" if value in values else "conditional")
        elif value not in values:
            issues.add("count")
        else:
            bound = True
    if not issues:
        return None
    if "count" in issues:
        return "unknown" if issues.intersection({"scope", "unresolved_scope"}) else "conflict"
    if issues == {"polarity"} or (bound and issues in ({"scope"}, {"measure"})):
        return "conflict"
    if issues == {"partial"}:
        return "partial"
    return "conditional" if issues == {"conditional"} else "unknown"


def _zh_numeric_record_claim(seg: str, sent: str, is_cont: bool, has_real_nums: bool) -> Optional[Tuple[str, Tuple[str, ...]]]:
    if "，" not in sent:
        return None
    sent_parts = _zh_comma_parts(sent)
    if len(sent_parts) < 2 or not _has_real_num(sent_parts[0]):
        return None
    if is_cont:
        return None if has_real_nums else (sent_parts[0], (seg.strip(),))
    if "，" not in seg:
        return None
    seg_parts = _zh_comma_parts(seg)
    features = tuple(p for p in seg_parts[1:] if not _has_real_num(p))
    return (seg_parts[0], features) if len(seg_parts) >= 2 and features else None


def _zh_head_aligned(head: str, ev_head: str) -> bool:
    if ev_head == head:
        return True
    c_matches = list(_NUM_RE.finditer(head))
    e_matches = list(_NUM_RE.finditer(ev_head))
    if len(c_matches) != 1 or len(e_matches) != 1:
        return False
    c_nums, e_nums = _parse_nums(head), _parse_nums(ev_head)
    if len(c_nums) != 1 or len(e_nums) != 1:
        return False
    cn, en = c_nums[0], e_nums[0]
    if cn["embedded_id"] or en["embedded_id"]:
        return False
    if cn["unit"] not in _UNIT_MAP or en["unit"] not in _UNIT_MAP:
        return False
    if cn["dim"] != en["dim"] or cn["unit"] == en["unit"]:
        return False
    if cn["sign"] and en["sign"] and cn["sign"] != en["sign"]:
        return False
    if not math.isclose(cn["val"], en["val"]):
        return False
    cm, em = c_matches[0], e_matches[0]
    return (
        head[: cm.start()].strip() == ev_head[: em.start()].strip()
        and head[cm.end() :].strip() == ev_head[em.end() :].strip()
    )


def _zh_record_aligned(head: str, features: Sequence[str], ev_sent: str) -> bool:
    if "，" not in ev_sent:
        return False
    ev_parts = _zh_comma_parts(ev_sent)
    return len(ev_parts) >= 2 and _zh_head_aligned(head, ev_parts[0]) and all(f in ev_parts[1:] for f in features)


def _bare_fields(nums: Sequence[Mapping[str, Any]]) -> Tuple[str, ...]:
    """Match printed integers without rounding away leading zeros or reusing a field."""
    return tuple(
        field for n in nums if not n["unit"] and n["dim"] == "count"
        and (field := re.sub(r"\.0+$", "", n["raw"].replace(",", ""))).isdigit()
    )


def _has_bare_id_unsupported_tokens(
    seg: str,
    c_toks: Set[str],
    c_nums: Sequence[Mapping[str, Any]],
    best: Mapping[str, Any],
) -> bool:
    if _same_clause_wording(seg, best["text"]) or not c_nums:
        return False
    if (len(c_nums) > 1 or len(best["nums"]) > 1) and re.search(r"[A-Za-z]", seg) and not _TRANSITION_NUM_RE.search(seg):
        wanted, available = _bare_fields(c_nums), _bare_fields(best["nums"])
        if wanted and available:
            if Counter(wanted) - Counter(available):
                return True
            if wanted != available and _NUM_RE.sub("#", seg) == _NUM_RE.sub("#", best["text"]):
                # Only a plural subject enumerating the two IDs themselves.
                # A pair in the predicate can assign values in source order.
                return not (
                    len(wanted) == len(available) == len(c_nums) == len(best["nums"]) == 2
                    and len(re.findall(r"\band\b", seg, re.I)) == 1
                    and not re.search(r"\brespectively\b", seg, re.I)
                    and re.match(rf"^[A-Za-z]+s\s+{wanted[0]}\s+and\s+{wanted[1]}\s+[A-Za-z]", seg, re.I)
                )
    if not all(cn.get("embedded_id") for cn in c_nums):
        return False
    return bool(c_toks - best["tokens"])


def _has_only_num_unit_overlap(
    seg: str,
    c_toks: Set[str],
    c_nums: Sequence[Mapping[str, Any]],
    best: Mapping[str, Any],
) -> bool:
    if _same_clause_wording(seg, best["text"]):
        return False
    inter = c_toks & best["tokens"]
    if len(inter) != 1 or not (c_toks - best["tokens"]):
        return False
    c_real = [n for n in c_nums if not n.get("embedded_id")]
    e_real = [n for n in best["nums"] if not n.get("embedded_id")]
    if len(c_real) != 1 or not e_real:
        return False
    shared_tok = next(iter(inter))
    return c_real[0].get("after_tok") == shared_tok and any(en.get("after_tok") == shared_tok for en in e_real)


def _zh_prefaced_head_matches(ev_head: str, lead: str, subj: str) -> bool:
    if ev_head == subj:
        return True
    if not ev_head.endswith(subj):
        return False
    prefix = ev_head[: -len(subj)].strip()
    if prefix.endswith("，"):
        prefix = prefix[:-1].strip()
    return len(prefix) >= 2 and lead.startswith(prefix)


def _zh_prefaced_item_issue(seg: str, sent: str, prefaced_ctx: _PrefacedCtx, best: Mapping[str, Any]) -> Optional[str]:
    item_ctx = prefaced_ctx.get((sent, seg))
    if item_ctx is None:
        return None
    ev_text = best["text"]
    if _same_clause_wording(seg, ev_text) or _same_clause_wording(sent, best["sentence"]):
        return None
    ev_nums = best["nums"]
    if len(ev_nums) != 1 or ev_nums[0]["embedded_id"]:
        return "subject"
    ev_m = _NUM_RE.search(ev_text)
    if ev_m is None:
        return "subject"
    lead, prefix, suffix, cn, sent_vals = item_ctx
    ns, ne = ev_m.span("num")
    if not (_zh_prefaced_head_matches(ev_text[:ns].strip(), lead, prefix) and ev_text[ne:].strip() == suffix):
        return "subject"
    en = ev_nums[0]
    if en["dim"] == cn["dim"] and en["unit"] == cn["unit"] and en["val"] != cn["val"] and (en["unit"], en["val"]) in sent_vals:
        return "swap"
    return None


_ZH_LEAD_NEG_MARKERS: Tuple[str, ...] = ("不", "未", "没", "没有", "并非")


def _zh_prefaced_lead_negated(
    seg: str,
    sent: str,
    is_cont: bool,
    prefaced_ctx: _PrefacedCtx,
    best: Mapping[str, Any],
    ev_cards: Sequence[Mapping[str, Any]],
) -> Optional[Mapping[str, Any]]:
    item_ctx = None if is_cont else prefaced_ctx.get((sent, seg))
    if item_ctx is None or _same_clause_wording(seg, best["text"]) or _same_clause_wording(sent, best["sentence"]):
        return None
    lead = item_ctx[0][:-1] if len(item_ctx[0]) > 2 and item_ctx[0].endswith(("后", "时", "前")) else item_ctx[0]
    neg_variants = tuple(f"{lead[:i]}{neg}{lead[i:]}" for i in range(len(lead)) for neg in _ZH_LEAD_NEG_MARKERS)
    for card in ev_cards:
        if card is best:
            continue
        raw = card["text"]
        if any(v in raw for v in neg_variants):
            return card
    return None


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
    for ln_no, seg, sent, _is_cont in _split_clauses(combined_ev):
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
            "sentence": sent,
            "tokens": toks,
            "nums": nums,
            "comps": [(m.group(1).lower(), m.group(2).lower()) for rx in (_COMP_EN_RE, _COMP_ZH_RE) for m in rx.finditer(seg)],
            "caveat": m_cav.group(0) if m_cav else "",
        })

    scope_set = {k.strip().lower() for k in scope_keywords if str(k).strip()}
    counts = {"SUPPORTED": 0, "PARTIALLY_SUPPORTED": 0, "CONTRADICTED": 0, "UNVERIFIED": 0, "ABSTAINED": 0}
    claims: List[Dict[str, Any]] = []
    caveat_warnings: List[Dict[str, Any]] = []

    prefaced_ctx: _PrefacedCtx = {}
    for ln_no, seg, sent, is_cont in _split_clauses(draft_text, prefaced_ctx):
        c_toks = _tokens(seg)
        c_nums = _parse_nums(seg)
        c_comps = [(m.group(1).lower(), m.group(2).lower()) for rx in (_COMP_EN_RE, _COMP_ZH_RE) for m in rx.finditer(seg)]
        needs_review = False
        pair_issue = None
        has_real_nums = any(not cn["embedded_id"] for cn in c_nums)
        zh_rec = _zh_numeric_record_claim(seg, sent, is_cont, has_real_nums)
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
            best_key = (-1, -1, -1, -1.0)
            for card in ev_cards:
                if not c_toks or not card["tokens"]:
                    continue
                inter = c_toks & card["tokens"]
                # Score by exact entity/token overlap; distinguish shared prefix vs distinguishing tokens.
                ov = len(inter) / max(1, min(len(c_toks), len(card["tokens"])))
                if len(inter) == len(c_toks) and len(c_toks) >= 2:
                    ov += 0.25
                exact_sent = 1 if _same_clause_wording(sent, card["sentence"]) else 0
                exact_text = 1 if _same_clause_wording(seg, card["text"]) else 0
                aligned = 1 if (zh_rec is not None and ov >= 0.25 and _zh_record_aligned(zh_rec[0], zh_rec[1], card["sentence"])) else 0
                # Among equally relevant records, prefer the one carrying the
                # entire printed tuple. Never source the fields independently.
                same_record = len(c_nums) > 1 and len(c_nums) == len(card["nums"]) and all(
                    cn["raw"] == en["raw"] for cn, en in zip(c_nums, card["nums"])
                )
                cand_key = (exact_sent, aligned, exact_text, ov, same_record)
                if cand_key > best_key:
                    best_key, best_score, best = cand_key, ov, card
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
                zh_prefaced_issue = _zh_prefaced_item_issue(seg, sent, prefaced_ctx, best)
                if c_nums and not _same_clause_wording(sent, best["sentence"]):
                    pair_issue = _paired_count_issue(seg, best["sentence"], sent)
                if pair_issue == "conflict":
                    verdict, reason = "CONTRADICTED", f"Conflicting quantity, qualifier or polarity in {best['card_id']} (L{best['line']})."
                elif pair_issue == "conditional":
                    needs_review = True
                    verdict, reason = "UNVERIFIED", f"The action has a different count in {best['card_id']}. Check the unstated subject before attribution."
                elif pair_issue == "unknown" or (pair_issue == "partial" and (
                    len(c_nums) != 1 or _NEG_RE.search(seg) or _NEG_RE.search(best["sentence"])
                )):
                    needs_review = True
                    verdict, reason = "UNVERIFIED", f"Cannot bind this action and count to the same subject in {best['card_id']} (L{best['line']})."
                elif swapped:
                    verdict, reason = "CONTRADICTED", f"Entity comparative reversed vs {best['card_id']}."
                elif pair_issue == "partial":
                    needs_review = True
                    verdict, reason = "PARTIALLY_SUPPORTED", f"Count and action match, but the subject is implicit in {best['card_id']} (L{best['line']})."
                elif any(x is False for x in num_checks) or (
                    num_checks
                    and all(x is True for x in num_checks)
                    and zh_prefaced_issue == "swap"
                ):
                    verdict, reason = "CONTRADICTED", f"Numeric/unit conflict against {best['card_id']} (L{best['line']})."
                elif _is_requirement_vs_missing_resource(seg, best["text"]):
                    verdict, reason = "UNVERIFIED", f"Requirement vs missing-resource statement cannot be resolved deterministically against {best['card_id']} (L{best['line']})."
                elif _polarity_conflict(seg, best["text"]):
                    verdict, reason = "CONTRADICTED", f"Polarity/antonym conflict against {best['card_id']} (L{best['line']})."
                elif num_checks and any(x is None for x in num_checks) and any(x is True for x in num_checks):
                    verdict, reason = "PARTIALLY_SUPPORTED", f"Partially aligned with {best['card_id']}; some numbers unverified."
                elif num_checks and all(x is None for x in num_checks):
                    verdict, reason = "UNVERIFIED", "Numeric assertion has no matching unit in evidence."
                elif zh_rec is not None and not _zh_record_aligned(zh_rec[0], zh_rec[1], best["sentence"]):
                    verdict, reason = "UNVERIFIED", f"Chinese numeric-head feature is not literally aligned within the same evidence sentence as {best['card_id']} (L{best['line']})."
                elif _has_bare_id_unsupported_tokens(seg, c_toks, c_nums, best):
                    pair_issue, needs_review = "unknown", True
                    verdict, reason = "UNVERIFIED", f"Identifier or associated fields not established by {best['card_id']} (L{best['line']})."
                elif _has_only_num_unit_overlap(seg, c_toks, c_nums, best):
                    verdict, reason = "UNVERIFIED", f"Quantity-unit-only match cannot support additional terms absent from {best['card_id']} (L{best['line']})."
                elif zh_prefaced_issue == "subject":
                    verdict, reason = "UNVERIFIED", f"Split prefaced item subject is absent from {best['card_id']} (L{best['line']})."
                elif (neg_lead_card := _zh_prefaced_lead_negated(seg, sent, is_cont, prefaced_ctx, best, ev_cards)) is not None:
                    verdict, reason = "UNVERIFIED", f"Split prefaced lead may be negated by {neg_lead_card['card_id']} (L{neg_lead_card['line']})."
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
        if use_local_llm and not pair_issue and verdict == "UNVERIFIED" and combined_ev.strip():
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
            "evidence_quote": best["sentence" if pair_issue else "text"][:160] if best else "",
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
