"""Deep upstream publishing compilers: Typst v0.15.1 (multi-template CJK+BibTeX), Marp v4.5.1 (themes/notes/PNG), Wenyan v2.0.13 (8 themes) & Afterwriting."""

from __future__ import annotations

import base64
import html
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..kernel.doc import clean_xml_text, iter_markdown_blocks, strip_frontmatter
from ..kernel.manifest import get_slot_provider, is_module_enabled
from .registry import find_binary, run_subprocess, validate_safe_token

_TYP_ESC_RE = re.compile(r"([#$*_`<>@\\])")
_INLINE_MATH_RE = re.compile(r"\$(?!\s)(?:[^$\n#]{0,180}[\\^_{}=<>+\-*/][^$\n#]{0,180}|[A-Za-z][^$\n#]{0,40}?|\d+(?:\.\d+)?)(?<!\s)\$(?!\d)")
_LATEX_MATH_CMD_MAP: Dict[str, str] = {
    "alpha": "alpha", "beta": "beta", "gamma": "gamma", "delta": "delta", "epsilon": "epsilon",
    "varepsilon": "epsilon.alt", "zeta": "zeta", "eta": "eta", "theta": "theta", "iota": "iota",
    "kappa": "kappa", "lambda": "lambda", "mu": "mu", "nu": "nu", "xi": "xi", "pi": "pi",
    "rho": "rho", "sigma": "sigma", "tau": "tau", "upsilon": "upsilon", "phi": "phi", "chi": "chi",
    "psi": "psi", "omega": "omega", "Gamma": "Gamma", "Delta": "Delta", "Theta": "Theta",
    "Lambda": "Lambda", "Xi": "Xi", "Pi": "Pi", "Sigma": "Sigma", "Phi": "Phi", "Psi": "Psi", "Omega": "Omega",
    "times": "times", "cdot": "dot.op", "pm": "plus.minus", "mp": "minus.plus",
    "le": "<=", "leq": "<=", "ge": ">=", "geq": ">=", "neq": "!=", "ne": "!=",
    "approx": "approx", "equiv": "equiv", "infty": "infinity", "partial": "partial", "nabla": "nabla",
    "sum": "sum", "prod": "product", "int": "integral", "to": "->", "rightarrow": "->", "leftarrow": "<-",
    "Rightarrow": "=>", "forall": "forall", "exists": "exists", "in": "in", "notin": "in.not",
    "subset": "subset", "subseteq": "subset.eq", "cup": "union", "cap": "inter",
    "sin": "sin", "cos": "cos", "tan": "tan", "log": "log", "ln": "ln", "exp": "exp",
    "lim": "lim", "max": "max", "min": "min", "sup": "sup", "inf": "inf", "det": "det",
}
_TYPST_KNOWN_MATH_WORDS = frozenset(_LATEX_MATH_CMD_MAP.values()) | frozenset({"sqrt", "frac", "dif", "partial", "inter", "vec", "hat", "bar", "dot", "tilde", "bold", "italic", "upright", "cal", "bb"})


