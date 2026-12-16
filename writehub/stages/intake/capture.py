"""Multi-source capture adapter calling real MarkItDown, Defuddle, wsc/crawl & yt-dlp into Obsidian-compatible KB."""

from __future__ import annotations

import csv
import datetime as _dt
import hashlib
import html
import io
import json
import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from ...connectors.ecosystem import _validate_public_http_url, fetch_url_wsc
from ...connectors.registry import find_binary, run_subprocess
from ...kernel.manifest import get_slot_provider, is_module_enabled
from ...kernel.store import WriteHubStore

_FILLER_ZH_RE = re.compile(r"(?:^|(?<=[，。！？\s]))(?:(?:嗯+|呃+|啊+|那个|就是说|然后的话)[，,]?\s*)+")
_FILLER_ZH_MID_RE = re.compile(r"(?<=[的在就是了这那])(?:呃+|嗯+)(?=[\u4e00-\u9fffA-Za-z])")
_FILLER_EN_RE = re.compile(r"\b(?:um+|uh+|you know,|like,\s+)(?=\s)", re.I)
_HTML_STRIP_RE = re.compile(r"<(?:script|style)[^>]*>[\s\S]*?</(?:script|style)>|<[^>]+>", re.I)
_SRT_TIME_RE = re.compile(r"^\d{2}:\d{2}:\d{2}[,.]\d{3}\s*-->\s*\d{2}:\d{2}:\d{2}[,.]\d{3}")
_URL_RE = re.compile(r"^https?://", re.I)
_VIDEO_URL_RE = re.compile(r"https?://(?:www\.)?(?:youtube\.com|youtu\.be|bilibili\.com|b23\.tv)/", re.I)


def clean_voice_dictation(raw_text: str) -> Dict[str, Any]:
    """Strip spoken disfluencies while keeping original speaker wording intact."""
    src = (raw_text or "").replace("\r\n", "\n").strip()
    cleaned = _FILLER_EN_RE.sub("", _FILLER_ZH_MID_RE.sub("", _FILLER_ZH_RE.sub("", src)))
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).lstrip("，,、 ").strip()
    return {"cleaned_text": cleaned, "raw_chars": len(src), "cleaned_chars": len(cleaned), "removed_chars": max(0, len(src) - len(cleaned))}


def parse_highlights(raw_text: str) -> List[Dict[str, str]]:
    """Parse Kindle My Clippings, Readwise, WeRead & Markdown highlights into structured quotes."""
    norm = (raw_text or "").replace("\r\n", "\n")
    items: List[Dict[str, str]] = []
    if "==========" in norm:
        for blk in norm.split("=========="):
            lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
            if len(lines) < 3:
                continue
            book = lines[0]
            meta = lines[1].lstrip("- ").strip()
            quote = " ".join(lines[2:]).strip()
            if len(quote) >= 4:
                items.append({"section": book, "quote": quote, "anchor": meta})
        if items:
            return items
    sec = ""
    for ln in norm.splitlines():
        st = ln.strip()
        if not st:
            continue
        if st.startswith("#"):
            sec = st.lstrip("#").strip()
        elif st.startswith((">", "-", "*", "•")):
            body = st.lstrip("> -*•").strip()
            if len(body) >= 6:
                m_ts = re.search(r"(\d{1,2}:\d{2}(?::\d{2})?|\b\d{4}-\d{2}-\d{2}\b)", body)
                items.append({"section": sec, "quote": body, "anchor": m_ts.group(1) if m_ts else ""})
    return items


def _parse_subtitles(raw_text: str) -> str:
    out: List[str] = []
    cur_ts, prev = "", ""
    for ln in (raw_text or "").replace("\r\n", "\n").splitlines():
        st = ln.strip()
        if not st or st.startswith(("WEBVTT", "Kind:", "Language:")) or st.isdigit():
            continue
        if _SRT_TIME_RE.match(st):
            cur_ts = st.split("-->")[0].strip().split(",")[0].split(".")[0]
            continue
        clean = html.unescape(re.sub(r"<[^>]+>", "", st)).strip()
        if clean and clean != prev:
            out.append(f"[{cur_ts}] {clean}" if cur_ts else clean)
            prev, cur_ts = clean, ""
    return "\n".join(out)


