"""12 orthogonal writing profiles replacing 32 overlapping v6 dictionaries, plus centralized routing and localized prompts."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .manifest import load_overlay

SUPPORTED_LOCALES: Tuple[str, str] = ("zh-CN", "en-US")

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_EN_DEFAULT_DOMAINS = frozenset({
    "newsletter",
    "open_source_launch",
    "landing_page",
    "api_docs",
    "tech_security_report",
    "screenplay",
    "launch_marketing",
    "screenplay_av",
})

PROFILES: Dict[str, Dict[str, Any]] = {
    "technical_doc": {
        "id": "technical_doc",
        "family": "academic_tech",
        "label": "Technical Docs / Postmortem / RFC",
        "formal": True,
        "use_harper": True,
        "use_vale": True,
        "cn_gates": ["ai_tells", "claude_list", "buzzword_soft"],
        "strict_evidence": True,
        "polish_mode": "formal-safe",
    },
    "academic": {
        "id": "academic",
        "family": "academic_tech",
        "label": "Academic Paper / Thesis (EN & ZH)",
        "formal": True,
        "use_harper": True,
        "use_vale": True,
        "cn_gates": ["ai_tells", "aigc_fp"],
        "strict_evidence": True,
        "polish_mode": "formal-safe",
    },
    "editorial_wechat": {
        "id": "editorial_wechat",
        "family": "deep_nonfiction",
        "label": "Longform Essay / WeChat / Newsletter",
        "formal": False,
        "use_harper": True,
        "use_vale": True,
        "cn_gates": ["ai_tells", "claude_list", "buzzword_strict"],
        "strict_evidence": False,
        "polish_mode": "balanced",
    },
    "launch_marketing": {
        "id": "launch_marketing",
        "family": "product_copy",
        "label": "Open-Source Launch / Product Copy",
        "formal": False,
        "use_harper": True,
        "use_vale": True,
        "cn_gates": ["ai_tells", "en_hype", "buzzword_strict"],
        "strict_evidence": False,
        "polish_mode": "balanced",
    },
    "ecommerce_ad": {
        "id": "ecommerce_ad",
        "family": "product_copy",
        "label": "E-Commerce Listing / CN Ad-Law Guard",
        "formal": False,
        "use_harper": False,
        "use_vale": False,
        "cn_gates": ["ai_tells", "cn_ad_law"],
        "strict_evidence": False,
        "polish_mode": "balanced",
    },
    "medical_clinical": {
        "id": "medical_clinical",
        "family": "academic_tech",
        "label": "Medical / Clinical / ISMP Safety",
        "formal": True,
        "use_harper": True,
        "use_vale": True,
        "cn_gates": ["ai_tells", "medical_ismp"],
        "strict_evidence": True,
        "polish_mode": "formal-safe",
    },
    "gov_official": {
        "id": "gov_official",
        "family": "business_official",
        "label": "GB/T 9704 Official Document",
        "formal": True,
        "use_harper": False,
        "use_vale": False,
        "cn_gates": ["ai_tells"],
        "strict_evidence": True,
        "polish_mode": "formal-safe",
    },
    "legal_patent": {
        "id": "legal_patent",
        "family": "academic_tech",
        "label": "Legal Contract / Patent Spec",
        "formal": True,
        "use_harper": True,
        "use_vale": False,
        "cn_gates": ["ai_tells"],
        "strict_evidence": True,
        "polish_mode": "formal-safe",
    },
    "business_memo": {
        "id": "business_memo",
        "family": "business_official",
        "label": "Executive Memo / PR-FAQ / PRD / Deck",
        "formal": True,
        "use_harper": True,
        "use_vale": True,
        "cn_gates": ["ai_tells", "claude_list", "buzzword_strict"],
        "strict_evidence": False,
        "polish_mode": "balanced",
    },
    "fiction_novel": {
        "id": "fiction_novel",
        "family": "fiction",
        "label": "Fiction / Web Novel (Qidian / Fanqie)",
        "formal": False,
        "use_harper": False,
        "use_vale": False,
        "cn_gates": ["ai_tells", "novel_cliche"],
        "strict_evidence": False,
        "polish_mode": "subtle",
    },
    "screenplay_av": {
        "id": "screenplay_av",
        "family": "fiction",
        "label": "Fountain Screenplay / Video Script",
        "formal": False,
        "use_harper": True,
        "use_vale": False,
        "cn_gates": ["ai_tells"],
        "strict_evidence": False,
        "polish_mode": "subtle",
    },
    "everyday_bilingual": {
        "id": "everyday_bilingual",
        "family": "everyday",
        "label": "Everyday Writing & Bilingual Localization",
        "formal": False,
        "use_harper": True,
        "use_vale": True,
        "cn_gates": ["ai_tells", "claude_list"],
        "strict_evidence": False,
        "polish_mode": "balanced",
    },
}

# Clean domain alias mapping so eval fixtures and callers work seamlessly without bloat.
DOMAIN_ALIASES: Dict[str, str] = {
    "tech_security_report": "technical_doc",
    "api_docs": "technical_doc",
    "academic_paper": "academic",
    "academic_thesis_zh": "academic",
    "wechat_article": "editorial_wechat",
    "zhihu_deep": "editorial_wechat",
    "newsletter": "editorial_wechat",
    "open_source_launch": "launch_marketing",
    "landing_page": "launch_marketing",
    "ecommerce_listing": "ecommerce_ad",
    "xiaohongshu_note": "ecommerce_ad",
    "medical_clinical": "medical_clinical",
    "gov_official": "gov_official",
    "patent_ip_spec": "legal_patent",
    "legal_contract": "legal_patent",
    "general_prose_biz": "business_memo",
    "prd_spec": "business_memo",
    "novel": "fiction_novel",
    "fiction": "fiction_novel",
    "novel_male": "fiction_novel",
    "novel_female": "fiction_novel",
    "screenplay": "screenplay_av",
    "everyday_writing": "everyday_bilingual",
    "bilingual_localization": "everyday_bilingual",
}

_FAMILY_GUIDANCE: Dict[str, Dict[str, Dict[str, Any]]] = {
    "fiction": {
        "zh-CN": {
            "sections": (
                ("1. 人物视角与当下处境", "明确叙事视角与当下场景，让方言、口吻与具体物件自然带出处境，不必硬塞设定说明，围绕「{topic}」展开。"),
                ("2. 对话潜台词与关系推进", "通过人物动作、停顿与错位对话推进关系变化，保留作者原有语感与人物分寸。"),
                ("3. 尾段细节与开放余韵", "用结尾一个具体细节回头改写读者对前文的理解，容许克制或开放收束，不必强造章末钩子。"),
            ),
            "reader_check_prompts": (
                "叙事视角是否稳固，人物方言、措辞和动作是否贴合各自处境？",
                "人物对话是否保留了潜台词和个人口吻，没有变成作者直接替人物讲道理？",
                "结尾细节是否能自然回扣或改变前文含义，同时允许克制或开放收束？",
                "若找真实读者试读，先问他们卡住或出戏的具体段落，不要先引导结论。",
            ),
        },
        "en-US": {
            "sections": (
                ("1. Point of View and Concrete Grounding", "Anchor perspective, voice, and physical specifics for {topic} without forcing exposition or formulaic hooks."),
                ("2. Subtext, Silence, and Friction", "Let what characters withhold, sidestep, or leave in silence carry weight alongside spoken lines."),
                ("3. Implied Change and Resonance", "Close on a concrete gesture or shift that implies change rather than explaining the theme aloud."),
            ),
            "reader_check_prompts": (
                "Does the point of view stay consistent, and does each line feel earned by the narrator or character?",
                "Where do silence, restraint, and implied change carry more weight than overt explanation?",
                "Does the ending honor the story's brief without forcing a neat moral or artificial cliffhanger?",
                "If you share this with real readers, ask what stayed with them and where they drifted before stating your intent.",
            ),
        },
    },
    "deep_nonfiction": {
        "zh-CN": {
            "sections": (
                ("1. 切入问题与标题边界", "交代「{topic}」面对的真实问题与讨论范围，确保标题承诺与正文证据严格匹配。"),
                ("2. 一手见闻与推论分层", "把实地观察、访谈或一手记录与作者推论明确分开，缺失处标明 [RETRIEVE: {topic} 的一手核验材料]。"),
                ("3. 另一方视角与反例", "主动呈现当事另一方或反对意见的合理之处，写清哪些情况不在当前结论范围内。"),
                ("4. 留给读者的判断依据", "交代推论成立的前提与尚未证实之处，让读者凭材料自行判断，不必硬塞行动号召。"),
            ),
            "reader_check_prompts": (
                "一手见闻、原始材料与作者推论是否分界清楚，没有把推测写成已证实事实？",
                "标题与小标题是否守住了正文证据能支撑的边界，没有过度概括？",
                "是否认真呈现了另一方视角或最强反例，而不是只挑容易反驳的说法？",
                "找真实读者试读时，先请他们指出最难信服的一处推论，不要先解释你的立场。",
            ),
        },
        "en-US": {
            "sections": (
                ("1. Subject Line Limits and Core Question", "State the concrete question for {topic} and keep the subject line or headline strictly inside what the body proves."),
                ("2. Primary Documents and Grounded Notes", "Separate primary documents, quotes, and records from commentary, marking gaps with [RETRIEVE: primary documents for {topic}]."),
                ("3. Counterexamples and Opposing View", "Surface the strongest counterexample or opposing reading and note where your argument stops applying."),
                ("4. Reader Takeaway and Open Questions", "Close with clear scope boundaries and unresolved questions instead of overclaiming certainty."),
            ),
            "reader_check_prompts": (
                "Are primary documents and direct observations clearly separated from your own inference?",
                "Does the subject line or headline stay strictly within what the body substantiates?",
                "Did you address the strongest counterexample or opposing perspective fairly?",
                "When sharing with real readers, ask which claim made them pause for a source before explaining your view.",
            ),
        },
    },
    "product_copy": {
        "zh-CN": {
            "sections": (
                ("1. 适用场景与明确交付", "说明「{topic}」解决的具体问题和实际交付内容，只写有依据的事实，不堆砌绝对化形容词。"),
                ("2. 规格清单、价格与限制条件", "在价格附近并排写清完整套餐清单、使用限制与前置条件，缺失项标明 [RETRIEVE: {topic} 的核实规格与交付细则]。"),
                ("3. 不适合人群与主动劝退", "直白说明谁不适合购买或使用，以及尚未测试的场景，让不匹配的读者放心退出。"),
                ("4. 下单前核对与退出路径", "交代售后、退改或试用边界，确保读者接受前已看清全部关键限制。"),
            ),
            "reader_check_prompts": (
                "在价格或购买入口附近，是否清楚列出了完整套餐内容、额外条件与使用限制？",
                "是否直白说明了哪些人不适合这套方案，让不匹配的读者能放心放弃？",
                "未实测的效果或适用前提是否诚实写明，没有用绝对化或模糊夸大词代替事实？",
                "请真实读者试读时，先问他们下单前还不敢确定的细节，避免引导性提问。",
            ),
        },
        "en-US": {
            "sections": (
                ("1. Concrete Offer and Scope", "State plainly what {topic} delivers and what problem it fits, using only verifiable facts."),
                ("2. Pricing, Bundle, Shipping, and Limits", "Place exact bundle contents, shipping terms, and usage limits beside the price, marking gaps with [RETRIEVE: verified pricing, shipping, and limits for {topic}]."),
                ("3. Renewal, Exit, and Unsuitable Fit", "Explain renewal terms, cancellation or exit steps, and who should decline before asking anyone to accept."),
                ("4. Decision Checklist Before Accepting", "Give readers the concrete facts needed to decide cleanly, including support or refund boundaries."),
            ),
            "reader_check_prompts": (
                "Are exact deliverables, bundle contents, shipping details, and limits shown clearly near the price?",
                "Are renewal terms and cancellation or exit steps clear before a reader accepts or checks out?",
                "Can readers who should not buy or adopt this tell immediately and opt out cleanly?",
                "If you ask real readers to review the page, ask what still feels vague or risky before defending the offer.",
            ),
        },
    },
    "everyday": {
        "zh-CN": {
            "sections": (
                ("1. 沟通目的与背景", "直接说明写给谁、为什么写以及「{topic}」需要处理的具体事项，不必套用营销或说服模板。"),
                ("2. 关键事实与细节", "按对方需要列出时间、前提与待核对信息，缺失细节标明 [RETRIEVE: {topic} 的核实细节与关键事实]。"),
                ("3. 明确回应或后续安排", "说清期望的回复、决定或下一步，保留自然得体的日常语气。"),
            ),
            "reader_check_prompts": (
                "对方能否直接看懂你的主要目的或核心信息，不需要来回追问背景？",
                "时间、前提和待确认细节是否完整准确，没有遗漏或臆测？",
                "语气是否贴合你原本的表达和双方关系，没有生硬的模板腔或推销感？",
                "如需提前把关，请真实读者读完后直接复述他们理解的重点，看是否与你本意一致。",
            ),
        },
        "en-US": {
            "sections": (
                ("1. Purpose and Context", "State why you are writing about {topic} and what the reader needs first, without forcing a sales pitch."),
                ("2. Concrete Facts and Details", "Include the dates, constraints, and specifics the reader depends on, marking gaps with [RETRIEVE: verified details for {topic}]."),
                ("3. Clear Ask or Follow-Up", "Close with any needed reply, decision, or next step in your own natural register."),
            ),
            "reader_check_prompts": (
                "Can the reader immediately tell your main point or ask without hunting for context?",
                "Are all needed dates, constraints, and facts accurate and free of guessed details?",
                "Does the tone preserve your natural voice instead of sounding templated or pushy?",
                "If you test the draft with a real reader, ask what they think the next step is before telling them.",
            ),
        },
    },
    "academic_tech": {
        "zh-CN": {
            "sections": (
                ("1. 问题定义与基线口径", "[RETRIEVE: {topic} 的可复现基线指标、环境前提与失败复现条件]"),
                ("2. 核心机制与一手证据", "[RETRIEVE: {topic} 的实测数据、架构证据或原始条款依据]"),
                ("3. 边界条件、权衡与失效场景", "[REASON: {topic} 的失效模式、成本权衡与反例边界]"),
                ("4. 验证与可复现标准", "[REASON: {topic} 的可执行验收与复核步骤]"),
            ),
            "reader_check_prompts": (
                "每个数字、基线和结论是否都能溯源到真实一手材料或实验记录？",
                "最挑剔的审稿人、法务或工程师第一眼会质疑哪一条假设或边界条件？",
                "是否存在未标注前提的过度泛化，或把任务目标写成了实测结果？",
                "请同行真实读者复核时，先问他们觉得哪一处证据最薄弱，不要先辩解。",
            ),
        },
        "en-US": {
            "sections": (
                ("1. Problem Statement and Baseline", "[RETRIEVE: reproducible baseline metrics, environment assumptions, and failure case for {topic}]"),
                ("2. Core Mechanism and Grounded Evidence", "[RETRIEVE: measured numbers, architecture evidence, or primary source records for {topic}]"),
                ("3. Trade-Offs, Limits, and Failure Modes", "[REASON: explicit failure modes, cost, and scope boundaries for {topic}]"),
                ("4. Verification and Reproducibility", "[REASON: executable acceptance checks and verification steps for {topic}]"),
            ),
            "reader_check_prompts": (
                "Can every number, baseline, and conclusion trace back to primary records or measured runs?",
                "Which assumption or scope boundary would a skeptical reviewer, engineer, or counsel challenge first?",
                "Did any assignment goal slip into the draft phrased as an observed result?",
                "When sharing with a real peer, ask where they would demand stronger evidence before explaining your defense.",
            ),
        },
    },
    "business_official": {
        "zh-CN": {
            "sections": (
                ("1. 决策背景与范围", "说明「{topic}」要解决的决策或公务事项，以及明确的适用与不适用范围。"),
                ("2. 事实依据与关键数据", "列出可核查的数据、条款或进展依据，缺失项标明 [RETRIEVE: {topic} 的核实数据与依据]。"),
                ("3. 风险、权衡与取舍", "[REASON: {topic} 的执行风险、成本权衡与明确不做的事项]"),
                ("4. 责任分工与后续节点", "[REASON: {topic} 的具体负责人、时间节点与复核方式]"),
            ),
            "reader_check_prompts": (
                "核心结论、决策事项与适用范围是否在开头清晰交代？",
                "已核实事实、目标计划与待补数据是否区分清楚，没有混淆？",
                "成本、风险、不做清单以及责任节点是否具体可核查？",
                "请真实协作者试读时，先问他们对范围和分工的理解，看是否存在歧义。",
            ),
        },
        "en-US": {
            "sections": (
                ("1. Decision Context and Scope", "State the decision or policy question for {topic}, including explicit in-scope and out-of-scope boundaries."),
                ("2. Grounded Facts and Records", "Present verified numbers, milestones, or policy records, marking gaps with [RETRIEVE: verified records for {topic}]."),
                ("3. Risks, Trade-Offs, and Non-Goals", "[REASON: key execution risks, opportunity costs, and explicit non-goals for {topic}]"),
                ("4. Owners and Next Checkpoints", "[REASON: named owners, target dates, and review criteria for {topic}]"),
            ),
            "reader_check_prompts": (
                "Are the core decision, scope, and non-goals clear from the opening?",
                "Are verified facts kept distinct from goals, estimates, or unconfirmed targets?",
                "Are costs, top risks, owners, and concrete review dates specified?",
                "When sharing with a real colleague, ask what feels unclear about scope or ownership before explaining.",
            ),
        },
    },
}


def resolve_profile(domain_or_profile: str = "everyday_bilingual") -> Dict[str, Any]:
    """Resolve a profile ID or domain alias, merging any machine-local overlay overrides."""
    raw = (domain_or_profile or "everyday_bilingual").strip().lower()
    pid = raw if raw in PROFILES else DOMAIN_ALIASES.get(raw, "everyday_bilingual")
    prof = dict(PROFILES[pid])
    prof["requested_domain"] = raw
    ov = load_overlay()
    ov_profs = ov.get("domain_overrides") or ov.get("profiles") or ov.get("domains") or {}
    if isinstance(ov_profs, Mapping):
        extra = ov_profs.get(raw) or ov_profs.get(pid)
        if isinstance(extra, Mapping):
            prof["overlay_applied"] = True
            prof["overlay_rules"] = dict(extra)
    return prof


def profile_family(domain_or_profile: str = "everyday_bilingual") -> str:
    """Return the canonical routing family for a profile ID or domain alias."""
    return str(resolve_profile(domain_or_profile)["family"])


def normalize_locale(locale: Optional[str] = None) -> str:
    """Validate and canonicalize an explicit locale ('zh-CN' or 'en-US'), or return '' when omitted."""
    if locale is None:
        return ""
    if not isinstance(locale, str):
        raise ValueError(f"Unsupported locale {locale!r}. Choose: zh-CN, en-US.")
    raw = locale.strip()
    if not raw:
        return ""
    low = raw.lower()
    if low == "zh-cn":
        return "zh-CN"
    if low == "en-us":
        return "en-US"
    raise ValueError(f"Unsupported locale '{locale}'. Choose: zh-CN, en-US.")


def resolve_locale(
    locale: Optional[str] = None,
    *,
    domain_id: str = "everyday_bilingual",
    texts: Sequence[str] = (),
) -> str:
    """Resolve explicit locale or deterministically pick a default locale from supplied inputs."""
    explicit = normalize_locale(locale)
    if explicit:
        return explicit
    has_latin = False
    for item in texts:
        if not isinstance(item, str) or not item.strip():
            continue
        if _CJK_RE.search(item):
            return "zh-CN"
        if _LATIN_RE.search(item):
            has_latin = True
    if has_latin:
        return "en-US"
    raw = (domain_id or "everyday_bilingual").strip().lower()
    return "en-US" if raw in _EN_DEFAULT_DOMAINS else "zh-CN"


_HEADING_NUM_RE = re.compile(r"^\d+\.\s*")


def _clean_heading(heading: str) -> str:
    return _HEADING_NUM_RE.sub("", heading).strip()


def _fill_generic_topic(text: str, *, locale: str) -> str:
    if locale == "zh-CN":
        return text.replace("{topic} 的", "本主题的").replace("{topic}", "本主题")
    return text.replace("{topic}", "this topic")


def _derive_perspectives(
    sections: Sequence[Tuple[str, str]],
    prompts: Sequence[str],
) -> List[Dict[str, Any]]:
    headings = [_clean_heading(h) for h, _ in sections]
    if not headings:
        return []
    last_idx = len(headings) - 1
    out: List[Dict[str, Any]] = []
    for idx, title in enumerate(headings):
        if idx < last_idx:
            qs = [prompts[idx]] if idx < len(prompts) else []
        else:
            qs = list(prompts[idx:]) if idx < len(prompts) else ([prompts[-1]] if prompts else [])
        out.append({"perspective": title, "questions": qs})
    return out


def _derive_stage_notes(
    sections: Sequence[Tuple[str, str]],
    prompts: Sequence[str],
    *,
    locale: str,
) -> Dict[str, str]:
    subject_raw = sections[0][1] if sections else ""
    drafting_raw = sections[1][1] if len(sections) > 1 else subject_raw
    revision_raw = prompts[-1] if prompts else (sections[-1][1] if sections else "")
    return {
        "subject": _fill_generic_topic(subject_raw, locale=locale),
        "drafting": _fill_generic_topic(drafting_raw, locale=locale),
        "revision": _fill_generic_topic(revision_raw, locale=locale),
    }


def get_profile_guidance(
    domain_or_profile: str = "everyday_bilingual",
    *,
    locale: str = "en-US",
) -> Dict[str, Any]:
    """Return localized prewrite and reader-check editorial guidance for a resolved profile."""
    prof = resolve_profile(domain_or_profile)
    fam = str(prof["family"])
    loc = normalize_locale(locale) or "en-US"
    spec = _FAMILY_GUIDANCE.get(fam, _FAMILY_GUIDANCE["everyday"])[loc]
    sections = list(spec["sections"])
    prompts = list(spec["reader_check_prompts"])
    return {
        "profile_id": prof["id"],
        "family": fam,
        "locale": loc,
        "sections": sections,
        "perspectives": _derive_perspectives(sections, prompts),
        "stage_notes": _derive_stage_notes(sections, prompts, locale=loc),
        "reader_check_prompts": prompts,
    }


def list_profiles() -> List[Dict[str, Any]]:
    return [
        {"id": k, "label": v["label"], "formal": v["formal"], "polish_mode": v["polish_mode"]}
        for k, v in PROFILES.items()
    ]


__all__ = [
    "DOMAIN_ALIASES",
    "PROFILES",
    "SUPPORTED_LOCALES",
    "get_profile_guidance",
    "list_profiles",
    "normalize_locale",
    "profile_family",
    "resolve_locale",
    "resolve_profile",
]
