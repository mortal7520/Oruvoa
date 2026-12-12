"""Universal 2026 Rust/MIT converters: Weavon v0.3 (sandboxed), Tylax, Typlite, Tinymist, zhconv-rs, resvg, Ink & Lychee."""

from __future__ import annotations

import base64
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from ..kernel.manifest import get_slot_provider, is_module_enabled
from .registry import find_binary, run_subprocess, validate_safe_token

_WEAVON_TEXT_FMTS = frozenset({"markdown", "md", "html", "latex", "tex", "typst", "rst", "asciidoc", "org", "jats", "plain", "json"})
_WEAVON_BIN_FMTS = frozenset({"docx", "epub", "pdf", "odt", "pptx"})
_WEAVON_ALL_FMTS = _WEAVON_TEXT_FMTS | _WEAVON_BIN_FMTS
_ZHCONV_VARIANTS = frozenset({"zh-CN", "zh-TW", "zh-HK", "zh-SG", "zh-Hans", "zh-Hant"})
_UNSAFE_SVG_REF_RE = re.compile(r"""(?:(?:xlink:)?href\s*=\s*["']?\s*(?!#|data:image/(?:png|jpeg|jpg|gif|webp);base64,)|url\(\s*["']?\s*(?!#)|<!ENTITY\b)""", re.I)
_INK_INCLUDE_RE = re.compile(r"(?im)^\ufeff?\s*INCLUDE\b")
_INK_BLOCK_COMMENT_RE = re.compile(r"/\*[\s\S]*?\*/")
_UNSAFE_LOCAL_LINK_RE = re.compile(
    r"""(?:file:|(?:href|src)\s*=\s*["']?\s*(?:/|[A-Za-z]:[\\/]|[^\s"'>]*\.\.[/\\])|\(\s*<?\s*(?:/|[A-Za-z]:[\\/]|[^)\s>]*\.\.[/\\])|^\s*\[[^\]]+\]:\s*<?\s*(?:/|[A-Za-z]:[\\/]|[^\s>]*\.\.[/\\]))""",
    re.I | re.M,
)


def convert_weavon(
    text: str,
    *,
    from_fmt: str = "markdown",
    to_fmt: str = "html",
    out_path: Optional[Path] = None,
    pdf_check: bool = False,
) -> Dict[str, Any]:
    """Convert documents via sandboxed Weavon v0.3 (MIT/Apache-2.0 Rust Pandoc 3.14 drop-in, zero local file read)."""
    if not is_module_enabled("connectors.convert_oss") or get_slot_provider("universal_converter") == "disabled":
        return {"ok": False, "status": "detached", "engine": "weavon", "available": False, "error": "universal_converter is detached"}
    exe = find_binary("weavon")
    if not exe:
        return {"ok": False, "status": "unavailable", "engine": "weavon", "available": False, "error": "weavon binary not installed"}

    src_f = validate_safe_token(from_fmt, default="markdown").lower()
    dst_f = validate_safe_token(to_fmt, default="html").lower()
    if src_f not in _WEAVON_ALL_FMTS:
        raise ValueError(f"Unsupported Weavon input format: {from_fmt}")
    if dst_f not in _WEAVON_ALL_FMTS:
        raise ValueError(f"Unsupported Weavon output format: {to_fmt}")
    ext_map = {"markdown": "md", "latex": "tex", "typst": "typ", "plain": "txt", "asciidoc": "adoc"}
    in_ext = ext_map.get(src_f, src_f)
    out_ext = ext_map.get(dst_f, dst_f)

    import os

    target_out = Path(out_path).resolve() if out_path is not None else None
    with tempfile.TemporaryDirectory() as tmp:
        in_p = Path(tmp) / f"in.{in_ext}"
        in_p.write_text(text or "", encoding="utf-8", newline="")
        stage_out = Path(tmp) / f"out.{out_ext}"
        cmd = [exe, "--sandbox=true", "--offline", f"--resource-path={tmp}", str(in_p), "-f", src_f, "-t", dst_f, "-o", str(stage_out)]
        if dst_f == "pdf" and pdf_check:
            cmd.append("--pdf-check")
        res = run_subprocess(cmd, cwd=Path(tmp), timeout_sec=35.0)
        if res["status"] != "ok" or not stage_out.is_file():
            return {"ok": False, "status": res["status"], "engine": "weavon", "available": True, "error": (res["stderr"] or res["stdout"]).strip()[:400]}
        raw = stage_out.read_bytes()
        if target_out is not None:
            target_out.parent.mkdir(parents=True, exist_ok=True)
            tmp_dst = target_out.parent / f".{target_out.name}.{os.getpid()}.tmp"
            tmp_dst.write_bytes(raw)
            os.replace(tmp_dst, target_out)
        is_text = dst_f in _WEAVON_TEXT_FMTS
        return {
            "ok": True,
            "status": "ok",
            "engine": "weavon",
            "upstream": "weavon/weavon",
            "license": "MIT OR Apache-2.0",
            "from_format": src_f,
            "to_format": dst_f,
            "byte_length": len(raw),
            "out_path": str(target_out) if target_out else "",
            "text": raw.decode("utf-8", errors="replace") if is_text else "",
            "content_base64": "" if is_text else base64.b64encode(raw).decode("ascii"),
        }