def _latex_math_to_typst(expr: str, *, display: bool = False) -> str:
    """Convert Markdown LaTeX math into valid Typst math (using tylax t2l when complex LaTeX remains)."""
    inner = (expr or "").strip()
    if not inner:
        return "$ $" if display else "$$"
    def _esc_str(val: str) -> str:
        return val.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$")
    # Fast deterministic conversion for common formulas ($E = mc^2$, \alpha, \frac, \sqrt, \text)
    s = re.sub(r"\\text\s*\{([^{}]*)\}", lambda m: f'"{_esc_str(m.group(1))}"', inner)
    s = re.sub(r"\\(?:mathrm|operatorname)\s*\{([^{}]*)\}", lambda m: f'upright("{_esc_str(m.group(1))}")', s)
    s = re.sub(r"\\frac\s*\{([^{}]+)\}\s*\{([^{}]+)\}", r"(\1)/(\2)", s)
    s = re.sub(r"\\sqrt\s*\{([^{}]+)\}", r"sqrt(\1)", s)
    s = re.sub(r"\\([A-Za-z]+)", lambda m: f" {_LATEX_MATH_CMD_MAP[m.group(1)]} " if m.group(1) in _LATEX_MATH_CMD_MAP else m.group(0), s)
    if re.search(r"\\[A-Za-z]+", s):
        # Delegate complex LaTeX math to installed scipenai/tylax (`t2l -d l2t`) when available.
        from .convert_oss import convert_tylax
        wrapped = f"$${inner}$$" if display else f"${inner}$"
        res = convert_tylax(wrapped, direction="l2t", full_document=False)
        if res.get("ok") and res.get("text", "").strip():
            body_lns = [ln for ln in res["text"].splitlines() if not ln.lstrip().startswith("#set ")]
            cand = "\n".join(body_lns).strip()
            if cand:
                return cand
        s = re.sub(r"\\([A-Za-z]+)", r' "\1" ', s)
    # Convert LaTeX braces _{...} / ^{...} -> _(...) / ^(...)
    s = re.sub(r"([_^])\{([^{}]+)\}", r"\1(\2)", s)
    # Space implicit multi-letter products like `mc` -> `m c` while preserving dotted Typst symbols (`plus.minus`, `dot.op`, `in.not`) & known math words
    def _split_ident(m: re.Match[str]) -> str:
        w = m.group(0)
        if w in _TYPST_KNOWN_MATH_WORDS or "." in w or len(w) <= 1:
            return w
        return " ".join(w)
    parts = re.split(r'("(?:[^"\\]|\\.)*")', s)
    norm_parts = [p if (p.startswith('"') and p.endswith('"')) else re.sub(r"\b[A-Za-z]+(?:\.[A-Za-z]+)+\b|\b[A-Za-z]{2,}\b", _split_ident, p) for p in parts]
    typ_inner = re.sub(r" {2,}", " ", "".join(norm_parts)).strip()
    return f"$ {typ_inner} $" if display else f"${typ_inner}$"
WENYAN_THEMES = ("default", "lapis", "phycat", "orangeheart", "rainbow", "maize", "purple", "pie")

_TYPST_PREAMBLES: Dict[str, str] = {
    "default": (
        '#set page(paper: "a4", margin: (top: 2.4cm, bottom: 2.4cm, x: 2.2cm), numbering: "1")\n'
        '#set text(font: ("Times New Roman", "SimSun", "Noto Sans SC"), size: 11pt, lang: "zh", region: "CN")\n'
        '#set par(justify: true, leading: 0.8em)\n'
    ),
    "academic": (
        '#set page(paper: "a4", margin: (x: 1.8cm, y: 2.2cm), columns: 2, numbering: "1")\n'
        '#set text(font: ("Times New Roman", "SimSun", "Noto Sans SC"), size: 10pt)\n'
        '#set heading(numbering: "1.1")\n'
        '#set par(justify: true, leading: 0.65em)\n'
    ),
    "zh_report": (
        '#set page(paper: "a4", margin: (top: 3.7cm, bottom: 3.5cm, left: 2.8cm, right: 2.6cm), numbering: "— 1 —")\n'
        '#set text(font: ("Times New Roman", "FangSong", "SimSun", "Noto Sans SC"), size: 14pt, lang: "zh", region: "CN")\n'
        '#set par(justify: true, leading: 1.05em, first-line-indent: 2em)\n'
    ),
    "memo": (
        '#set page(paper: "us-letter", margin: (x: 2.0cm, y: 2.0cm), numbering: "1 / 1")\n'
        '#set text(font: ("Calibri", "Microsoft YaHei", "Noto Sans SC"), size: 10.5pt)\n'
        '#set par(justify: false, leading: 0.72em)\n'
    ),
    "book": (
        '#set page(paper: "a5", margin: (inside: 2.2cm, outside: 1.8cm, y: 2.2cm), numbering: "1")\n'
        '#set text(font: ("Georgia", "Songti SC", "SimSun", "Noto Serif CJK SC"), size: 10.5pt, lang: "zh", region: "CN")\n'
        '#set par(justify: true, leading: 0.9em, first-line-indent: 2em)\n'
    ),
    "slides": (
        '#set page(width: 25.4cm, height: 14.29cm, margin: 1.6cm, fill: rgb("#FAF8F4"))\n'
        '#set text(font: ("Segoe UI", "Microsoft YaHei", "Noto Sans SC"), size: 18pt, fill: rgb("#1C1A17"))\n'
    ),
}
_TYPST_CSL_STYLES = frozenset({"ieee", "apa", "chicago-author-date", "gb-7714-2015-numeric", "gb-7714-2015-author-date", "gb-7714-2015-note"})