def _extract_file(fp: Path, *, allow_live_tools: bool) -> Dict[str, Any]:
    ext = fp.suffix.lower()
    use_oss = allow_live_tools and get_slot_provider("capture_extractor") != "stdlib-only"
    if ext in (".md", ".txt", ".rst", ".tex", ".py", ".yaml", ".yml"):
        return {"text": fp.read_text(encoding="utf-8", errors="replace"), "extractor": "stdlib_text"}
    if ext in (".srt", ".vtt"):
        return {"text": _parse_subtitles(fp.read_text(encoding="utf-8", errors="replace")), "extractor": "stdlib_subtitle"}
    if ext == ".json":
        return {"text": json.dumps(json.loads(fp.read_text(encoding="utf-8", errors="replace")), ensure_ascii=False, indent=2), "extractor": "stdlib_json"}
    if ext == ".csv":
        rows = list(csv.reader(io.StringIO(fp.read_text(encoding="utf-8", errors="replace"))))
        if not rows:
            return {"text": "", "extractor": "stdlib_csv"}
        hdr = rows[0]
        md = ["| " + " | ".join(hdr) + " |", "| " + " | ".join("---" for _ in hdr) + " |"]
        md.extend("| " + " | ".join(r[: len(hdr)]) + " |" for r in rows[1:])
        return {"text": "\n".join(md), "extractor": "stdlib_csv", "rows_count": len(rows) - 1}
    if ext in (".html", ".htm"):
        if use_oss:
            for cli in ("defuddle", "markitdown"):
                if (exe := find_binary(cli)):
                    cmd = [exe, "parse", str(fp), "--md"] if cli == "defuddle" else [exe, str(fp)]
                    res = run_subprocess(cmd, timeout_sec=30.0)
                    if res["status"] == "ok" and res["stdout"].strip():
                        return {"text": res["stdout"].strip(), "extractor": f"{cli}_cli"}
        raw = fp.read_text(encoding="utf-8", errors="replace")
        return {"text": re.sub(r"\n{3,}", "\n\n", html.unescape(_HTML_STRIP_RE.sub("\n", raw))).strip(), "extractor": "stdlib_html_fallback"}
    if use_oss and ext in (".docx", ".epub", ".pdf", ".odt", ".rtf", ".tex", ".typ", ".org", ".pptx"):
        if (wv := find_binary("weavon")):
            res = run_subprocess([wv, "--sandbox=true", "--offline", str(fp), "-t", "markdown"], timeout_sec=40.0)
            if res["status"] == "ok" and res["stdout"].strip():
                return {"text": res["stdout"].strip(), "extractor": "weavon_cli"}
    if use_oss and (mk := find_binary("markitdown")):
        res = run_subprocess([mk, str(fp)], timeout_sec=45.0)
        if res["status"] == "ok" and res["stdout"].strip():
            return {"text": res["stdout"].strip(), "extractor": "markitdown_cli"}
    return {"text": "", "extractor": "unavailable", "warning": f"No active extractor for {ext}; install weavon/markitdown and pass allow_live_tools=True."}


def _extract_url(url: str) -> Dict[str, Any]:
    u = (url or "").strip()
    if _VIDEO_URL_RE.match(u) and (yt := find_binary("yt-dlp")):
        _validate_public_http_url(u)
        with tempfile.TemporaryDirectory() as tmp:
            res = run_subprocess(
                [yt, "--skip-download", "--write-sub", "--write-auto-sub", "--sub-langs", "zh-Hans,zh,en", "--sub-format", "vtt/srt", "-o", str(Path(tmp) / "vid.%(ext)s"), "--", u],
                timeout_sec=35.0,
            )
            if res["status"] != "ok":
                return {"ok": False, "status": "fetch_failed", "text": "", "extractor": "unavailable"}
            subs = sorted(Path(tmp).glob("*.vtt")) + sorted(Path(tmp).glob("*.srt"))
            if subs:
                parsed = _parse_subtitles(subs[0].read_text(encoding="utf-8", errors="replace"))
                if parsed.strip():
                    return {"text": parsed, "extractor": "yt_dlp_subtitles"}
    page = fetch_url_wsc(u, timeout_sec=30.0)
    page["extractor"] = f"{page['engine']}_cli" if page["ok"] else "unavailable"
    return page


def _fallback_write_note(
    kb_dir: Path,
    *,
    title: str,
    content: str,
    source_url: str,
    tags: Sequence[str],
    subdir: str,
    extractor: str,
    store: Optional[WriteHubStore],
) -> Dict[str, Any]:
    from ...kernel.store import write_kb_note_atomic
    return write_kb_note_atomic(
        kb_dir,
        title=title,
        content=content,
        source_url=source_url,
        tags=tags,
        subdir=subdir,
        extractor=extractor,
        store=store,
    )