def audit_weavon_loss(text: str, *, from_fmt: str = "markdown", to_fmt: str = "docx") -> Dict[str, Any]:
    """Run sandboxed Weavon conversion loss-report audit."""
    if not is_module_enabled("connectors.convert_oss") or get_slot_provider("universal_converter") == "disabled":
        return {"ok": False, "status": "detached", "engine": "weavon", "error": "universal_converter is detached"}
    exe = find_binary("weavon")
    if not exe:
        return {"ok": False, "status": "unavailable", "engine": "weavon", "error": "weavon binary not installed"}
    src_f = validate_safe_token(from_fmt, default="markdown").lower()
    dst_f = validate_safe_token(to_fmt, default="docx").lower()
    if src_f not in _WEAVON_ALL_FMTS or dst_f not in _WEAVON_ALL_FMTS:
        raise ValueError(f"Unsupported Weavon format pair: {from_fmt} -> {to_fmt}")
    with tempfile.TemporaryDirectory() as tmp:
        in_p = Path(tmp) / "doc.md"
        in_p.write_text(text or "", encoding="utf-8", newline="")
        res = run_subprocess([exe, "audit", str(in_p), "-f", src_f, "-t", dst_f, "--sandbox", "--format", "json", "--fail-on", "never"], cwd=Path(tmp), timeout_sec=20.0)
        return {
            "ok": res["status"] == "ok",
            "status": res["status"],
            "engine": "weavon",
            "from_format": src_f,
            "to_format": dst_f,
            "report": (res["stdout"] or res["stderr"]).strip()[:2000],
        }