def _esc_typst(raw: str) -> str:
    cleaned = clean_xml_text(raw)
    out: List[str] = []
    pos = 0
    for m in _INLINE_MATH_RE.finditer(cleaned):
        out.append(_TYP_ESC_RE.sub(r"\\\1", cleaned[pos : m.start()]))
        out.append(_latex_math_to_typst(m.group(0)[1:-1], display=False))
        pos = m.end()
    out.append(_TYP_ESC_RE.sub(r"\\\1", cleaned[pos:]))
    return "".join(out)


def _md_inline_to_typst(raw: str) -> str:
    parts = re.split(r"(`[^`\n]+`)", raw or "")
    out: List[str] = []
    for p in parts:
        if p.startswith("`") and p.endswith("`") and len(p) >= 2:
            out.append(f"`{p[1:-1].replace('`', '')}`")
        else:
            b_parts = re.split(r"(\*\*[^*\n]+\*\*)", p)
            for bp in b_parts:
                if bp.startswith("**") and bp.endswith("**") and len(bp) > 4:
                    out.append(f"*{_esc_typst(bp[2:-2])}*")
                else:
                    out.append(_esc_typst(bp))
    return "".join(out)


def _md_table_to_typst(headers: List[str], rows: List[List[str]]) -> Optional[str]:
    parsed = [headers] + rows
    if not parsed:
        return None
    ncols = max(len(r) for r in parsed)
    cells = [f"[{_md_inline_to_typst(c)}]" for r in parsed for c in (r + [""] * (ncols - len(r)))]
    return f"#table(columns: {ncols}, inset: 6pt, stroke: 0.5pt + rgb(\"#DFD9CD\"), {', '.join(cells)})\n"


def markdown_to_typst(
    markdown_text: str,
    *,
    title: str = "Document",
    template: str = "default",
    bib_filename: str = "",
    bib_style: str = "gb-7714-2015-numeric",
    data_filename: str = "",
) -> str:
    """Compile Markdown (tables, lists, inline code/bold, math, data.json & Hayagriva CSL) into Typst."""
    preamble = _TYPST_PREAMBLES.get((template or "default").strip().lower(), _TYPST_PREAMBLES["default"])
    lines = [preamble.rstrip()]
    if data_filename:
        lines.append(f'#let data = json("{data_filename}")')
    lines.extend(["", f"= {_esc_typst(title)}", ""])
    body = strip_frontmatter(markdown_text or "").strip()
    for blk in iter_markdown_blocks(body):
        kind = blk["kind"]
        if kind == "heading":
            lvl = int(blk["level"])
            ht = blk["text"].strip()
            if lvl == 1 and ht == (title or "").strip():
                continue
            lines.append(f"{'=' * min(6, max(1, lvl))} {_esc_typst(ht)}\n")
        elif kind == "code":
            lang = re.sub(r"[^A-Za-z0-9_+-]", "", blk.get("lang", ""))
            inner = blk["content"]
            fence = "`" * (max((len(m.group(0)) for m in re.finditer(r"`+", inner)), default=2) + 1)
            lines.append(f"{fence}{lang}\n{inner}\n{fence}\n")
        elif kind == "table":
            tbl = _md_table_to_typst(blk["headers"], blk["rows"])
            if tbl:
                lines.append(tbl)
        elif kind == "list":
            prefix = "+ " if blk.get("ordered") else "- "
            for item in blk["items"]:
                lines.append(prefix + _md_inline_to_typst(item))
            lines.append("")
        elif kind == "math":
            lines.append(_latex_math_to_typst(blk["content"], display=True) + "\n")
        elif kind == "blockquote":
            q = " ".join(blk["lines"])
            lines.append(f'#block(inset: 10pt, stroke: (left: 2pt + rgb("#B85A3A")), fill: rgb("#FAF8F4"))[{_md_inline_to_typst(q)}]\n')
        else:
            lines.append(_md_inline_to_typst(blk["text"]) + "\n")
    if bib_filename:
        csl = bib_style if bib_style in _TYPST_CSL_STYLES else "ieee"
        lines.append(f'\n#bibliography("{bib_filename}", style: "{csl}")\n')
    return "\n".join(lines).rstrip() + "\n"