def capture_to_kb(
    source: str,
    kb_dir: Path,
    *,
    kind: str = "auto",
    title: str = "",
    tags: Sequence[str] = (),
    source_url: str = "",
    allow_live_tools: bool = False,
    store: Optional[WriteHubStore] = None,
    ingest_fn: Optional[Callable[..., Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Capture note, dictation, highlights, file, URL, or video subtitles into local KB + FTS5 index."""
    if not is_module_enabled("stages.intake"):
        return {"ok": False, "status": "module_detached", "module": "stages.intake", "error": "stages.intake is detached"}
    raw = str(source or "")
    nk = (kind or "auto").strip().lower()
    extractor, warning, extracted = "inline_text", "", raw
    source_info: Dict[str, Any] = {}
    ititle, iurl = title.strip(), source_url.strip()

    if nk == "auto":
        if _URL_RE.match(raw.strip()) and "\n" not in raw.strip():
            nk = "url"
        elif raw.strip() and "\n" not in raw.strip() and len(raw.strip()) < 260 and Path(raw.strip()).is_file():
            nk = "file"
        else:
            nk = "note"

    if nk == "file":
        fp = Path(raw.strip()).resolve()
        if not fp.is_file():
            raise FileNotFoundError(f"Capture source file not found: {raw}")
        res = _extract_file(fp, allow_live_tools=allow_live_tools)
        extracted, extractor, warning = res["text"], res["extractor"], res.get("warning", "")
        ititle = ititle or fp.stem
        iurl = iurl or fp.name
    elif nk == "url":
        iurl = raw.strip()
        ititle = ititle or re.sub(r"^https?://", "", iurl).split("?")[0][:48]
        if allow_live_tools:
            res = _extract_url(iurl)
            if "status" in res:
                source_info["fetch"] = {k: v for k, v in res.items() if k not in ("text", "url", "extractor")}
            if not res.get("text", "").strip():
                return {"ok": False, "status": res["status"], "kind": nk, "extractor": res["extractor"],
                        "error": "No usable public text. No note written.", **source_info}
            extracted, extractor, warning = res["text"], res["extractor"], res.get("warning", "")
        else:
            extracted, extractor, warning = f"Reference URL: {iurl}", "offline_url_stub", "Live fetch disabled (pass allow_live_tools=True)."
    elif nk == "voice":
        vc = clean_voice_dictation(raw)
        extracted, extractor = vc["cleaned_text"], "voice_cleaner"
    elif nk == "highlights":
        hls = parse_highlights(raw)
        extracted = "\n".join(f"- [{h['anchor']}] {h['quote']}" if h["anchor"] else f"- {h['quote']}" for h in hls) or raw
        extractor = f"highlights_parser({len(hls)})"

    if not is_module_enabled("stages.knowledge"):
        sha = hashlib.sha256((extracted or "").encode("utf-8")).hexdigest()[:16]
        return {
            "ok": True,
            "status": "knowledge_detached",
            **source_info,
            "kind": nk,
            "extractor": extractor,
            "rel_path": "",
            "note_path": "",
            "sha256": sha,
            "chars": len(extracted),
            "extracted_text": extracted,
            "warning": warning or "stages.knowledge is detached; capture returned stateless text without writing to KB.",
        }
    writer = ingest_fn if ingest_fn is not None else _fallback_write_note
    ing = writer(
        kb_dir,
        title=ititle or "Captured Note",
        content=extracted,
        source_url=iurl,
        tags=[nk, *tags],
        subdir="captures",
        extractor=extractor,
        store=store,
    )
    if not ing.get("ok"):
        return {
            "ok": False,
            "status": str(ing.get("status") or "ingest_failed"),
            "kind": nk,
            "extractor": extractor,
            "error": str(ing.get("error") or "KB ingest failed"),
            "warning": warning,
        }
    return {
        "ok": True,
        "kind": nk,
        "extractor": extractor,
        **source_info,
        "rel_path": ing["rel_path"],
        "note_path": ing["path"],
        "sha256": ing["sha256"],
        "chars": len(extracted),
        "warning": warning,
        **({"preserved_existing": ing["preserved_existing"]} if ing.get("preserved_existing") else {}),
    }


__all__ = ["capture_to_kb", "clean_voice_dictation", "parse_highlights"]
