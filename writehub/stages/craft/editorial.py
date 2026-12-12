"""Editorial playbooks, honest Reverse De-Spin, DF-QuAD math, negation-aware Hostile Review, EQ-Slop, transparent Compare & Reader Check."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ...kernel.doc import compile_safe_user_regex, parse_document
from ...kernel.manifest import is_module_enabled
from ...kernel.profiles import resolve_profile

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


def compare_drafts_style_controlled(draft_a: str, draft_b: str, *, evidence_text: str = "") -> Dict[str, Any]:
    """Transparent factual comparator (replaces opaque magic-number formulas; uses deterministic evidence & anti-slop dominance)."""
    ev_nums = set(_NUM_RE.findall(evidence_text or ""))

    def _facts(txt: str) -> Dict[str, Any]:
        ir = parse_document(txt or "")
        slop = audit_eq_slop(txt or "")
        nums = set(_NUM_RE.findall(txt or ""))
        ev_cov = round(len(nums & ev_nums) / max(1, len(ev_nums)), 3) if ev_nums else None
        invented = sorted(nums - ev_nums) if ev_nums else []
        lines = [ln.strip() for ln in ir.masked_raw[ir.body_start :].splitlines() if ln.strip()]
        md_ratio = round(sum(1 for ln in lines if re.match(r"^(?:[-*#]|\d+\.)\s+", ln)) / max(1, len(lines)), 3)
        return {
            "evidence_number_coverage": ev_cov,
            "unmatched_numbers_count": len(invented),
            "slop_flags_count": slop["findings_count"],
            "sentence_cv": float(ir.metrics["sentence_cv"]),
            "markdown_density": md_ratio,
            "chars": len(txt or ""),
        }

    fa, fb = _facts(draft_a), _facts(draft_b)
    a_wins, b_wins = 0, 0
    if ev_nums:
        if (fa["evidence_number_coverage"] or 0.0) > (fb["evidence_number_coverage"] or 0.0):
            a_wins += 2
        elif (fb["evidence_number_coverage"] or 0.0) > (fa["evidence_number_coverage"] or 0.0):
            b_wins += 2
        if fa["unmatched_numbers_count"] < fb["unmatched_numbers_count"]:
            a_wins += 1
        elif fb["unmatched_numbers_count"] < fa["unmatched_numbers_count"]:
            b_wins += 1
    if fa["slop_flags_count"] < fb["slop_flags_count"]:
        a_wins += 1
    elif fb["slop_flags_count"] < fa["slop_flags_count"]:
        b_wins += 1
    if fa["markdown_density"] < fb["markdown_density"] - 0.15:
        a_wins += 1
    elif fb["markdown_density"] < fa["markdown_density"] - 0.15:
        b_wins += 1
    winner = "A" if a_wins > b_wins else ("B" if b_wins > a_wins else "tie")
    return {
        "ok": True,
        "methodology": "deterministic_factual_dominance",
        "semantic_judge_required": winner == "tie",
        "winner": winner,
        "margin": abs(a_wins - b_wins),
        "draft_a": fa,
        "draft_b": fb,
    }


def build_reader_check(
    domain_id: str,
    *,
    has_evidence: bool = False,
    has_assignment_prompt: bool = False,
    has_exemplars: bool = False,
) -> Dict[str, Any]:
    """Restored Turn 13 reader-oriented self-check & explicit machine-audit boundary statement."""
    prof = resolve_profile(domain_id)
    pid = prof["id"]
    if pid in ("fiction_novel", "screenplay_av"):
        qs = [
            "开篇前 300 字是否让读者立刻进入人物处境，而不是大段设定说明？",
            "角色对话听起来像活人说话，还是像作者借角色嘴巴讲道理？",
            "读完这一节，读者有没有一个具体理由想点下一章？",
        ]
    elif pid in ("academic", "technical_doc", "medical_clinical", "legal_patent"):
        qs = [
            "每个数字、基线和结论是否都能溯源到真实一手材料或实验记录？",
            "最挑剔的审稿人/法务/工程师第一眼会质疑哪一条假设或边界条件？",
            "是否存在未标注前提的过度泛化或把任务目标写成了实测结果？",
        ]
    elif pid in ("ecommerce_ad", "launch_marketing"):
        qs = [
            "买家最关心的交付物、价格、运行条件与不适用边界是否说清了？",
            "未实测的效果是否老实说明了尚未实测，而不是用模糊夸大词蒙混？",
            "删掉所有形容词后，剩下的事实本身还足以让人下单/试用吗？",
        ]
    else:
        qs = [
            "收件人/读者 5 秒内能看懂你的核心结论或诉求吗？",
            "有没有删掉客套废话、保留了真正有信息量的细节与下一步动作？",
        ]
    checked = ["语法/拼写/排版与领域合规规则"]
    if has_evidence:
        checked.append("草稿主张与实测材料的原子事实对账")
    if has_assignment_prompt:
        checked.append("写作要求(目标) vs 实测材料的溯源边界")
    if has_exemplars:
        checked.append("基于参考范文的动态节奏标尺(范文严禁充当作者事实)")
    return {
        "ok": True,
        "profile_id": pid,
        "questions_for_author": qs,
        "machine_checked_scope": checked,
        "boundary_note": "机检通过只代表已查项未踩红线，不等于目标读者满意、观点深刻或原创度高。",
    }


__all__ = [
    "analyze_de_spin",
    "audit_eq_slop",
    "build_reader_check",
    "compare_drafts_style_controlled",
    "evaluate_dfquad",
    "run_editorial_playbook",
    "run_hostile_review",
]