def compile_typst(
    markdown_text: str,
    *,
    title: str = "Document",
    fmt: str = "pdf",
    template: str = "default",
    bib_text: str = "",
    bib_style: str = "gb-7714-2015-numeric",
    data_json: str = "",
    out_path: Optional[Path] = None,
    raw_typst: bool = False,
) -> Dict[str, Any]:
    """Compile Markdown or Typst via typst/typst v0.15 (CJK stacks, tables, Hayagriva GB/T 7714 CSL & json() data)."""
    has_bib = bool((bib_text or "").strip())
    has_data = bool((data_json or "").strip())
    typ_src = (markdown_text or "") if raw_typst else markdown_to_typst(markdown_text, title=title, template=template, bib_filename="refs.bib" if has_bib else "", bib_style=bib_style, data_filename="data.json" if has_data else "")
    norm_fmt = (fmt or "pdf").strip().lower()
    if norm_fmt not in ("pdf", "svg"):
        raise ValueError("Typst format must be 'pdf' or 'svg'.")
    pdf_prov = get_slot_provider("pdf_typesetter")
    if not is_module_enabled("connectors.publish_oss") or pdf_prov == "source-only":
        return {"ok": True, "status": "source_only", "engine": "typst", "template": template, "compiled": False, "typst_source": typ_src}
    if pdf_prov == "weavon" and norm_fmt == "pdf" and not raw_typst:
        from .convert_oss import convert_weavon
        return convert_weavon(markdown_text, from_fmt="markdown", to_fmt="pdf", out_path=out_path)
    exe = find_binary("typst")
    if not exe:
        return {"ok": False, "status": "unavailable", "engine": "typst", "template": template, "compiled": False, "typst_source": typ_src, "error": "typst binary not installed"}

    import os
    import shutil

    target_out = Path(out_path).resolve() if out_path is not None else None
    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        in_f = tmp_root / "doc.typ"
        if has_bib:
            (tmp_root / "refs.bib").write_text(bib_text, encoding="utf-8", newline="")
        if has_data:
            (tmp_root / "data.json").write_text(data_json, encoding="utf-8", newline="")
        stage_dir = tmp_root / "_out"
        stage_dir.mkdir(parents=True, exist_ok=True)
        if norm_fmt == "svg":
            tpl_name = target_out.name if target_out is not None else "doc-{p}.svg"
            if "{p}" not in tpl_name and "{0p}" not in tpl_name:
                p_obj = Path(tpl_name)
                tpl_name = f"{p_obj.stem}-{{p}}{p_obj.suffix or '.svg'}"
            stage_out = stage_dir / tpl_name
        else:
            stage_out = stage_dir / "doc.pdf"
        in_f.write_text(typ_src, encoding="utf-8")
        res = run_subprocess([exe, "compile", "--root", tmp, str(in_f), str(stage_out)], cwd=tmp_root, timeout_sec=25.0)
        if norm_fmt == "svg":
            svg_pages = sorted(stage_dir.glob("*.svg"), key=lambda p: (int(m.group(1)) if (m := re.search(r"(\d+)(?=\.svg$)", p.name)) else 0, p.name))
            if res["status"] != "ok" or not svg_pages:
                return {"ok": False, "status": res["status"], "engine": "typst", "template": template, "compiled": False, "typst_source": typ_src, "error": (res["stderr"] or res["stdout"]).strip()[:400]}
            pages_b64 = [base64.b64encode(p.read_bytes()).decode("ascii") for p in svg_pages]
            delivered_paths: List[str] = []
            if target_out is not None:
                target_out.parent.mkdir(parents=True, exist_ok=True)
                # Remove stale pages matching this template before delivering fresh run pages.
                glob_pat = tpl_name.replace("{p}", "*").replace("{0p}", "*")
                for stale in target_out.parent.glob(glob_pat):
                    if stale.is_file():
                        try:
                            stale.unlink()
                        except OSError:
                            pass
                for p in svg_pages:
                    dst = target_out.parent / p.name
                    tmp_dst = target_out.parent / f".{p.name}.{os.getpid()}.tmp"
                    shutil.copyfile(p, tmp_dst)
                    os.replace(tmp_dst, dst)
                    delivered_paths.append(str(dst))
            return {
                "ok": True, "status": "ok", "engine": "typst", "upstream": "typst/typst", "license": "Apache-2.0",
                "template": template, "format": "svg", "compiled": True, "pages_count": len(svg_pages),
                "byte_length": sum(p.stat().st_size for p in svg_pages),
                "out_path": delivered_paths[0] if delivered_paths else "",
                "out_paths": delivered_paths,
                "content_base64": pages_b64[0], "pages_base64": pages_b64,
            }
        if res["status"] != "ok" or not stage_out.is_file():
            return {"ok": False, "status": res["status"], "engine": "typst", "template": template, "compiled": False, "typst_source": typ_src, "error": (res["stderr"] or res["stdout"]).strip()[:400]}
        raw = stage_out.read_bytes()
        if target_out is not None:
            target_out.parent.mkdir(parents=True, exist_ok=True)
            tmp_dst = target_out.parent / f".{target_out.name}.{os.getpid()}.tmp"
            tmp_dst.write_bytes(raw)
            os.replace(tmp_dst, target_out)
        return {
            "ok": True, "status": "ok", "engine": "typst", "upstream": "typst/typst", "license": "Apache-2.0",
            "template": template, "format": norm_fmt, "compiled": True, "byte_length": len(raw),
            "out_path": str(target_out) if target_out else "", "content_base64": base64.b64encode(raw).decode("ascii"),
        }