def diff_weavon(
    before_text: str,
    after_text: str,
    *,
    to_fmt: str = "docx",
    author: str = "WriteHub Editor",
    out_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Semantic word-level diff via weavon diff -> Word Track Changes .docx, PDF, HTML, CriticMarkup, or JSON."""
    if not is_module_enabled("connectors.convert_oss") or get_slot_provider("universal_converter") == "disabled":
        return {"ok": False, "status": "detached", "engine": "weavon", "error": "universal_converter is detached"}
    exe = find_binary("weavon")
    if not exe:
        return {"ok": False, "status": "unavailable", "engine": "weavon", "error": "weavon binary not installed"}
    dst_f = validate_safe_token(to_fmt, default="docx").lower()
    if dst_f not in ("docx", "pdf", "html", "criticmarkup", "markdown", "json"):
        raise ValueError(f"Unsupported weavon diff output: {to_fmt}")
    safe_author = re.sub(r"[\r\n]", " ", author or "WriteHub Editor").strip()[:60] or "WriteHub Editor"
    ext = "md" if dst_f in ("criticmarkup", "markdown") else dst_f
    import os

    target_out = Path(out_path).resolve() if out_path is not None else None
    with tempfile.TemporaryDirectory() as tmp:
        old_p = Path(tmp) / "old.md"
        new_p = Path(tmp) / "new.md"
        old_p.write_text(before_text or "", encoding="utf-8", newline="")
        new_p.write_text(after_text or "", encoding="utf-8", newline="")
        stage_out = Path(tmp) / f"diff.{ext}"
        cmd = [exe, "diff", str(old_p), str(new_p), "-f", "markdown", "-t", dst_f, f"--author={safe_author}", "-o", str(stage_out)]
        res = run_subprocess(cmd, cwd=Path(tmp), timeout_sec=30.0)
        if res["status"] != "ok" or not stage_out.is_file():
            return {"ok": False, "status": res["status"], "engine": "weavon", "error": (res["stderr"] or res["stdout"]).strip()[:400]}
        raw = stage_out.read_bytes()
        if target_out is not None:
            target_out.parent.mkdir(parents=True, exist_ok=True)
            tmp_dst = target_out.parent / f".{target_out.name}.{os.getpid()}.tmp"
            tmp_dst.write_bytes(raw)
            os.replace(tmp_dst, target_out)
        is_bin = dst_f in ("docx", "pdf")
        return {
            "ok": True,
            "status": "ok",
            "engine": "weavon_diff",
            "format": dst_f,
            "byte_length": len(raw),
            "out_path": str(target_out) if target_out else "",
            "text": "" if is_bin else raw.decode("utf-8", errors="replace"),
            "content_base64": base64.b64encode(raw).decode("ascii") if is_bin else "",
        }


def convert_tylax(text: str, *, direction: str = "t2l", full_document: bool = True) -> Dict[str, Any]:
    """Convert bi-directionally between Typst and LaTeX via scipenai/tylax (`t2l`, Apache-2.0)."""
    if not is_module_enabled("connectors.convert_oss") or get_slot_provider("typst_latex") == "disabled":
        return {"ok": False, "status": "detached", "engine": "tylax", "available": False, "error": "typst_latex is detached"}
    exe = find_binary("t2l")
    if not exe:
        return {"ok": False, "status": "unavailable", "engine": "tylax", "available": False, "error": "t2l binary not installed"}
    d = (direction or "t2l").strip().lower()
    if d not in ("t2l", "l2t", "auto"):
        raise ValueError("Tylax direction must be 't2l', 'l2t', or 'auto'.")
    cmd = [exe, "-d", d]
    if full_document:
        cmd.append("-f")
    res = run_subprocess(cmd, stdin_text=text or "", timeout_sec=20.0)
    if res["status"] != "ok":
        return {"ok": False, "status": res["status"], "engine": "tylax", "available": True, "error": (res["stderr"] or res["stdout"]).strip()[:400]}
    return {
        "ok": True,
        "status": "ok",
        "engine": "tylax",
        "upstream": "scipenai/tylax",
        "license": "Apache-2.0",
        "direction": d,
        "text": res["stdout"],
        "byte_length": len(res["stdout"].encode("utf-8")),
    }


def convert_typlite(typst_text: str) -> Dict[str, Any]:
    """Convert Typst source cleanly into Markdown via Myriad-Dreamin/tinymist `typlite` (Apache-2.0)."""
    if not is_module_enabled("connectors.convert_oss") or get_slot_provider("typst_markdown") == "disabled":
        return {"ok": False, "status": "detached", "engine": "typlite", "available": False, "error": "typst_markdown is detached"}
    exe = find_binary("typlite")
    if not exe:
        return {"ok": False, "status": "unavailable", "engine": "typlite", "available": False, "error": "typlite binary not installed"}
    with tempfile.TemporaryDirectory() as tmp:
        in_p = Path(tmp) / "doc.typ"
        out_p = Path(tmp) / "doc.md"
        in_p.write_text(typst_text or "", encoding="utf-8", newline="")
        res = run_subprocess([exe, "--root", tmp, str(in_p), str(out_p)], cwd=Path(tmp), timeout_sec=20.0)
        if res["status"] != "ok" or not out_p.is_file():
            return {"ok": False, "status": res["status"], "engine": "typlite", "available": True, "error": (res["stderr"] or res["stdout"]).strip()[:400]}
        md = out_p.read_text(encoding="utf-8", errors="replace")
        return {"ok": True, "status": "ok", "engine": "typlite", "upstream": "Myriad-Dreamin/tinymist", "license": "Apache-2.0", "markdown": md, "byte_length": len(md.encode("utf-8"))}


def convert_zhconv(text: str, *, variant: str = "zh-TW") -> Dict[str, Any]:
    """Convert Simplified <-> Traditional & CN/TW/HK/SG regional Chinese via Gowee/zhconv-rs (Apache-2.0)."""
    if not is_module_enabled("connectors.convert_oss") or get_slot_provider("cjk_converter") == "disabled":
        return {"ok": False, "status": "detached", "engine": "zhconv", "available": False, "text": text, "error": "cjk_converter is detached"}
    exe = find_binary("zhconv")
    if not exe:
        return {"ok": False, "status": "unavailable", "engine": "zhconv", "available": False, "text": text, "error": "zhconv binary not installed"}
    var = (variant or "zh-TW").strip()
    if var not in _ZHCONV_VARIANTS:
        raise ValueError(f"Unsupported zhconv variant '{variant}'. Choose: {sorted(_ZHCONV_VARIANTS)}")
    res = run_subprocess([exe, var], stdin_text=text or "", timeout_sec=15.0)
    if res["status"] != "ok":
        return {"ok": False, "status": res["status"], "engine": "zhconv", "available": True, "text": text, "error": res["stderr"][:300]}
    out = res["stdout"]
    if not (text or "").endswith("\n") and out.endswith("\n"):
        out = out[:-1]
    return {"ok": True, "status": "ok", "engine": "zhconv", "upstream": "Gowee/zhconv-rs", "license": "Apache-2.0", "variant": var, "text": out, "changed": out != (text or "")}


def rasterize_svg_resvg(svg_text: str, *, width: int = 1080, out_png: Optional[Path] = None) -> Dict[str, Any]:
    """Rasterize SVG social cards into crisp PNG via confined linebender/resvg (MIT/Apache-2.0)."""
    if not is_module_enabled("connectors.convert_oss") or get_slot_provider("svg_rasterizer") == "svg-only":
        return {"ok": False, "status": "detached", "engine": "resvg", "available": False, "error": "svg_rasterizer is detached"}
    if _UNSAFE_SVG_REF_RE.search(svg_text or ""):
        raise ValueError("External SVG href/xlink:href references are rejected for security.")
    exe = find_binary("resvg")
    if not exe:
        return {"ok": False, "status": "unavailable", "engine": "resvg", "available": False, "error": "resvg binary not installed"}
    import os

    w = max(120, min(4096, int(width)))
    target_out = Path(out_png).resolve() if out_png is not None else None
    with tempfile.TemporaryDirectory() as tmp:
        in_svg = Path(tmp) / "card.svg"
        stage_out = Path(tmp) / "card.png"
        in_svg.write_text(svg_text or "", encoding="utf-8", newline="")
        res = run_subprocess([exe, "--resources-dir", tmp, "--width", str(w), str(in_svg), str(stage_out)], cwd=Path(tmp), timeout_sec=20.0)
        if res["status"] != "ok" or not stage_out.is_file():
            return {"ok": False, "status": res["status"], "engine": "resvg", "available": True, "error": (res["stderr"] or res["stdout"]).strip()[:400]}
        raw = stage_out.read_bytes()
        if target_out is not None:
            target_out.parent.mkdir(parents=True, exist_ok=True)
            tmp_dst = target_out.parent / f".{target_out.name}.{os.getpid()}.tmp"
            tmp_dst.write_bytes(raw)
            os.replace(tmp_dst, target_out)
        return {
            "ok": True,
            "status": "ok",
            "engine": "resvg",
            "upstream": "linebender/resvg",
            "license": "MIT OR Apache-2.0",
            "width": w,
            "byte_length": len(raw),
            "out_path": str(target_out) if target_out else "",
            "png_base64": base64.b64encode(raw).decode("ascii"),
        }


def compile_ink(ink_text: str, *, out_json: Optional[Path] = None) -> Dict[str, Any]:
    """Compile interactive branching narrative (.ink) into Ink runtime JSON via inkle/ink (MIT)."""
    if not is_module_enabled("connectors.convert_oss") or get_slot_provider("interactive_narrative") == "disabled":
        return {"ok": False, "status": "detached", "engine": "inklecate", "available": False, "error": "interactive_narrative is detached"}
    if _INK_INCLUDE_RE.search(_INK_BLOCK_COMMENT_RE.sub("", ink_text or "")):
        raise ValueError("Ink INCLUDE directives are rejected for filesystem confinement.")
    exe = find_binary("inklecate")
    if not exe:
        return {"ok": False, "status": "unavailable", "engine": "inklecate", "available": False, "error": "inklecate binary not installed"}
    import os

    target_out = Path(out_json).resolve() if out_json is not None else None
    with tempfile.TemporaryDirectory() as tmp:
        in_f = Path(tmp) / "story.ink"
        stage_out = Path(tmp) / "story.ink.json"
        in_f.write_text(ink_text or "", encoding="utf-8", newline="")
        res = run_subprocess([exe, "-o", str(stage_out), str(in_f)], cwd=Path(tmp), timeout_sec=20.0)
        if res["status"] != "ok" or not stage_out.is_file():
            return {"ok": False, "status": res["status"], "engine": "inklecate", "available": True, "error": (res["stderr"] or res["stdout"]).strip()[:400]}
        raw = stage_out.read_text(encoding="utf-8-sig", errors="replace")
        try:
            parsed = json.loads(raw)
        except ValueError as exc:
            return {"ok": False, "status": "error", "engine": "inklecate", "available": True, "error": f"Invalid Ink JSON output: {exc}"}
        if target_out is not None:
            target_out.parent.mkdir(parents=True, exist_ok=True)
            tmp_dst = target_out.parent / f".{target_out.name}.{os.getpid()}.tmp"
            tmp_dst.write_text(raw, encoding="utf-8", newline="")
            os.replace(tmp_dst, target_out)
        return {
            "ok": True,
            "status": "ok",
            "engine": "inklecate",
            "upstream": "inkle/ink",
            "license": "MIT",
            "ink_version": parsed.get("inkVersion"),
            "byte_length": len(raw.encode("utf-8")),
            "out_path": str(target_out) if target_out else "",
            "story_json": parsed,
        }


def run_lychee_check(text: str, *, offline: bool = True, base_dir: Optional[Path] = None, timeout_sec: float = 20.0) -> Dict[str, Any]:
    """Run lycheeverse/lychee (Rust, MIT/Apache-2.0) with private-IP SSRF & file:// oracle guards."""
    if not is_module_enabled("connectors.lint_oss") or get_slot_provider("link_checker") == "disabled":
        return {"ok": True, "status": "detached", "engine": "lychee", "available": False, "findings_count": 0, "findings": []}
    if base_dir is None and _UNSAFE_LOCAL_LINK_RE.search(text or ""):
        return {
            "ok": True,
            "status": "ok",
            "engine": "lychee",
            "available": bool(find_binary("lychee")),
            "offline": offline,
            "total_links": 1,
            "errors_count": 1,
            "findings_count": 1,
            "findings": [{"engine": "lychee", "rule": "disallowed-file-scheme", "severity": "review_required", "line": 1, "column": 1, "match": "file://", "message": "Absolute, parent-traversal, or file:// links are blocked without explicit trusted base_dir."}],
        }
    exe = find_binary("lychee")
    if not exe:
        return {"ok": False, "status": "unavailable", "engine": "lychee", "available": False, "findings_count": 0, "findings": [], "error": "lychee not installed"}
    with tempfile.TemporaryDirectory() as tmp:
        fp = Path(tmp) / "doc.md"
        fp.write_text(text or "", encoding="utf-8", newline="")
        cmd = [exe, "--format", "json", "--no-progress", "--exclude-all-private"]
        if offline:
            cmd.append("--offline")
        if base_dir is not None and Path(base_dir).is_dir():
            cmd.extend(["--root-dir", str(Path(base_dir).resolve())])
        else:
            cmd.extend(["--root-dir", tmp])
        cmd.append(str(fp))
        res = run_subprocess(cmd, cwd=Path(tmp), timeout_sec=timeout_sec)
        raw = res["stdout"].strip()
        if not raw:
            return {"ok": res["status"] == "ok", "status": res["status"], "engine": "lychee", "available": True, "findings_count": 0, "findings": [], "error": res["stderr"][:300]}
        try:
            data = json.loads(raw)
        except ValueError:
            return {"ok": False, "status": "error", "engine": "lychee", "available": True, "findings_count": 0, "findings": [], "error": raw[:300]}
        findings: List[Dict[str, Any]] = []
        for arr in (data.get("error_map") or {}).values():
            for it in (arr if isinstance(arr, list) else ()):
                sp = it.get("span") if isinstance(it.get("span"), dict) else {}
                st = it.get("status") if isinstance(it.get("status"), dict) else {}
                findings.append({"engine": "lychee", "rule": "broken-link", "severity": "review_required", "line": int(sp.get("line") or 1), "column": int(sp.get("column") or 1), "match": str(it.get("url") or "")[:120], "message": str(st.get("text") or "Broken link")})
        return {"ok": True, "status": "ok", "engine": "lychee", "upstream": "lycheeverse/lychee", "license": "MIT OR Apache-2.0", "available": True, "offline": offline, "total_links": int(data.get("total") or 0), "errors_count": int(data.get("errors") or 0), "findings_count": len(findings), "findings": findings}


def spawn_tinymist_lsp(extra_args: Optional[List[str]] = None) -> int:
    """Delegate `wh lsp --engine tinymist` to native Rust Myriad-Dreamin/tinymist Typst LSP (Apache-2.0)."""
    if get_slot_provider("typst_lsp") == "disabled":
        return 1
    exe = find_binary("tinymist")
    return 127 if not exe else int(subprocess.run([exe, "lsp", *(extra_args or [])], check=False).returncode)


__all__ = [
    "audit_weavon_loss",
    "compile_ink",
    "convert_tylax",
    "convert_typlite",
    "convert_weavon",
    "convert_zhconv",
    "diff_weavon",
    "rasterize_svg_resvg",
    "run_lychee_check",
    "spawn_tinymist_lsp",
]
