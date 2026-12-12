"""Unified semantic publishing router (pdf/docx/redline/epub/slides/wechat/screenplay/card/views) + v8 legacy format aliases."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

from ... import __version__
from ...connectors.convert_oss import (
    audit_weavon_loss,
    convert_tylax,
    convert_typlite,
    convert_weavon,
    convert_zhconv,
    diff_weavon,
    rasterize_svg_resvg,
)
from ...connectors.publish_oss import compile_afterwriting, compile_marp, compile_typst, publish_wenyan_draft, render_wenyan
from ...kernel.contracts import coerce_bool
from ...kernel.manifest import get_slot_provider, is_module_enabled
from .derive_views import build_storyboard_json, build_syndication_feeds, derive_markdown_views, render_svg_card
from .epub3 import compile_epub3
from .redline_docx import build_docx, build_redline_docx

SEMANTIC_FORMATS: Tuple[str, ...] = (
    "pdf", "svg", "docx", "redline", "epub", "slides", "wechat", "screenplay",
    "latex", "markdown", "zhconv", "card", "views", "storyboard", "feeds",
    "critic_diff", "critic_apply", "origin_proof", "loss_audit",
)

PUBLISH_FORMATS: Tuple[str, ...] = (
    *SEMANTIC_FORMATS,
    # Backward-compatible v8 explicit engine format aliases
    "typst_pdf", "typst_svg", "weavon_docx", "weavon_epub", "weavon_pdf", "weavon_latex", "weavon_html",
    "weavon_audit", "weavon_diff", "tylax_t2l", "tylax_l2t", "typlite",
    "marp_html", "marp_pptx", "marp_pdf", "marp_notes", "marp_png",
    "wenyan", "wenyan_publish", "afterwriting", "redline_docx", "epub3", "svg_card", "svg_png", "resvg",
)


def publish_document(
    fmt: str,
    text: str,
    *,
    origin_proof_fn: Optional[Callable[..., Dict[str, Any]]] = None,
    critic_diff_fn: Optional[Callable[[str, str], Dict[str, Any]]] = None,
    critic_apply_fn: Optional[Callable[..., Dict[str, Any]]] = None,
    **kw: Any,
) -> Dict[str, Any]:
    """Route semantic or explicit publishing formats through declared capability slots (pdf_typesetter/docx_engine/epub_engine)."""
    if not is_module_enabled("stages.publish"):
        return {"ok": False, "status": "module_detached", "module": "stages.publish", "error": "stages.publish is detached"}

    f = (fmt or "pdf").strip().lower()
    out_p = Path(kw["out_path"]).resolve() if kw.get("out_path") else None

    # Clean semantic formats routed by capability slots
    if f == "pdf":
        prov = get_slot_provider("pdf_typesetter")
        if prov == "weavon":
            return convert_weavon(text, from_fmt=kw.get("from_fmt", "markdown"), to_fmt="pdf", out_path=out_p, pdf_check=coerce_bool(kw.get("pdf_check"), False))
        return compile_typst(text, title=kw.get("title", "Document"), fmt="pdf", template=kw.get("template", "default"), bib_text=kw.get("bib_text", ""), bib_style=kw.get("bib_style", "gb-7714-2015-numeric"), data_json=kw.get("data_json", ""), out_path=out_p, raw_typst=coerce_bool(kw.get("raw_typst"), False))
    if f == "svg":
        return compile_typst(text, title=kw.get("title", "Document"), fmt="svg", template=kw.get("template", "default"), bib_text=kw.get("bib_text", ""), bib_style=kw.get("bib_style", "gb-7714-2015-numeric"), data_json=kw.get("data_json", ""), out_path=out_p, raw_typst=coerce_bool(kw.get("raw_typst"), False))
    if f == "docx":
        if coerce_bool(kw.get("use_weavon"), False) or get_slot_provider("docx_engine") == "weavon":
            return convert_weavon(text, from_fmt=kw.get("from_fmt", "markdown"), to_fmt="docx", out_path=out_p)
        return build_docx(text, title=kw.get("title", "Document"), style=kw.get("style", "memo"), out_path=out_p)
    if f in ("redline", "redline_docx"):
        return build_redline_docx(text, revised_text=kw.get("revised_text"), edits=kw.get("edits") or (), comments=kw.get("comments") or (), author=kw.get("author", "WriteHub Editor"), out_path=out_p, use_weavon=coerce_bool(kw.get("use_weavon"), False))
    if f in ("epub", "epub3"):
        if f == "epub" and (coerce_bool(kw.get("use_weavon"), False) or get_slot_provider("epub_engine") == "weavon"):
            return convert_weavon(text, from_fmt=kw.get("from_fmt", "markdown"), to_fmt="epub", out_path=out_p)
        return compile_epub3(text, title=kw.get("title", "Untitled Book"), author=kw.get("author", "Author"), language=kw.get("language", "zh-CN"), chapters=kw.get("chapters"), out_path=out_p)
    if f == "slides":
        return compile_marp(text, fmt=kw.get("slide_fmt", "html"), theme=kw.get("theme", "default"), title=kw.get("title", ""), author=kw.get("author", ""), out_path=out_p)
    if f in ("wechat", "wenyan"):
        return render_wenyan(text, theme=kw.get("theme", "default"), highlight=kw.get("highlight", "github"), title=kw.get("title", ""), cover=kw.get("cover", ""))
    if f in ("screenplay", "afterwriting"):
        return compile_afterwriting(text, out_pdf=out_p)
    if f == "latex":
        return convert_weavon(text, from_fmt=kw.get("from_fmt", "markdown"), to_fmt="latex", out_path=out_p)
    if f == "markdown":
        return convert_typlite(text) if kw.get("from_fmt") == "typst" else convert_weavon(text, from_fmt=kw.get("from_fmt", "html"), to_fmt="markdown", out_path=out_p)
    if f == "loss_audit":
        return audit_weavon_loss(text, from_fmt=kw.get("from_fmt", "markdown"), to_fmt=kw.get("to_fmt", "docx"))
    if f in ("card", "svg_card", "svg_png"):
        want_png = f == "svg_png" or coerce_bool(kw.get("rasterize_png"), False) or bool(out_p and out_p.suffix.lower() == ".png")
        png_out = Path(kw["out_png"]).resolve() if kw.get("out_png") else (out_p if (want_png and out_p and out_p.suffix.lower() == ".png") else None)
        svg_out = None if (png_out is not None and png_out == out_p) else out_p
        return render_svg_card(kw.get("title", "Card"), text, footer=kw.get("footer", f"WriteHub v{__version__}"), ratio=kw.get("ratio", "3:4"), out_path=svg_out, rasterize_png=want_png, out_png=png_out)

    # Explicit v8 legacy format aliases
    if f in ("typst", "typst_pdf", "typst_svg"):
        return compile_typst(text, title=kw.get("title", "Document"), fmt="svg" if f == "typst_svg" else "pdf", template=kw.get("template", "default"), bib_text=kw.get("bib_text", ""), bib_style=kw.get("bib_style", "gb-7714-2015-numeric"), data_json=kw.get("data_json", ""), out_path=out_p, raw_typst=coerce_bool(kw.get("raw_typst"), False))
    if f == "weavon_diff":
        return diff_weavon(text, str(kw.get("revised_text") or ""), to_fmt=kw.get("to_fmt", "docx"), author=kw.get("author", "WriteHub Editor"), out_path=out_p)
    if f.startswith("weavon_"):
        sub = f.split("_", 1)[1]
        if sub == "audit":
            return audit_weavon_loss(text, from_fmt=kw.get("from_fmt", "markdown"), to_fmt=kw.get("to_fmt", "docx"))
        return convert_weavon(text, from_fmt=kw.get("from_fmt", "markdown"), to_fmt=sub, out_path=out_p, pdf_check=coerce_bool(kw.get("pdf_check"), False))
    if f in ("tylax_t2l", "tylax_l2t"):
        return convert_tylax(text, direction=f.split("_", 1)[1], full_document=coerce_bool(kw.get("full_document"), True))
    if f == "typlite":
        return convert_typlite(text)
    if f == "zhconv":
        return convert_zhconv(text, variant=kw.get("variant", "zh-TW"))
    if f in ("marp_html", "marp_pptx", "marp_pdf", "marp_notes", "marp_png", "marp"):
        mf = f.split("_", 1)[1] if "_" in f else "html"
        return compile_marp(text, fmt=mf, theme=kw.get("theme", "default"), title=kw.get("title", ""), author=kw.get("author", ""), out_path=out_p)
    if f == "wenyan_publish":
        mdf = str(kw.get("markdown_file") or "").strip()
        if not mdf:
            raise ValueError("markdown_file is required for wenyan_publish.")
        return publish_wenyan_draft(Path(mdf), theme=kw.get("theme", "default"), confirm_draftbox=coerce_bool(kw.get("confirm_draftbox"), False))
    if f == "resvg":
        return rasterize_svg_resvg(text, width=int(kw.get("width", 1080)), out_png=out_p)
    if f == "views":
        return derive_markdown_views(text, title=kw.get("title", "Update"), views=kw.get("views") or ("x_thread", "xiaohongshu", "exec_tldr", "release_notes"))
    if f == "storyboard":
        return build_storyboard_json(text, title=kw.get("title", "Storyboard"), fps=int(kw.get("fps", 30)))
    if f == "feeds":
        return build_syndication_feeds(kw.get("items") or ({"title": kw.get("title", "Post"), "content": text},), site_title=kw.get("site_title", "WriteHub Feed"), site_url=kw.get("site_url", "https://example.com"))
    if f == "origin_proof":
        if origin_proof_fn is None:
            raise ValueError("origin_proof_fn callback not wired.")
        return origin_proof_fn(text, **kw)
    if f == "critic_diff":
        if critic_diff_fn is None:
            raise ValueError("critic_diff_fn callback not wired.")
        return critic_diff_fn(text, str(kw.get("revised_text") or ""))
    if f == "critic_apply":
        if critic_apply_fn is None:
            raise ValueError("critic_apply_fn callback not wired.")
        return critic_apply_fn(text, accept=coerce_bool(kw.get("accept"), True))
    raise ValueError(f"Unsupported publish format: {fmt}")


__all__ = ["PUBLISH_FORMATS", "SEMANTIC_FORMATS", "publish_document"]