def compile_marp(
    markdown_text: str, *, fmt: str = "html", theme: str = "default", title: str = "", author: str = "", pdf_notes: bool = True, out_path: Optional[Path] = None, allow_local_files: bool = False,
) -> Dict[str, Any]:
    """Compile Markdown slides via real marp-team/marp-cli (MIT) into .html, .pptx, .pdf, presenter .txt notes, or .png."""
    norm_fmt = (fmt or "html").strip().lower()
    if norm_fmt not in ("html", "pptx", "pdf", "notes", "png"):
        raise ValueError("Marp format must be html, pptx, pdf, notes, or png.")
    safe_theme = validate_safe_token(theme, default="default")
    if not is_module_enabled("connectors.publish_oss") or get_slot_provider("slide_compiler") == "disabled":
        return {"ok": False, "status": "detached", "engine": "marp-cli", "available": False, "error": "slide_compiler is detached"}
    exe = find_binary("marp")
    if not exe:
        return {"ok": False, "status": "unavailable", "engine": "marp-cli", "available": False, "error": "marp binary not installed"}

    src = markdown_text or ""
    if not re.match(r"\A---\r?\n[\s\S]*?\nmarp\s*:", src):
        src = f"---\nmarp: true\ntheme: {safe_theme}\npaginate: true\n---\n\n{src}"
    import os

    ext_map = {"html": "html", "pptx": "pptx", "pdf": "pdf", "notes": "txt", "png": "png"}
    target_out = Path(out_path).resolve() if out_path is not None else None
    with tempfile.TemporaryDirectory() as tmp:
        in_md = Path(tmp) / "deck.md"
        stage_out = Path(tmp) / f"deck.{ext_map[norm_fmt]}"
        in_md.write_text(src, encoding="utf-8")
        cmd = [exe, "--no-config", "--no-stdin", str(in_md), "-o", str(stage_out)]
        if allow_local_files:
            cmd.append("--allow-local-files")
        if title:
            clean_t = re.sub(r"[\r\n]+", " ", title).strip()[:120]
            cmd.append(f"--title={clean_t}")
        if author:
            clean_a = re.sub(r"[\r\n]+", " ", author).strip()[:80]
            cmd.append(f"--author={clean_a}")
        if norm_fmt == "pptx":
            cmd.append("--pptx")
        elif norm_fmt == "pdf":
            cmd.extend(["--pdf", "--pdf-outlines"] + (["--pdf-notes"] if pdf_notes else []))
        elif norm_fmt == "notes":
            cmd.append("--notes")
        elif norm_fmt == "png":
            cmd.extend(["--image", "png"])
        res = run_subprocess(cmd, timeout_sec=45.0)
        if res["status"] != "ok" or not stage_out.is_file():
            return {"ok": False, "status": res["status"], "engine": "marp-cli", "available": True, "error": (res["stderr"] or res["stdout"]).strip()[:400]}
        raw = stage_out.read_bytes()
        if target_out is not None:
            target_out.parent.mkdir(parents=True, exist_ok=True)
            tmp_dst = target_out.parent / f".{target_out.name}.{os.getpid()}.tmp"
            tmp_dst.write_bytes(raw)
            os.replace(tmp_dst, target_out)
        return {
            "ok": True, "status": "ok", "engine": "marp-cli", "upstream": "marp-team/marp-cli", "license": "MIT",
            "theme": theme, "format": norm_fmt, "byte_length": len(raw), "out_path": str(target_out) if target_out else "",
            "html": raw.decode("utf-8", errors="replace") if norm_fmt in ("html", "notes") else "",
            "content_base64": base64.b64encode(raw).decode("ascii") if norm_fmt not in ("html", "notes") else "",
        }


