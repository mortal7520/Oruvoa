"""Editorial playbooks, honest Reverse De-Spin, DF-QuAD math, negation-aware Hostile Review, EQ-Slop, transparent Compare & Reader Check."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from ...kernel.doc import compile_safe_user_regex, parse_document
from ...kernel.manifest import is_module_enabled
from ...kernel.profiles import get_profile_guidance, resolve_locale, resolve_profile

_LEGAL_NEG_RE = re.compile(r"(?:不得|禁止|不承担|排除|非|无|\b(?:not|no|never|without|exclude[sd]?|shall\s+not|no\s+longer)\b)[^.;,。；，]{0,22}$", re.I)
_PROBE_NEG_RE = re.compile(r"(?:没有|缺少|尚未|并未|暂无|无|\b(?:no|not|without|missing|lacks?|lacking|never|zero)\b)[^.;,。；，\n]{0,18}$", re.I)
_LEGAL_RULES: Sequence[Dict[str, Any]] = (
    {"clause": "liability_cap", "red": (r"\bunlimited\s+liability\b", r"无限(?:连带)?责任"), "amber": (r"24\s+months?\s+of\s+fees", r"两倍合同总额"), "fallback": "liability capped at 12 months of fees paid", "rationale": "Cap direct liability at 12 months of fees."},
    {"clause": "payment_terms", "red": (r"\bNet\s*(?:90|120)\b", r"(?:90|120)\s*(?:days|天内付款)"), "amber": (r"\bNet\s*60\b", r"60\s*(?:days|天内付款)"), "fallback": "Net 30 days from receipt of undisputed invoice", "rationale": "Standard cashflow fallback is Net 30."},
    {"clause": "unilateral_change", "red": (r"\bsole\s+discretion\b", r"最终解释权", r"单方(?:随时)?修改"), "amber": (r"提前\s*[1-5]\s*日通知",), "fallback": "mutual written consent with 30 days prior written notice", "rationale": "Require mutual written consent for changes."},
    {"clause": "auto_renewal", "red": (r"automatically\s+renew\s+for\s+(?:additional\s+)?(?:2|3)\s+years", r"自动续期(?:两年|三年)"), "amber": (r"automatically\s+renew", r"自动续期"), "fallback": "renew only upon mutual written confirmation 30 days prior", "rationale": "Avoid silent multi-year lock-in."},
)

_ACTION_TITLE_RE = re.compile(r"(?:\d+(?:\.\d+)?\s*(?:%|％|倍|x|万|亿|ms|s)|提升|降低|减少|增长|驱动|决定|导致|需要|应该|砍掉|替代|高于|低于|\b(?:drives?|cuts?|reduces?|increases?|grows?|exceeds?|lags?|requires?|must|should|replaces?|delivers?|saves?)\b)", re.I)
_LABEL_ONLY_RE = re.compile(r"^(?:市场概览|背景介绍|营收分析|数据总结|方案设计|附录|目录|overview|background|summary|appendix)$", re.I)
_PLURAL_SRC_RE = re.compile(r"(?:\bsources\s+(?:say|said|familiar|close)\b|多位?消息人士|知情人士们)", re.I)
_SENSITIVE_RE = re.compile(r"(?:违法|造假|抄袭|裁员|破产|亏损|侵权|涉案|fraud|illegal|layoff|bankrupt|breach|lawsuit)", re.I)
_NUM_RE = re.compile(r"\d+(?:\.\d+)?\s*(?:%|％|倍|万|亿|元|美元|\$|ms|s|小时|天|年|million|billion|x\b)", re.I)
_COMMIT_VERB_RE = re.compile(r"(?:承诺|交付|保证|赔偿|赔偿上限|退款|截止|上线|提供|支持|包含|延迟|吞吐|SLA|cap|deliver|guarantee|refund|deadline|within|under|uptime|latency|pay|fee|price|cost|net\s+\d+)", re.I)
_SPIN_RE = re.compile(r"(?:颠覆性|史无前例|行业唯一|全面领先|完美解决|必将|绝对|revolutionary|game-?changing|unprecedented|guaranteed|best-in-class|100%\s+safe)", re.I)
_OMIT_RE = re.compile(r"(?:最终解释权|视情况而定|原则上|保留随时|at our sole discretion|subject to change without notice|up to \d+%)", re.I)

_HOSTILE_PROBES: Dict[str, List[Dict[str, str]]] = {
    "reviewer2": [
        {"id": "r2_baseline", "cue": r"(?:baseline|基线|对比|vs\.?\s+\w+)", "q": "Missing named strongest baseline comparison."},
        {"id": "r2_ablation", "cue": r"(?:ablation|消融|控制变量|without\s+\w+)", "q": "Missing ablation isolating which mechanism drives the gain."},
        {"id": "r2_sample_ci", "cue": r"(?:n\s*=|样本|置信区间|标准差|stdev|p\s*<|runs?)", "q": "Missing sample size, variance, or repeated runs."},
        {"id": "r2_failure", "cue": r"(?:局限|边界|失败案例|不适用|limitation|failure|fails?\s+when|trade-?off)", "q": "Missing failure modes and scope boundaries."},
    ],
    "hostile_legal": [
        {"id": "leg_cap", "cue": r"(?:cap|上限|最高赔偿|capped\s+at|\d+\s+months)", "q": "Monetary liability cap unspecified."},
        {"id": "leg_termination", "cue": r"(?:终止|解除|termination|notice|提前\d+天)", "q": "Termination rights and notice window unspecified."},
        {"id": "leg_ip", "cue": r"(?:知识产权|著作权|归属|intellectual\s+property|ownership|license)", "q": "IP ownership and license scope ambiguous."},
        {"id": "leg_venue", "cue": r"(?:管辖|仲裁|适用法律|governing\s+law|jurisdiction|arbitration)", "q": "Governing law and venue omitted."},
    ],
    "skeptical_exec": [
        {"id": "exec_owner_date", "cue": r"(?:负责人|owner|DRI|Q[1-4]|202\d-\d{2}|deadline)", "q": "Missing named DRI owner and concrete date."},
        {"id": "exec_cost", "cue": r"(?:成本|预算|人天|cost|budget|ROI|不做|out\s+of\s+scope)", "q": "Missing explicit cost and opportunity cost."},
        {"id": "exec_kill", "cue": r"(?:止损|回滚|退出|rollback|kill\s+switch|stop\s+criteria)", "q": "Missing measurable rollback or kill-switch criteria."},
        {"id": "exec_risk", "cue": r"(?:风险|预案|缓解|risk|mitigation|fallback)", "q": "Top execution risks and mitigations omitted."},
    ],
}


def _has_affirmative_cue(pattern: str, text: str) -> bool:
    """True only if pattern matches without an immediately preceding negation ('no baseline' must NOT pass)."""
    for m in re.finditer(pattern, text, re.I):
        win = text[max(0, m.start() - 24) : m.start()]
        if not _PROBE_NEG_RE.search(win):
            return True
    return False


def run_editorial_playbook(text: str, playbook: str, *, spec: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """Run one of 5 human editorial playbooks (Amazon PR/FAQ, McKinsey Ghost Deck, PM Scope Lock, Controlled Explosion, Legal)."""
    if not is_module_enabled("stages.craft"):
        return {"ok": True, "status": "detached", "passed": True, "findings": []}
    pb = (playbook or "").strip().lower()
    src = text or ""
    fnds: List[Dict[str, Any]] = []

    if pb == "amazon_prfaq":
        ir = parse_document(src)
        lines = [ln.strip() for ln in ir.masked_raw[ir.body_start :].splitlines() if ln.strip()]
        bullets = sum(1 for ln in lines if re.match(r"^(?:[-*•]|\d+[.)、])\s+", ln))
        ratio = round(bullets / max(1, len(lines)), 3)
        if ratio > 0.45 and len(lines) >= 6:
            fnds.append({"code": "prfaq-bullet-heavy", "severity": "review_required", "message": f"Bullet ratio {ratio:.0%} > 45%; write full narrative sentences."})
        if not re.search(r"(?:external\s+faq|客户常见问题|外部\s*faq)", src, re.I):
            fnds.append({"code": "prfaq-missing-external-faq", "severity": "review_required", "message": "Missing External FAQ (customer objections)."})
        if not re.search(r"(?:internal\s+faq|内部风险|内部\s*faq)", src, re.I):
            fnds.append({"code": "prfaq-missing-internal-faq", "severity": "review_required", "message": "Missing Internal FAQ (delivery/cost/risk)."})
        return {"ok": True, "playbook": pb, "passed": not fnds, "metrics": {"bullet_ratio": ratio}, "findings": fnds}

    if pb == "mckinsey_ghost_deck":
        slides = [(idx, m.group(2).strip()) for idx, ln in enumerate(src.splitlines(), 1) if (m := re.match(r"^(#{1,3})\s+(.+)$", ln.strip()))]
        for ln_no, title in slides:
            if _LABEL_ONLY_RE.match(title) or not _ACTION_TITLE_RE.search(title):
                fnds.append({"code": "ghost-deck-non-action-title", "severity": "review_required", "line": ln_no, "message": f"Heading '{title}' is a label, not an action conclusion."})
        return {"ok": True, "playbook": pb, "passed": not fnds, "storyline": [t for _, t in slides], "findings": fnds}

    if pb == "pm_scope_lock":
        sp = spec or {}
        if not (re.search(r"(?:本期要做|in[\s-]*scope|需求范围)", src, re.I) or sp.get("in_scope")):
            fnds.append({"code": "pm-missing-in-scope", "severity": "blocking", "message": "Missing explicit In-Scope section."})
        if not (re.search(r"(?:本期不做|out[\s-]*of[\s-]*scope|non[\s-]*goals?)", src, re.I) or sp.get("out_of_scope")):
            fnds.append({"code": "pm-missing-out-of-scope", "severity": "blocking", "message": "Missing explicit Out-of-Scope boundary."})
        body_no_out = re.sub(r"(?is)(?:##\s*(?:本期不做|out[\s-]*of[\s-]*scope|non[\s-]*goals?)[\s\S]*?)(?=\n##\s|\Z)", "", src)
        for item in (sp.get("out_of_scope") or ()):
            tok = str(item).strip()
            if len(tok) >= 2 and tok in body_no_out:
                fnds.append({"code": "pm-out-of-scope-leak", "severity": "blocking", "message": f"Out-of-scope item '{tok}' leaked into main body."})
        return {"ok": True, "playbook": pb, "passed": not any(f["severity"] == "blocking" for f in fnds), "findings": fnds}

    if pb == "controlled_explosion":
        urls = set(re.findall(r"https?://\S+", src))
        checks: List[Dict[str, Any]] = []
        for idx, ln in enumerate(src.splitlines(), 1):
            s = ln.strip()
            if not s or s.startswith("```"):
                continue
            if (m := _NUM_RE.search(s)):
                checks.append({"line": idx, "kind": "numeric", "match": m.group(0)})
            if (m := _SENSITIVE_RE.search(s)):
                fnds.append({"code": "controlled-explosion-sensitive", "severity": "review_required", "line": idx, "message": f"High-risk allegation '{m.group(0)}' requires pre-pub primary check."})
            if _PLURAL_SRC_RE.search(s) and len(urls) < 2:
                fnds.append({"code": "reuters-plural-single-source", "severity": "review_required", "line": idx, "message": "Plural attribution ('sources/多位消息人士') with <2 independent URLs."})
        return {"ok": True, "playbook": pb, "passed": not any(f["severity"] == "blocking" for f in fnds), "checklist": checks, "findings": fnds}

    if pb == "legal_playbook":
        custom_rules = (spec or {}).get("rules")
        rules = list(custom_rules or _LEGAL_RULES)
        triage, edits = [], []
        for r in rules:
            tier, span, m_start, m_end = "green", "", -1, -1
            for tk, key in (("red", "red"), ("amber", "amber")):
                if tier != "green":
                    break
                for pat in (r.get(key) or ()):
                    rx = compile_safe_user_regex(str(pat), re.I) if custom_rules else re.compile(str(pat), re.I)
                    for m in rx.finditer(src):
                        win = src[max(0, m.start() - 24) : m.start()]
                        if _LEGAL_NEG_RE.search(win):
                            continue
                        tier, span, m_start, m_end = tk, m.group(0), m.start(), m.end()
                        break
                    if tier != "green":
                        break
            triage.append({"clause": r["clause"], "tier": tier, "matched": span, "start": m_start, "end": m_end, "fallback": r.get("fallback", "")})
            if tier in ("red", "amber"):
                sev = "blocking" if tier == "red" else "review_required"
                fnds.append({"code": f"legal-{tier}-{r['clause']}", "severity": sev, "match": span, "start": m_start, "end": m_end, "message": f"[{tier.upper()}] {r['clause']}: {r.get('rationale', '')}"})
                if r.get("fallback"):
                    edits.append({"target": span, "matched_text": span, "start": m_start, "end": m_end, "replacement": r["fallback"], "rule_id": f"{tier}:{r['clause']}", "comment": r.get("rationale", "")})
        return {"ok": True, "playbook": pb, "passed": not any(t["tier"] == "red" for t in triage), "triage": triage, "redline_edits": edits, "findings": fnds}

    raise KeyError(f"Unknown playbook '{playbook}'.")


def analyze_de_spin(text: str) -> Dict[str, Any]:
    """Reverse forensic reader: separate verifiable numeric commitments (with action/metric cues) from hype spin & omissions."""
    sents = [s.strip() for s in re.split(r"[。！？!?\n]+", text or "") if len(s.strip()) >= 6]
    commitments, unbacked, omissions = [], [], []
    for s in sents:
        has_num = bool(_NUM_RE.search(s))
        if has_num and _COMMIT_VERB_RE.search(s) and not _SPIN_RE.search(s):
            commitments.append(s)
        if _SPIN_RE.search(s) and not has_num:
            unbacked.append(s)
        if _OMIT_RE.search(s):
            omissions.append(s)
    pushback = []
    if unbacked:
        pushback.append(f"针对夸大表述“{unbacked[0][:40]}”，具体基线与失败边界是什么？")
    if omissions:
        pushback.append(f"条款“{omissions[0][:40]}”留有单方解释空间，能否写成明确书面触发条件？")
    if not commitments:
        pushback.append("全文缺少带明确交付/指标动词的可验收量化承诺、截止时间或违约后果。")
    return {"ok": True, "commitments": commitments, "unbacked_promises": unbacked, "omissions": omissions, "pushback_questions": pushback}


def evaluate_dfquad(
    nodes: Sequence[Mapping[str, Any]],
    edges: Sequence[Mapping[str, Any]],
    *,
    iterations: int = 8,
) -> Dict[str, Any]:
    """Neuro-Symbolic DF-QuAD gradual argumentation solver (arXiv:2603.02858)."""
    base: Dict[str, float] = {}
    for n in nodes:
        if not isinstance(n, Mapping) or not n.get("id"):
            raise ValueError("Each dfquad node must be an object with non-empty 'id'.")
        b_raw = n.get("base_score") if n.get("base_score") is not None else n.get("base", 0.5)
        val = float(0.5 if b_raw is None else b_raw)
        if val != val or val in (float("inf"), float("-inf")):
            raise ValueError(f"Non-finite base_score for node '{n['id']}'.")
        base[str(n["id"])] = max(0.0, min(1.0, val))
    scores = dict(base)
    sup_in: Dict[str, List[str]] = {nid: [] for nid in base}
    att_in: Dict[str, List[str]] = {nid: [] for nid in base}
    for e in edges:
        if not isinstance(e, Mapping):
            raise ValueError("Each dfquad edge must be an object.")
        src = str(e.get("from") or e.get("src") or "").strip()
        dst = str(e.get("to") or e.get("dst") or "").strip()
        if not src or not dst:
            raise ValueError("Each dfquad edge requires 'from'/'to' (or 'src'/'dst').")
        rel = str(e.get("relation") or e.get("kind") or "support").lower()
        if src in base and dst in base:
            if rel in ("attack", "undercut", "rebut"):
                att_in[dst].append(src)
            else:
                sup_in[dst].append(src)

    def _agg(vals: List[float]) -> float:
        prod = 1.0
        for v in vals:
            prod *= (1.0 - max(0.0, min(1.0, v)))
        return 1.0 - prod

    for _ in range(max(1, min(200, int(iterations)))):
        nxt: Dict[str, float] = {}
        for nid, b in base.items():
            va = _agg([scores[s] for s in att_in[nid]])
            vs = _agg([scores[s] for s in sup_in[nid]])
            if va > vs:
                nxt[nid] = round(b - b * (va - vs), 4)
            elif vs > va:
                nxt[nid] = round(b + (1.0 - b) * (vs - va), 4)
            else:
                nxt[nid] = round(b, 4)
        scores = nxt

    weak = [nid for nid, sc in scores.items() if sc < 0.45]
    return {"ok": True, "semantics": "DF-QuAD", "scores": scores, "weak_nodes": weak, "passed": len(weak) == 0}


def run_hostile_review(text: str, *, persona: str = "reviewer2", use_local_llm: bool = False) -> Dict[str, Any]:
    """Negation-aware structural checklist with honest mode label & optional loopback local-LLM semantic critique."""
    p = (persona or "reviewer2").strip().lower()
    if p not in _HOSTILE_PROBES:
        raise ValueError(f"Unsupported persona '{persona}'. Choose: {', '.join(_HOSTILE_PROBES)}")
    src = text or ""
    objections = [
        {"id": pr["id"], "question": pr["q"]}
        for pr in _HOSTILE_PROBES[p]
        if not _has_affirmative_cue(pr["cue"], src)
    ]
    mode = "structural_checklist_only"
    llm_note = ""
    if use_local_llm:
        from ...connectors.local_gpu import call_local_llm
        resp = call_local_llm(f"Critique this draft as a sharp {p}. Return 3 concise concrete objections:\n\n{src}", system="You are an adversarial editorial reviewer.")
        if resp.get("ok") and resp.get("content"):
            mode = "local_llm+structural"
            llm_note = str(resp["content"])
    return {
        "ok": True,
        "mode": mode,
        "semantic_review_active": mode == "local_llm+structural",
        "persona": p,
        "probes_checked": len(_HOSTILE_PROBES[p]),
        "passed": len(objections) == 0,
        "open_objections": objections,
        "local_llm_critique": llm_note,
    }


_EQ_MORAL_CLOSER_RE = re.compile(r"(?:总的来说|归根结底|总而言之|综上所述|由此可见|in\s+conclusion|ultimately,\s+the\s+future|it\s+reminds\s+us\s+that|testament\s+to\s+the\s+power\s+of)", re.I)
_EQ_PURPLE_RE = re.compile(r"(?:tapestry\s+of|symphony\s+of|beacon\s+of|labyrinth\s+of|delve\s+into|unwavering\s+commitment|璀璨的明珠|波澜壮阔的画卷|交织成一幅)", re.I)
_EQ_TELL_RE = re.compile(r"(?:felt\s+a\s+surge\s+of\s+(?:anger|sadness|joy|fear)|was\s+overwhelmed\s+with\s+emotion|心里涌起一阵难以言喻的|感到无比的愤怒和悲伤)", re.I)


def audit_eq_slop(text: str) -> Dict[str, Any]:
    """EQ-Bench v3 negative anti-slop rubric + markdown bloat check (dialogue-exempt, zero silent truncation)."""
    ir = parse_document(text or "")
    src = ir.masked_raw[ir.body_start :].strip()
    findings: List[Dict[str, Any]] = []
    tail_off = max(ir.body_start, len(ir.masked_raw) - 320)
    tail = ir.masked_raw[tail_off:]
    if (m := _EQ_MORAL_CLOSER_RE.search(tail)):
        abs_s, abs_e = tail_off + m.start(), tail_off + m.end()
        if not ir.is_in_dialogue(abs_s, abs_e):
            findings.append({"code": "eq-incongruent-moral-closer", "severity": "review_required", "line": ir.offset_to_line(abs_s), "match": m.group(0), "message": "Ending uses tidy moralizing / summary-wrap cliché (EQ-Bench v3)."})
    for m in _EQ_PURPLE_RE.finditer(ir.masked_raw, ir.body_start):
        if ir.is_in_dialogue(m.start(), m.end()):
            continue
        findings.append({"code": "eq-purple-prose", "severity": "review_required", "line": ir.offset_to_line(m.start()), "match": m.group(0), "message": f"Purple-prose cliché '{m.group(0)}' detected."})
    for m in _EQ_TELL_RE.finditer(ir.masked_raw, ir.body_start):
        if ir.is_in_dialogue(m.start(), m.end()):
            continue
        findings.append({"code": "eq-tell-dont-show", "severity": "advisory", "line": ir.offset_to_line(m.start()), "match": m.group(0), "message": f"Abstract tell-don't-show emotion phrasing '{m.group(0)}'."})
    lines = [ln for ln in src.splitlines() if ln.strip()]
    md_heavy = sum(1 for ln in lines if re.match(r"^(?:[-*#]|\d+\.)\s+", ln.strip()))
    if len(lines) >= 10 and (md_heavy / len(lines)) > 0.65:
        findings.append({"code": "style-control-markdown-bloat", "severity": "advisory", "message": f"Heading/bullet density {md_heavy}/{len(lines)} (>65%) triggers style-control bloat."})
    return {"ok": True, "passed": not any(f["severity"] == "review_required" for f in findings), "findings_count": len(findings), "findings": findings}


_BARE_NUM_TOKEN_RE = re.compile(
    r"(?:(?P<pre>[€$¥£])\s*)?(?<![0-9A-Za-z_])(?P<sign>[+-])?(?P<num>\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)"
    r"(?:\s*(?P<unit>%|％|(?:ms|us|seconds?|sec|minutes?|min|hours?|hr|KB|MB|GB|TB|QPS|RPS|TPS|Hz|kHz|MHz|GHz|USD|CNY|EUR|s|x)(?![A-Za-z])|秒|分钟|小时|倍|万|亿|元|美元))?",
    re.I,
)
_VERIFY_MASK_SPAN_KINDS = frozenset({
    "fenced_code",
    "indented_code",
    "display_math",
    "inline_math",
})
_SCOPE_WORD_TOKEN_RE = re.compile(
    r"(\d+(?:\.\d+)?|[A-Za-z\u00c0-\u024f_][A-Za-z0-9_\u00c0-\u024f]*|[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af])"
)
_VERDICT_KEYS: Tuple[str, ...] = ("SUPPORTED", "PARTIALLY_SUPPORTED", "CONTRADICTED", "UNVERIFIED", "ABSTAINED")


def _empty_verdict_counts() -> Dict[str, int]:
    return {k: 0 for k in _VERDICT_KEYS}


def _normalize_exact_text(text: str) -> str:
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    start = 0
    while start < len(lines) and not lines[start].strip():
        start += 1
    end = len(lines)
    while end > start and not lines[end - 1].strip():
        end -= 1
    trimmed = lines[start:end]
    if len(trimmed) == 1:
        line = trimmed[0]
        stripped = line.lstrip(" ")
        lead = len(line) - len(stripped)
        if (
            1 <= lead <= 3
            and stripped
            and not stripped[0].isspace()
            and not re.match(r"^(?:#{1,6}(?:\s|$)|[-*+](?:\s|$)|\d+[.)](?:\s|$)|>|`{3,}|~{3,}|\||<)", stripped)
        ):
            return stripped
    return "\n".join(trimmed)


def _matches_exact_evidence(
    src: str,
    ev: str,
    verify_input: str = "",
    *,
    allow_masked_protected: bool = False,
) -> bool:
    norm_ev = _normalize_exact_text(ev)
    if not norm_ev:
        return False
    if _normalize_exact_text(src) == norm_ev:
        return True
    return bool(allow_masked_protected and verify_input and verify_input != src and _normalize_exact_text(verify_input) == norm_ev)


def _extract_bare_values(text: str) -> Set[str]:
    out: Set[str] = set()
    for m in _BARE_NUM_TOKEN_RE.finditer(text or ""):
        pre = (m.group("pre") or "").strip().lower()
        sign = (m.group("sign") or "").strip()
        num = (m.group("num") or "").replace(",", "").strip()
        unit = (m.group("unit") or "").strip().lower()
        if unit == "％":
            unit = "%"
        out.add(f"{pre}{sign}{num}{unit}")
    return out


def _is_bare_numeric_evidence(evidence_text: str) -> bool:
    ev = (evidence_text or "").strip()
    if not ev or not _extract_bare_values(ev):
        return False
    rem = _BARE_NUM_TOKEN_RE.sub(" ", ev)
    return rem.strip(" \t\r\n,;/|、") == ""


def is_empty_draft(text: str, doc_ir: Any = None) -> bool:
    """True when text has no non-whitespace content or no body content after frontmatter."""
    src = text or ""
    if not src.strip():
        return True
    ir = doc_ir if doc_ir is not None else parse_document(src)
    return not bool((ir.body_text or "").strip())


def _span_line_context(raw: str, body_start: int, sp: Any) -> Tuple[bool, bool]:
    """Return (has_same_line_before, has_same_line_after) around the non-whitespace core of span sp."""
    s, e = sp.start, sp.end
    while s < e and raw[s] in " \t\r\n":
        s += 1
    while e > s and raw[e - 1] in " \t\r\n":
        e -= 1
    if s >= e:
        return False, False
    prev_nl = raw.rfind("\n", body_start, s)
    line_start = (prev_nl + 1) if prev_nl != -1 else body_start
    next_nl = raw.find("\n", e)
    line_end = next_nl if next_nl != -1 else len(raw)
    return bool(raw[line_start:s].strip()), bool(raw[e:line_end].strip())


def _gap_structure_signature(gap: str) -> Tuple[str, ...]:
    norm = gap.replace("\r\n", "\n").replace("\r", "\n")
    parts = _SCOPE_WORD_TOKEN_RE.split(norm)
    return tuple(p if idx % 2 == 0 else "<W>" for idx, p in enumerate(parts))


def _span_placement_signature(ir: Any) -> Tuple[Tuple[Tuple[str, ...], ...], Tuple[Tuple[bool, bool], ...]]:
    """Capture relative placement of protected spans with respect to neighboring text structure and same-line context."""
    spans = ir.spans
    if not spans:
        return (), ()
    raw = ir.raw_text
    body_start = ir.body_start
    slots: List[Tuple[str, ...]] = []
    line_ctx: List[Tuple[bool, bool]] = []
    pos = body_start
    for sp in spans:
        slots.append(_gap_structure_signature(raw[pos : sp.start]))
        line_ctx.append(_span_line_context(raw, body_start, sp))
        pos = sp.end
    slots.append(_gap_structure_signature(raw[pos:]))
    return tuple(slots), tuple(line_ctx)


def _is_standalone_maskable_span(doc_ir: Any, sp: Any) -> bool:
    if sp.kind not in _VERIFY_MASK_SPAN_KINDS:
        return False
    has_before, has_after = _span_line_context(doc_ir.raw_text, doc_ir.body_start, sp)
    return (not has_before) and (not has_after)


def check_source_invariants(text: str, source_ir: Any) -> Tuple[bool, List[str]]:
    """Verify frontmatter and protected spans (content, order, and relative placement) from source_ir remain intact."""
    if source_ir is None:
        return True, []
    ir = parse_document(text or "")
    issues: List[str] = []
    src_fm = source_ir.raw_text[: source_ir.body_start]
    cand_fm = ir.raw_text[: ir.body_start]
    if cand_fm != src_fm:
        issues.append("frontmatter_modified")
    src_spans = [(sp.kind, sp.raw) for sp in source_ir.spans]
    cand_spans = [(sp.kind, sp.raw) for sp in ir.spans]
    if cand_spans != src_spans:
        issues.append("protected_spans_modified")
    elif _span_placement_signature(ir) != _span_placement_signature(source_ir):
        issues.append("protected_span_placement_modified")
    return len(issues) == 0, issues


def _mask_non_prose_for_verify(text: str, doc_ir: Any) -> str:
    raw = doc_ir.raw_text
    mask_spans = [sp for sp in doc_ir.spans if _is_standalone_maskable_span(doc_ir, sp)]
    if doc_ir.body_start == 0 and not mask_spans:
        return raw
    chars = list(raw)
    for i in range(doc_ir.body_start):
        if chars[i] != "\n":
            chars[i] = " "
    for sp in mask_spans:
        for i in range(sp.start, sp.end):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)


def _is_mapping_sequence(value: Any) -> bool:
    return (
        isinstance(value, Sequence)
        and not isinstance(value, (str, bytes))
        and all(isinstance(item, Mapping) for item in value)
    )


def _validate_verify_report(
    rep: Any,
) -> Tuple[Optional[str], Optional[Dict[str, int]], List[Mapping[str, Any]], List[Mapping[str, Any]]]:
    """Validate a verifier report; return (error, counts, claims, caveat_warnings) failing closed."""
    if not isinstance(rep, Mapping):
        return "verifier_unavailable", None, [], []
    rep_status = str(rep.get("status") or "").strip().lower()
    if rep_status in ("detached", "module_detached"):
        return "truth_detached", None, [], []

    raw_counts = rep.get("counts")
    raw_claims = rep.get("claims")
    raw_warnings = rep.get("caveat_warnings")
    if (
        not rep.get("ok", True)
        or not isinstance(raw_counts, Mapping)
        or not raw_counts
        or not _is_mapping_sequence(raw_claims)
        or (raw_warnings is not None and not _is_mapping_sequence(raw_warnings))
    ):
        return "verifier_unavailable", None, [], []

    counts = _empty_verdict_counts()
    for k, v in raw_counts.items():
        if k not in counts or isinstance(v, bool) or not isinstance(v, int) or v < 0:
            return "verifier_inconsistent", None, [], []
        counts[k] = v

    claims = list(raw_claims)
    caveat_warnings = list(raw_warnings or ())
    claim_counts = _empty_verdict_counts()
    for c in claims:
        vd = c.get("verdict")
        if not isinstance(vd, str) or vd not in claim_counts:
            return "verifier_inconsistent", None, [], []
        claim_counts[vd] += 1

    if claim_counts != counts:
        return "verifier_counts_claims_mismatch", counts, claims, caveat_warnings
    return None, counts, claims, caveat_warnings


def evaluate_draft_evidence(
    text: str,
    *,
    evidence_text: str = "",
    verify_fn: Optional[Callable[[str, str], Mapping[str, Any]]] = None,
    doc_ir: Any = None,
    allow_masked_protected: bool = False,
    source_ir: Any = None,
) -> Dict[str, Any]:
    """Evaluate a single draft against explicit evidence without trusting passed alone or synthetic scores."""
    src = text or ""
    ev = evidence_text or ""
    has_evidence = bool(ev.strip())
    ir = doc_ir if doc_ir is not None else parse_document(src)
    bare_ev = _is_bare_numeric_evidence(ev)
    mask_allowed = bool(allow_masked_protected)
    verify_input = _mask_non_prose_for_verify(src, ir) if mask_allowed else src
    unmasked_exact = bool(has_evidence and _matches_exact_evidence(src, ev, allow_masked_protected=False))
    exact_match = bool(
        has_evidence
        and (
            unmasked_exact
            or (mask_allowed and _matches_exact_evidence(src, ev, verify_input, allow_masked_protected=True))
        )
    )

    res: Dict[str, Any] = {
        "has_evidence": has_evidence,
        "verification_mode": "missing_evidence",
        "status": "missing_evidence",
        "verified": False,
        "eligible": False,
        "hard_failed": False,
        "exact_evidence_match": False,
        "exact_unmasked_match": False,
        "bare_numeric_evidence": bare_ev,
        "verdict_counts": _empty_verdict_counts(),
        "claims": [],
        "caveat_warnings": [],
        "disqualifying_reasons": [],
    }

    if is_empty_draft(src, ir):
        res.update(verification_mode="empty_draft", status="empty_draft", hard_failed=True, disqualifying_reasons=["empty_draft"])
        return res

    if not has_evidence:
        return res

    res["exact_evidence_match"] = exact_match
    res["exact_unmasked_match"] = unmasked_exact

    if verify_fn is None:
        if exact_match:
            res.update(verification_mode="unverified_exact_text_only", status="unverified_exact_match")
        else:
            res.update(
                verification_mode="bare_numeric_coverage_diagnostic" if bare_ev else "unverified_no_verifier",
                status="bare_numeric_only" if bare_ev else "unverified_no_verifier",
            )
        return res

    rep = verify_fn(verify_input, ev)
    rep_err, counts, claims, caveat_warnings = _validate_verify_report(rep)
    if rep_err is not None or counts is None:
        if rep_err == "verifier_counts_claims_mismatch" and counts is not None:
            res.update(
                verification_mode=str(rep.get("verification_mode") or "deterministic"),
                status="verifier_inconsistent",
                verdict_counts=counts,
                claims=claims,
                caveat_warnings=caveat_warnings,
                disqualifying_reasons=["verifier_counts_claims_mismatch"],
            )
        else:
            err_code = rep_err or "verifier_unavailable"
            res.update(verification_mode=err_code, status=err_code, disqualifying_reasons=[err_code])
        return res

    disqualifiers: List[str] = []
    for c in claims:
        vd = c["verdict"]
        if vd in ("CONTRADICTED", "UNVERIFIED", "PARTIALLY_SUPPORTED"):
            disqualifiers.append(f"{vd} (L{c.get('line', 0)}): {c.get('reason', '')}".strip())
    for w in caveat_warnings:
        disqualifiers.append(f"CAVEAT_DROPPED (L{w.get('line', 0)}): missing '{w.get('missing_caveat', '')}' from {w.get('card_id', '')}".strip())

    any_semantic_review = bool(rep.get("needs_semantic_review")) or any(bool(c.get("needs_semantic_review")) for c in claims)
    if counts["CONTRADICTED"] > 0:
        status, verified, eligible, hard_failed = "contradicted", False, False, True
    elif counts["UNVERIFIED"] > 0:
        status, verified, eligible, hard_failed = "unverified", False, False, True
    elif counts["PARTIALLY_SUPPORTED"] > 0:
        status, verified, eligible, hard_failed = "partially_supported", False, False, True
    elif caveat_warnings:
        status, verified, eligible, hard_failed = "caveat_dropped", False, False, True
    elif "passed" in rep and rep["passed"] is False:
        status, verified, eligible, hard_failed = "verifier_inconsistent", False, False, False
        disqualifiers.append("verifier_passed_false_mismatch")
    elif counts["SUPPORTED"] > 0 and counts["ABSTAINED"] > 0:
        status, verified, eligible, hard_failed = "supported_with_abstained", False, False, False
    elif counts["SUPPORTED"] > 0:
        can_auto_verify = exact_match and not any_semantic_review
        status = "supported"
        if can_auto_verify and source_ir is not None:
            source_raw = str(getattr(source_ir, "raw_text", "") or "").replace("\r\n", "\n").replace("\r", "\n")
            if src.replace("\r\n", "\n").replace("\r", "\n") != source_raw:
                can_auto_verify = False
                status = "source_revision_requires_review"
        verified, eligible, hard_failed = can_auto_verify, True, False
    elif counts["ABSTAINED"] > 0:
        status, verified, eligible, hard_failed = "abstained_only", False, False, False
    else:
        status, verified, eligible, hard_failed = "no_verifiable_claims", False, False, False

    res.update(
        verification_mode=str(rep.get("verification_mode") or "deterministic"),
        status=status,
        verified=verified,
        eligible=eligible,
        hard_failed=hard_failed,
        verdict_counts=counts,
        claims=claims,
        caveat_warnings=caveat_warnings,
        disqualifying_reasons=disqualifiers,
    )
    return res


def compare_drafts_style_controlled(
    draft_a: str,
    draft_b: str,
    *,
    evidence_text: str = "",
    source_text: str = "",
    lint_fn: Optional[Callable[[str], Mapping[str, Any]]] = None,
    verify_fn: Optional[Callable[[str, str], Mapping[str, Any]]] = None,
) -> Dict[str, Any]:
    """Evidence-gated factual diagnostic comparator (no heuristic style votes; semantic judge always required)."""
    if not is_module_enabled("stages.craft"):
        return {
            "ok": True,
            "status": "detached",
            "methodology": "evidence_factual_diagnostic",
            "decision_basis": "module_detached",
            "semantic_judge_required": True,
            "semantic_endorsement": False,
            "winner": "tie",
            "margin": 0,
            "draft_a": {},
            "draft_b": {},
        }

    ev = evidence_text or ""
    has_evidence = bool(ev.strip())
    is_bare_ev = _is_bare_numeric_evidence(ev)
    bare_ev_vals = _extract_bare_values(ev) if is_bare_ev else set()
    src_ir = parse_document(source_text) if (source_text or "").strip() else None

    def _inspect(txt: str) -> Dict[str, Any]:
        s = txt or ""
        ir = parse_document(s)
        slop = audit_eq_slop(s)
        empty = is_empty_draft(s, ir)
        inv_ok, inv_issues = check_source_invariants(s, src_ir)
        allow_masked_protected = bool(src_ir is not None and inv_ok)
        blocking = 0
        review_count = 0
        advisory_count = 0
        lint_checked = False
        if lint_fn is not None:
            lint_checked = True
            lres = lint_fn(s)
            if isinstance(lres, Mapping):
                blocking = int(lres.get("blocking_count", 0))
                review_count = int(lres.get("review_count", 0))
                advisory_count = int(lres.get("advisory_count", 0))
        ev_diag = evaluate_draft_evidence(
            s,
            evidence_text=ev,
            verify_fn=verify_fn,
            doc_ir=ir,
            allow_masked_protected=allow_masked_protected,
            source_ir=src_ir,
        )
        lines = [ln.strip() for ln in ir.masked_raw[ir.body_start :].splitlines() if ln.strip()]
        md_ratio = round(sum(1 for ln in lines if re.match(r"^(?:[-*#]|\d+\.)\s+", ln)) / max(1, len(lines)), 3)
        bare_cov: Optional[float] = None
        bare_unmatched_count = 0
        if bare_ev_vals:
            cand_vals = _extract_bare_values(ir.masked_raw[ir.body_start :])
            bare_cov = round(len(cand_vals & bare_ev_vals) / max(1, len(bare_ev_vals)), 3)
            bare_unmatched_count = len(cand_vals - bare_ev_vals)
        disqualifiers = list(ev_diag["disqualifying_reasons"])
        if blocking > 0:
            disqualifiers.append(f"lint_blocking:{blocking}")
        eligible = (not empty) and inv_ok and (blocking == 0) and ev_diag["verified"]
        return {
            "is_empty": empty,
            "invariants_preserved": inv_ok,
            "invariant_issues": inv_issues,
            "eligible": eligible,
            "blocking_count": blocking,
            "review_count": review_count,
            "advisory_count": advisory_count,
            "lint_checked": lint_checked,
            "evidence_verified": ev_diag["verified"],
            "evidence_status": ev_diag["status"],
            "verdict_counts": ev_diag["verdict_counts"],
            "claims": ev_diag["claims"],
            "caveat_warnings": ev_diag["caveat_warnings"],
            "disqualifying_reasons": disqualifiers,
            "evidence": ev_diag,
            "bare_numeric_coverage": bare_cov,
            "bare_unmatched_numbers_count": bare_unmatched_count,
            "evidence_number_coverage": bare_cov,
            "unmatched_numbers_count": bare_unmatched_count,
            "slop_flags_count": slop["findings_count"],
            "sentence_cv": float(ir.metrics["sentence_cv"]),
            "markdown_density": md_ratio,
            "chars": len(s),
        }

    fa, fb = _inspect(draft_a), _inspect(draft_b)
    winner = "tie"
    margin = 0
    methodology = "evidence_factual_diagnostic"
    decision_basis = "missing_evidence_abstained"

    if not has_evidence:
        decision_basis = "missing_evidence_abstained"
    elif verify_fn is not None:
        a_ok = fa["eligible"]
        b_ok = fb["eligible"]
        a_viable = (not fa["is_empty"]) and fa["invariants_preserved"] and (fa["blocking_count"] == 0) and bool(fa["evidence"]["eligible"])
        b_viable = (not fb["is_empty"]) and fb["invariants_preserved"] and (fb["blocking_count"] == 0) and bool(fb["evidence"]["eligible"])
        if fa["evidence_status"] == "truth_detached" or fb["evidence_status"] == "truth_detached":
            decision_basis = "truth_detached_abstained"
        elif a_ok and not b_viable:
            winner, margin, decision_basis = "A", 1, "evidence_verified_sole_eligible"
        elif b_ok and not a_viable:
            winner, margin, decision_basis = "B", 1, "evidence_verified_sole_eligible"
        elif a_viable and b_viable:
            decision_basis = "both_verified_semantic_judge_required" if (a_ok and b_ok) else "both_supported_semantic_judge_required"
        else:
            decision_basis = "neither_verified_abstained"
    elif is_bare_ev:
        methodology = "bare_numeric_coverage_diagnostic"
        a_struct = (not fa["is_empty"]) and fa["invariants_preserved"] and (fa["blocking_count"] == 0)
        b_struct = (not fb["is_empty"]) and fb["invariants_preserved"] and (fb["blocking_count"] == 0)
        a_cov = float(fa["bare_numeric_coverage"] or 0.0) if a_struct else 0.0
        b_cov = float(fb["bare_numeric_coverage"] or 0.0) if b_struct else 0.0
        a_unm = int(fa["bare_unmatched_numbers_count"])
        b_unm = int(fb["bare_unmatched_numbers_count"])
        if a_struct and a_cov > 0.0 and (not b_struct or (a_cov > b_cov and a_unm <= b_unm) or (a_cov == b_cov and a_unm < b_unm)):
            winner, margin, decision_basis = "A", 1, "bare_numeric_coverage_diagnostic_only"
        elif b_struct and b_cov > 0.0 and (not a_struct or (b_cov > a_cov and b_unm <= a_unm) or (b_cov == a_cov and b_unm < a_unm)):
            winner, margin, decision_basis = "B", 1, "bare_numeric_coverage_diagnostic_only"
        else:
            decision_basis = "bare_numeric_coverage_tie"
    else:
        decision_basis = "unverified_no_verifier_abstained"

    return {
        "ok": True,
        "methodology": methodology,
        "decision_basis": decision_basis,
        "semantic_judge_required": True,
        "semantic_endorsement": False,
        "winner": winner,
        "margin": margin,
        "draft_a": fa,
        "draft_b": fb,
    }


_EXECUTED_CHECK_LABELS: Dict[str, Dict[str, str]] = {
    "zh-CN": {
        "lint": "内置核心规则与领域合规检查",
        "fact_verify": "草稿主张与实测材料的事实核对",
        "provenance_boundary": "写作要求与实测材料的溯源边界检查",
        "dynamic_rubric": "基于参考范文的节奏统计对照（范文不充当作者事实）",
        "cite_check": "参考文献与引用标识核验",
    },
    "en-US": {
        "lint": "Core built-in compliance and domain lint rules",
        "fact_verify": "Draft claim verification against supplied evidence",
        "provenance_boundary": "Boundary check separating assignment goals from supplied evidence",
        "dynamic_rubric": "Rhythm comparison against reference exemplars (exemplars never ground claims)",
        "cite_check": "Bibliography and citation verification",
    },
}


def build_reader_check(
    domain_id: str,
    *,
    text: str = "",
    has_evidence: bool = False,
    has_assignment_prompt: bool = False,
    has_exemplars: bool = False,
    audience: str = "",
    locale: str = "",
    platform: str = "",
    executed_checks: Optional[Sequence[str]] = None,
    lint_external_engines: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Build localized author self-check prompts, reporting machine_checked_scope only when checks actually ran."""
    prof = resolve_profile(domain_id)
    pid = prof["id"]
    draft_txt = text.strip() if isinstance(text, str) else ""
    audience_txt = audience.strip() if isinstance(audience, str) else ""
    platform_txt = platform.strip() if isinstance(platform, str) else ""
    eff_locale = resolve_locale(locale, domain_id=domain_id, texts=(draft_txt, audience_txt, platform_txt))
    guidance = get_profile_guidance(pid, locale=eff_locale)
    is_zh = eff_locale == "zh-CN"

    qs = list(guidance["reader_check_prompts"])
    author_context: Dict[str, str] = {}
    if audience_txt:
        author_context["audience"] = audience_txt
    if platform_txt:
        author_context["platform"] = platform_txt
    if author_context:
        if is_zh:
            bits = [
                f"读者：{audience_txt}" if audience_txt else "",
                f"平台：{platform_txt}" if platform_txt else "",
            ]
            ctx_label = "，".join(b for b in bits if b)
            qs.append(f"对照你设定的写作背景（{ctx_label}），背景铺垫、用词分寸与细节取舍是否合适？")
        else:
            bits = [
                f"audience: {audience_txt}" if audience_txt else "",
                f"platform: {platform_txt}" if platform_txt else "",
            ]
            ctx_label = ", ".join(b for b in bits if b)
            qs.append(f"Against your stated brief ({ctx_label}), do the context, register, and level of detail fit?")

    ran_keys = [str(c).strip() for c in (executed_checks or ()) if isinstance(c, str) and str(c).strip()]
    ext_engines = [str(e).strip() for e in (lint_external_engines or ()) if isinstance(e, str) and str(e).strip()]
    if ran_keys:
        label_map = dict(_EXECUTED_CHECK_LABELS[eff_locale])
        if ext_engines:
            joined = ", ".join(dict.fromkeys(ext_engines))
            label_map["lint"] = (
                f"{label_map['lint']}（含已运行外部引擎：{joined}）"
                if is_zh
                else f"{label_map['lint']} (external engines run: {joined})"
            )
        checked = [label_map.get(k, k) for k in dict.fromkeys(ran_keys)]
        mode = "audit_attached_prompts"
        boundary_note = (
            "已执行的机检仅覆盖上述规则，不代表目标读者认可、观点成立或已完成真实读者测试。"
            if is_zh
            else "Executed automated checks cover only the listed rules and do not mean real readers tested or approved the draft."
        )
    else:
        checked = []
        mode = "static_prompts_only"
        boundary_note = (
            "以下仅为静态作者自查与非引导式试读提示，并非自动化机检结论，也不代表已完成真实读者测试。"
            if is_zh
            else "These are static author self-check and non-leading feedback prompts only, not an automated check verdict and not feedback from real readers."
        )

    out: Dict[str, Any] = {
        "ok": True,
        "mode": mode,
        "profile_id": pid,
        "profile_family": guidance["family"],
        "strict_evidence_profile": bool(prof.get("strict_evidence")),
        "locale": eff_locale,
        "questions_for_author": qs,
        "stage_notes": dict(guidance["stage_notes"]),
        "boundary_note": boundary_note,
    }
    if author_context:
        out["author_context"] = author_context
    if checked:
        out["machine_checked_scope"] = checked
    _ = (has_evidence, has_assignment_prompt, has_exemplars)
    return out


__all__ = [
    "analyze_de_spin",
    "audit_eq_slop",
    "build_reader_check",
    "check_source_invariants",
    "compare_drafts_style_controlled",
    "evaluate_dfquad",
    "evaluate_draft_evidence",
    "is_empty_draft",
    "run_editorial_playbook",
    "run_hostile_review",
]
