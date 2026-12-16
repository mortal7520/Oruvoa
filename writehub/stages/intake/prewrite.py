"""Evidence-grounded prewrite planner: combines task prompt, author context, evidence notes & localized profile guidance."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional

from ...kernel import contracts
from ...kernel.manifest import is_module_enabled
from ...kernel.profiles import get_profile_guidance, resolve_locale, resolve_profile


_FEEDBACK_RETEST_QUESTIONS: Dict[str, Dict[str, str]] = {
    "zh-CN": {
        "missing_evidence": "改稿后请让读者核对：关键判断旁是否已补上可核查的一手依据，或明确标出待核验？",
        "too_long_or_slow": "改稿后请让读者试读开头：前两段是否已交代核心问题并删去多余铺垫？",
        "unclear_steps": "改稿后请让读者按文内步骤试跑一遍：是否仍会在某一步卡住或缺少前提条件？",
        "ai_tone_complaint": "改稿后请朗读并请读者标出：哪些句子仍像套话或模板过渡，需要换成具体说法？",
    },
    "en-US": {
        "missing_evidence": "Retest with a reader whether each key claim now cites checkable primary evidence or clearly marks what is unverified.",
        "too_long_or_slow": "Retest the opening with a reader to verify the core point lands early and slow preamble has been trimmed.",
        "unclear_steps": "Ask a reader to follow the steps cold and point out any missing prerequisite or step where they get stuck.",
        "ai_tone_complaint": "Read the draft aloud and ask a reader to flag any lines that still sound stiff, generic, or template-driven.",
    },
}


def _clean_context_str(val: Any) -> str:
    return val.strip() if isinstance(val, str) else ""


def _build_reader_feedback_section(raw_feedback: Mapping[str, Any], *, is_zh: bool) -> tuple[Dict[str, Any], str]:
    loc = "zh-CN" if is_zh else "en-US"
    q_map = _FEEDBACK_RETEST_QUESTIONS[loc]
    doc_id = _clean_context_str(raw_feedback.get("doc_id"))
    platform = _clean_context_str(raw_feedback.get("platform"))
    raw_status = _clean_context_str(raw_feedback.get("status"))
    raw_rc = raw_feedback.get("records_count", 0)
    rec_count = raw_rc if (isinstance(raw_rc, int) and not isinstance(raw_rc, bool) and raw_rc >= 0) else 0
    clean_counts: Dict[str, int] = {}
    raw_counts = raw_feedback.get("signal_counts")
    if isinstance(raw_counts, Mapping):
        for sig, cnt in raw_counts.items():
            if sig in q_map and isinstance(cnt, int) and not isinstance(cnt, bool) and cnt > 0:
                clean_counts[sig] = cnt

    if raw_status in ("store_disabled", "telemetry_detached"):
        status = raw_status
        rec_count = 0
        clean_counts = {}
    elif rec_count == 0:
        status = "no_records"
        clean_counts = {}
    elif clean_counts:
        status = "signals_attached"
    else:
        status = "no_friction_signals"

    retest_questions = [q_map[sig] for sig in clean_counts] if status == "signals_attached" else []
    fb_out: Dict[str, Any] = {
        "status": status,
        "provenance": {
            "doc_id": doc_id,
            "platform": platform,
            "records_count": rec_count,
        },
        "signal_counts": clean_counts if status == "signals_attached" else {},
        "retest_questions": retest_questions,
        "boundary_note": (
            "以上仅为历史读者评论中的粗粒度关键词信号计数（带噪声，非已核验素材或读者结论），仅用于改稿后人工试读复测。"
            if is_zh
            else "These are noisy keyword-signal counts from prior reader comments, not verified evidence or reader approval, for human retesting only."
        )
        if status == "signals_attached"
        else (
            "未读取到可用的历史读者摩擦信号，不生成推测性观察。"
            if is_zh
            else "No usable prior reader friction signals were found, so no observations are generated."
        ),
    }
    if retest_questions:
        fb_out["actionable_question"] = retest_questions[0]

    md_block = ""
    if status == "signals_attached" and retest_questions:
        if is_zh:
            q_lines = "\n".join(f"- **人工复测问题**：{q}" for q in retest_questions)
            md_block = (
                "## 可选历史读者反馈信号（带噪声提示，非已核验素材）\n\n"
                f"> {fb_out['boundary_note']}\n\n"
                f"{q_lines}"
            )
        else:
            q_lines = "\n".join(f"- **Human retest question**: {q}" for q in retest_questions)
            md_block = (
                "## Opt-in Prior Reader Friction Signals (Noisy Signals, NOT Evidence)\n\n"
                f"> {fb_out['boundary_note']}\n\n"
                f"{q_lines}"
            )
    return fb_out, md_block


def build_prewrite_plan(
    topic: str,
    *,
    domain_id: str = "everyday_bilingual",
    assignment_prompt: str = "",
    evidence_snippets: Any = (),
    evidence_text: Any = "",
    recon_summary: Optional[Mapping[str, Any]] = None,
    target_words: Optional[int] = None,
    perspectives: int = 3,
    audience: str = "",
    locale: str = "",
    platform: str = "",
    reader_feedback: Optional[Mapping[str, Any]] = None,
    include_outline: bool = True,
) -> Dict[str, Any]:
    """Build a prewrite plan retaining user-supplied evidence (pending verification), author context & localized guidance."""
    if not is_module_enabled("stages.intake"):
        return {"ok": True, "status": "detached", "topic": topic, "sections": []}

    if not isinstance(include_outline, bool):
        raise ValueError("include_outline must be a boolean.")
    raw_topic = _clean_context_str(topic)
    platform_txt = _clean_context_str(platform)
    tw = int(target_words) if (target_words is not None and int(target_words) > 0) else None

    prof = resolve_profile(domain_id)
    constraints: Dict[str, Any] = {}
    if platform_txt:
        constraints["platform"] = platform_txt
    if tw is not None:
        constraints["target_words"] = tw

    task = contracts.WritingTask.from_sources(
        evidence_snippets,
        evidence_text,
        domain_id=prof["id"],
        title=raw_topic or "Untitled Topic",
        assignment_prompt=_clean_context_str(assignment_prompt),
        audience=_clean_context_str(audience),
        constraints=constraints,
    )
    evidence_items: List[Dict[str, Any]] = [
        {
            "id": f"E{idx}",
            "index": idx,
            "source_role": "evidence",
            "verification_status": "pending_verification",
            "text": item,
        }
        for idx, item in enumerate(task.evidence_items, start=1)
    ]

    platform_val = str(task.constraints.get("platform") or "")
    target_word_val = task.constraints.get("target_words")
    eff_locale = resolve_locale(
        locale,
        domain_id=domain_id,
        texts=(raw_topic, task.assignment_prompt, task.audience, platform_val, *task.evidence_items),
    )
    guidance = get_profile_guidance(task.domain_id, locale=eff_locale)
    fam = guidance["family"]
    bank = guidance["perspectives"]
    chosen = bank[: max(1, min(len(bank), int(perspectives)))]
    stage_notes = guidance["stage_notes"]
    reader_prompts = guidance["reader_check_prompts"]

    sections: List[Dict[str, Any]] = [
        {"heading": heading, "guidance": guide_tpl.replace("{topic}", task.title)}
        for heading, guide_tpl in guidance["sections"]
    ] if include_outline else []

    author_context: Dict[str, str] = {}
    if task.audience:
        author_context["audience"] = task.audience
    if platform_val:
        author_context["platform"] = platform_val

    is_zh = eff_locale == "zh-CN"

    md_parts = [f"# {task.title}"]
    if task.assignment_prompt:
        if is_zh:
            md_parts.append(f"> **写作要求（任务目标，非已核验素材）**：{task.assignment_prompt}")
        else:
            md_parts.append(f"> **Assignment Boundary (Goal, NOT Proven Evidence)**: {task.assignment_prompt}")
    ctx_summary = ""
    if author_context:
        if is_zh:
            ctx_bits = [
                f"读者对象：{task.audience}" if task.audience else "",
                f"发布平台：{platform_val}" if platform_val else "",
            ]
            ctx_summary = "，".join(b for b in ctx_bits if b)
            md_parts.append(f"> **作者预设语境（写作背景，非已核验素材）**：{ctx_summary}")
        else:
            ctx_bits = [
                f"Audience: {task.audience}" if task.audience else "",
                f"Platform: {platform_val}" if platform_val else "",
            ]
            ctx_summary = ", ".join(b for b in ctx_bits if b)
            md_parts.append(f"> **Author Context (Brief, NOT Proven Evidence)**: {ctx_summary}")
    if target_word_val is not None:
        if is_zh:
            md_parts.append(f"> **参考篇幅（仅作弹性参考，不必均分各节）**：约 {target_word_val} 字")
        else:
            md_parts.append(f"> **Advisory Length Target (Allocate by Substance, Not Equal Splits)**: ~{target_word_val} words")
    if evidence_items:
        if is_zh:
            ev_blocks = [
                "## 已提供素材（Pending Verification / 待核验）",
                "> 以下保留作者提供的原始素材，已规范换行并去重，当前状态为待核验，不视为已证实结论。",
            ]
        else:
            ev_blocks = [
                "## Supplied Evidence (Pending Verification)",
                "> Writer-supplied source material retained below with normalized line endings and deduplication, status pending verification.",
            ]
        for entry in evidence_items:
            ev_blocks.append(f"### {entry['index']}. [{entry['id']}]\n\n{entry['text']}")
        md_parts.append("\n\n".join(ev_blocks))
    for s in sections:
        md_parts.append(f"## {s['heading']}\n\n{s['guidance']}")
    if reader_prompts:
        reader_question = reader_prompts[-1]
        if is_zh:
            ctx_prefix = f"结合背景（{ctx_summary}）：" if ctx_summary else ""
            md_parts.append(f"## 真实读者试读问题（非引导式）\n\n- {ctx_prefix}{reader_question}")
        else:
            ctx_prefix = f"Context ({ctx_summary}): " if ctx_summary else ""
            md_parts.append(f"## Real-Reader Testing Question (Non-Leading)\n\n- {ctx_prefix}{reader_question}")

    fb_out: Optional[Dict[str, Any]] = None
    if isinstance(reader_feedback, Mapping):
        fb_out, fb_md = _build_reader_feedback_section(reader_feedback, is_zh=is_zh)
        if fb_md:
            md_parts.append(fb_md)

    out: Dict[str, Any] = {
        "ok": True,
        "topic": task.title,
        "profile_id": task.domain_id,
        "profile_family": fam,
        "strict_evidence_profile": bool(prof.get("strict_evidence")),
        "locale": eff_locale,
        "grounded_evidence_count": len(evidence_items),
        "evidence_items": evidence_items,
        "perspectives": chosen,
        "stage_notes": stage_notes,
        "sections": sections,
        "outline_markdown": "\n\n".join(md_parts) + "\n",
    }
    if author_context:
        out["author_context"] = author_context
    if target_word_val is not None:
        out["target_words"] = target_word_val
    if recon_summary:
        out["recon_calibration"] = dict(recon_summary)
    if fb_out is not None:
        out["reader_feedback"] = fb_out
    return out


__all__ = ["build_prewrite_plan"]