def _minimal_wechat_html(markdown_text: str) -> str:
    parts = ["<section style='font-size:15px;line-height:1.75;color:#222;'>"]
    for blk in re.split(r"\n\s*\n+", strip_frontmatter(markdown_text or "").strip()):
        s = blk.strip()
        if not s:
            continue
        if s.startswith("# "):
            parts.append(f"<h1 style='font-size:20px;margin:16px 0 8px;'>{html.escape(s[2:].strip())}</h1>")
        elif s.startswith("## "):
            parts.append(f"<h2 style='font-size:17px;border-left:3px solid #b85a3a;padding-left:8px;margin:14px 0 6px;'>{html.escape(s[3:].strip())}</h2>")
        elif s.startswith("```"):
            lines = s.splitlines()
            code = "\n".join(lines[1:-1] if len(lines) >= 2 and lines[-1].startswith("```") else lines[1:])
            parts.append(f"<pre style='background:#f6f8fa;padding:10px;overflow-x:auto;'><code>{html.escape(code)}</code></pre>")
        else:
            parts.append(f"<p style='margin:0 0 10px;'>{html.escape(s)}</p>")
    parts.append("</section>")
    return "\n".join(parts)


def render_wenyan(
    markdown_text: str, *, theme: str = "default", highlight: str = "github", mac_style: bool = True, title: str = "", cover: str = "",
) -> Dict[str, Any]:
    """Render WeChat Official Account HTML via real caol64/wenyan-cli (8 built-in themes + frontmatter)."""
    norm_theme = (theme or "default").strip().lower()
    if norm_theme not in WENYAN_THEMES:
        norm_theme = "default"
    if not is_module_enabled("connectors.publish_oss") or get_slot_provider("wechat_renderer") == "minimal-html":
        frag = _minimal_wechat_html(markdown_text)
        return {"ok": True, "status": "fallback", "engine": "minimal-html", "theme": norm_theme, "html": frag, "byte_length": len(frag.encode("utf-8"))}
    exe = find_binary("wenyan")
    if not exe:
        frag = _minimal_wechat_html(markdown_text)
        return {"ok": True, "status": "fallback", "engine": "minimal-html", "available": False, "theme": norm_theme, "html": frag, "byte_length": len(frag.encode("utf-8")), "warning": "wenyan CLI not installed"}

    src = markdown_text or ""
    if src.lstrip().startswith("---"):
        # Strip any frontmatter cover: lines (incl. indented/multiline) to prevent local file or loopback SSRF in wenyan.
        src = re.sub(r"(?im)^[ \t]*cover\s*:.*(?:\r?\n[ \t]+.*)*", "", src)
    if (title or cover) and not src.lstrip().startswith("---"):
        fm_lines = ["---"]
        if title:
            clean_title = re.sub(r"[\r\n]+", " ", title).replace('"', "'").strip()
            fm_lines.append(f'title: "{clean_title}"')
        if cover:
            c = re.sub(r"[\r\n\"']", "", cover).strip()
            if c.startswith(("https://", "http://")):
                from .ecosystem import _validate_public_http_url
                try:
                    fm_lines.append(f'cover: "{_validate_public_http_url(c)}"')
                except ValueError:
                    pass
        src = "\n".join(fm_lines + ["---", "", src])
    with tempfile.TemporaryDirectory() as tmp:
        in_md = Path(tmp) / "article.md"
        in_md.write_text(src, encoding="utf-8")
        safe_hl = validate_safe_token(highlight, default="github")
        cmd = [exe, "render", "-f", str(in_md), "-t", norm_theme, "-h", safe_hl]
        if not mac_style:
            cmd.append("--no-mac-style")
        res = run_subprocess(cmd, timeout_sec=25.0)
        if res["status"] != "ok" or not res["stdout"].strip():
            return {"ok": False, "status": res["status"], "engine": "wenyan-cli", "available": True, "error": (res["stderr"] or res["stdout"]).strip()[:400]}
        return {"ok": True, "status": "ok", "engine": "wenyan-cli", "upstream": "caol64/wenyan-cli", "license": "Apache-2.0", "available": True, "theme": norm_theme, "html": res["stdout"], "byte_length": len(res["stdout"].encode("utf-8"))}


def publish_wenyan_draft(markdown_file: Path, *, theme: str = "default", confirm_draftbox: bool = False) -> Dict[str, Any]:
    """Human-gated wrapper for `wenyan publish` (WeChat MP draftbox upload; requires explicit confirm)."""
    exe = find_binary("wenyan")
    fp = Path(markdown_file)
    if not fp.is_file():
        raise FileNotFoundError(f"Markdown file not found: {markdown_file}")
    norm_theme = (theme or "default").strip().lower()
    if norm_theme not in WENYAN_THEMES:
        norm_theme = "default"
    cmd = [exe or "wenyan", "publish", "-f", str(fp), "-t", norm_theme]
    if not confirm_draftbox:
        return {"ok": True, "status": "dry_run", "human_gate": True, "command_hint": cmd}
    if not exe:
        return {"ok": False, "status": "unavailable", "engine": "wenyan-cli", "error": "wenyan CLI not installed"}
    res = run_subprocess(cmd, timeout_sec=35.0)
    return {"ok": res["status"] == "ok", "status": res["status"], "engine": "wenyan-cli", "stdout": res["stdout"][:400], "stderr": res["stderr"][:400]}


def compile_afterwriting(
    fountain_text: str, *, out_pdf: Optional[Path] = None, title_page: bool = True, page_numbers: bool = True, scene_numbers: str = "none",
) -> Dict[str, Any]:
    """Compile Fountain screenplay via real upstream afterwriting (MIT) with industry settings."""
    if not is_module_enabled("connectors.publish_oss") or get_slot_provider("screenplay_pdf") == "fdx-only":
        return {"ok": False, "status": "detached", "engine": "afterwriting", "available": False, "error": "screenplay_pdf is detached"}
    exe = find_binary("afterwriting") or find_binary("awc")
    if not exe:
        return {"ok": False, "status": "unavailable", "engine": "afterwriting", "available": False, "error": "afterwriting CLI not installed"}
    import os

    target_out = Path(out_pdf).resolve() if out_pdf is not None else None
    with tempfile.TemporaryDirectory() as tmp:
        in_f = Path(tmp) / "script.fountain"
        stage_out = Path(tmp) / "script.pdf"
        in_f.write_text(fountain_text or "", encoding="utf-8")
        safe_sn = validate_safe_token(scene_numbers, default="none")
        cmd = [
            exe, "--source", str(in_f), "--pdf", str(stage_out), "--overwrite",
            "--setting", f"print_title_page={'true' if title_page else 'false'}",
            "--setting", f"show_page_numbers={'true' if page_numbers else 'false'}",
            "--setting", f"scenes_numbers={safe_sn}",
        ]
        res = run_subprocess(cmd, timeout_sec=35.0)
        if res["status"] != "ok" or not stage_out.is_file():
            return {"ok": False, "status": res["status"], "engine": "afterwriting", "available": True, "error": (res["stderr"] or res["stdout"]).strip()[:400]}
        raw = stage_out.read_bytes()
        if target_out is not None:
            target_out.parent.mkdir(parents=True, exist_ok=True)
            tmp_dst = target_out.parent / f".{target_out.name}.{os.getpid()}.tmp"
            tmp_dst.write_bytes(raw)
            os.replace(tmp_dst, target_out)
        return {"ok": True, "status": "ok", "engine": "afterwriting", "upstream": "ifrost/afterwriting-labs", "license": "MIT", "byte_length": len(raw), "out_path": str(target_out) if target_out else "", "pdf_base64": base64.b64encode(raw).decode("ascii")}


__all__ = [
    "WENYAN_THEMES",
    "compile_afterwriting",
    "compile_marp",
    "compile_typst",
    "markdown_to_typst",
    "publish_wenyan_draft",
    "render_wenyan",
]
