"""Human-gated Draftbox: Wenyan + Win32 CF_HTML clipboard, Gmail Draft, Feishu TSV, CF Pages llms.txt & NotebookLM."""

from __future__ import annotations

import ctypes
import datetime as _dt
import hashlib
import html
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ... import __version__
from ...connectors.ecosystem import run_local_cli_gated
from ...connectors.publish_oss import render_wenyan
from ...connectors.registry import find_binary, run_subprocess
from ...kernel.doc import is_gfm_table_sep, parse_gfm_table_row
from ...kernel.manifest import is_module_enabled

TARGETS = ("wechat_clipboard", "gmail_draft", "feishu_tsv", "cf_pages_bundle", "notebooklm_pack", "substack_ghost_md")


def _slug(s: str) -> str:
    return re.sub(r"[^0-9A-Za-z\u4e00-\u9fff_-]+", "-", (s or "draft").strip()).strip("-").lower()[:64] or "draft"


def build_cf_html(fragment: str, *, source_url: str = "https://writehub.local/") -> bytes:
    """Build exact Windows CF_HTML v0.9 payload with UTF-8 byte offsets for WeChat MP paste."""
    frag = (fragment or "").strip()
    pre = "<html>\r\n<body>\r\n<!--StartFragment-->"
    suf = "<!--EndFragment-->\r\n</body>\r\n</html>"
    body = f"{pre}{frag}{suf}".encode("utf-8")
    tpl = (
        "Version:0.9\r\nStartHTML:{sh:010d}\r\nEndHTML:{eh:010d}\r\n"
        "StartFragment:{sf:010d}\r\nEndFragment:{ef:010d}\r\nSourceURL:{url}\r\n"
    )
    sh = len(tpl.format(sh=0, eh=0, sf=0, ef=0, url=source_url).encode("utf-8"))
    eh = sh + len(body)
    sf = sh + len(pre.encode("utf-8"))
    ef = sf + len(frag.encode("utf-8"))
    return tpl.format(sh=sh, eh=eh, sf=sf, ef=ef, url=source_url).encode("utf-8") + body


def copy_cf_html_win32(cf_html_bytes: bytes) -> Tuple[bool, str]:
    """Copy CF_HTML bytes onto Windows clipboard with explicit 64-bit Win32 ctypes signatures."""
    if os.name != "nt":
        return False, "CF_HTML native clipboard is Windows-only."
    try:
        from ctypes import wintypes
        u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
        u32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
        u32.RegisterClipboardFormatW.restype = wintypes.UINT
        u32.OpenClipboard.argtypes = [wintypes.HWND]
        u32.OpenClipboard.restype = wintypes.BOOL
        u32.EmptyClipboard.restype = wintypes.BOOL
        u32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        u32.SetClipboardData.restype = wintypes.HANDLE
        u32.CloseClipboard.restype = wintypes.BOOL
        u32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        u32.CreateWindowExW.restype = wintypes.HWND
        u32.DestroyWindow.argtypes = [wintypes.HWND]
        u32.DestroyWindow.restype = wintypes.BOOL
        k32.GetConsoleWindow.restype = wintypes.HWND
        k32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
        k32.GlobalAlloc.restype = wintypes.HGLOBAL
        k32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        k32.GlobalUnlock.restype = wintypes.BOOL
        k32.GlobalFree.argtypes = [wintypes.HGLOBAL]
        k32.GlobalFree.restype = wintypes.HGLOBAL

        fmt = u32.RegisterClipboardFormatW("HTML Format")
        if not fmt:
            return False, "RegisterClipboardFormatW failed."
        # Win32 requires a valid non-NULL HWND owner for OpenClipboard before EmptyClipboard + SetClipboardData.
        created_hwnd = None
        hwnd = k32.GetConsoleWindow()
        if not hwnd:
            hwnd = u32.CreateWindowExW(0, "STATIC", "WriteHubClipboard", 0, 0, 0, 0, 0, None, None, None, None)
            created_hwnd = hwnd
        if not hwnd:
            return False, "Unable to acquire valid Win32 clipboard owner HWND."
        raw = cf_html_bytes + b"\x00"
        hmem = k32.GlobalAlloc(0x0042, len(raw))
        if not hmem:
            if created_hwnd:
                u32.DestroyWindow(created_hwnd)
            return False, "GlobalAlloc failed."
        ptr = k32.GlobalLock(hmem)
        if not ptr:
            k32.GlobalFree(hmem)
            if created_hwnd:
                u32.DestroyWindow(created_hwnd)
            return False, "GlobalLock failed."
        ctypes.memmove(ptr, raw, len(raw))
        k32.GlobalUnlock(hmem)
        try:
            if not u32.OpenClipboard(hwnd):
                k32.GlobalFree(hmem)
                return False, "Clipboard is busy."
            try:
                if not u32.EmptyClipboard():
                    k32.GlobalFree(hmem)
                    return False, "EmptyClipboard failed."
                if not u32.SetClipboardData(fmt, hmem):
                    k32.GlobalFree(hmem)
                    return False, "SetClipboardData failed."
            finally:
                u32.CloseClipboard()
        finally:
            if created_hwnd:
                u32.DestroyWindow(created_hwnd)
        return True, "Copied Win32 CF_HTML to clipboard; paste directly into WeChat MP editor."
    except Exception as exc:
        return False, f"Win32 CF_HTML copy failed: {exc}"


def export_feishu_tsv(markdown_text: str) -> str:
    """Convert Markdown tables or bullet lists into UTF-8 TSV for Feishu Bitable / Excel."""
    rows: List[List[str]] = []
    for ln in (markdown_text or "").replace("\r\n", "\n").splitlines():
        st = ln.strip()
        if st.startswith("|") and st.endswith("|"):
            if is_gfm_table_sep(st):
                continue
            rows.append(parse_gfm_table_row(st))
    if not rows:
        rows.append(["Section", "Item", "Details"])
        sec = "General"
        for ln in (markdown_text or "").splitlines():
            st = ln.strip()
            if (hm := re.match(r"^#{1,3}\s+(.+)$", st)):
                sec = hm.group(1).strip()
            elif (bm := re.match(r"^(?:[-*]|\d+[.)、])\s+(.+)$", st)):
                parts = re.split(r"[：:]", bm.group(1).strip(), maxsplit=1)
                rows.append([sec, re.sub(r"\*\*", "", parts[0]).strip(), re.sub(r"\*\*", "", parts[1]).strip() if len(parts) > 1 else ""])
    return "\n".join("\t".join(c.replace("\t", " ").replace("\n", " ") for c in r) for r in rows) + "\n"


def prepare_draftbox(
    title: str,
    markdown_text: str,
    *,
    target: str = "wechat_clipboard",
    out_dir: Optional[Path] = None,
    recipient: str = "",
    subject: str = "",
    wechat_theme: str = "default",
    tags: Sequence[str] = (),
    execute_local: bool = False,
) -> Dict[str, Any]:
    """Compile human-gated draftbox bundle (NEVER auto-publishes or auto-sends)."""
    if not is_module_enabled("stages.publish"):
        return {"ok": False, "status": "module_detached", "module": "stages.publish", "error": "stages.publish is detached"}
    tgt = (target or "wechat_clipboard").strip().lower()
    if tgt not in TARGETS:
        raise ValueError(f"Unsupported target '{target}'. Choose: {', '.join(TARGETS)}")
    now_iso = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    clean_title = re.sub(r"[\r\n]+", " ", title or "Draft").strip() or "Draft"
    md = (markdown_text or "").replace("\r\n", "\n").strip()
    sha = hashlib.sha256(md.encode("utf-8")).hexdigest()[:16]
    slug = _slug(clean_title)
    files: Dict[str, str] = {}
    cmd_hint: List[str] = []
    executed = False
    cli_out = ""
    note = "Draftbox bundle compiled; human review required before publishing."

    if tgt == "wechat_clipboard":
        wy = render_wenyan(md, theme=wechat_theme)
        frag = str(wy.get("html") or "").strip()
        if not wy.get("ok") or not frag:
            return {
                "ok": False,
                "status": str(wy.get("status") or "render_failed"),
                "target": tgt,
                "title": title,
                "sha256": sha,
                "human_review_required": True,
                "auto_publish_forbidden": True,
                "executed_local": False,
                "error": str(wy.get("error") or "WeChat HTML rendering returned empty content."),
                "files": [],
                "written_paths": [],
            }
        cf_bytes = build_cf_html(frag)
        files[f"{slug}.wechat.html"] = frag
        files[f"{slug}.cf_html.txt"] = cf_bytes.decode("utf-8", errors="replace")
        note = f"WeChat draft rendered via {wy.get('engine')}; review before publishing."
        if execute_local:
            executed, note = copy_cf_html_win32(cf_bytes)
            if not executed:
                return {
                    "ok": False,
                    "status": "clipboard_failed",
                    "target": tgt,
                    "title": title,
                    "sha256": sha,
                    "human_review_required": True,
                    "auto_publish_forbidden": True,
                    "executed_local": False,
                    "error": note,
                    "note": note,
                    "files": list(files.keys()),
                    "written_paths": [],
                }
    elif tgt == "gmail_draft":
        subj = re.sub(r"[\r\n]+", " ", subject or clean_title).strip() or clean_title
        recip = re.sub(r"[\r\n\s]+", "", recipient or "").strip()
        if recip.startswith("-"):
            raise ValueError("Invalid recipient address.")
        files[f"{slug}.gmail-draft.json"] = json.dumps(
            {"to": recip, "subject": subj, "body_markdown": md, "created_at": now_iso, "human_gate": "draft_only"},
            ensure_ascii=False, indent=2,
        ) + "\n"
        gmail_bin = find_binary("gmail")
        to_arg = [f"--to={recip}"] if recip else []
        cmd_hint = [gmail_bin or "gmail", "drafts", "create", f"--subject={subj}", *to_arg, "--body-file", f"{slug}.body.txt"]
        files[f"{slug}.body.txt"] = md + "\n"
        if execute_local and gmail_bin:
            with tempfile.TemporaryDirectory() as tmp:
                bf = Path(tmp) / "body.txt"
                bf.write_text(md, encoding="utf-8")
                res = run_subprocess([gmail_bin, "drafts", "create", f"--subject={subj}", *to_arg, "--body-file", str(bf)], timeout_sec=25.0)
                if res["status"] != "ok":
                    # Fallback to stdin pipe if gmail CLI uses --body -
                    res = run_subprocess([gmail_bin, "drafts", "create", f"--subject={subj}", *to_arg, "--body", "-"], stdin_text=md, timeout_sec=25.0)
                executed = res["status"] == "ok"
                cli_out = (res["stdout"] or res["stderr"]).strip()[:400]
                note = "Created Gmail Draft (NOT sent)." if executed else f"Gmail draft CLI error: {cli_out}"
    elif tgt == "feishu_tsv":
        files[f"{slug}.tsv"] = export_feishu_tsv(md)
    elif tgt == "cf_pages_bundle":
        from .derive_views import build_syndication_feeds
        wy = render_wenyan(md, theme=wechat_theme)
        frag = str(wy.get("html") or "").strip()
        if not wy.get("ok") or not frag:
            return {
                "ok": False,
                "status": str(wy.get("status") or "render_failed"),
                "target": tgt,
                "title": title,
                "sha256": sha,
                "human_review_required": True,
                "auto_publish_forbidden": True,
                "executed_local": False,
                "error": str(wy.get("error") or "CF Pages HTML rendering returned empty content."),
                "files": [],
                "written_paths": [],
            }
        files["index.html"] = (
            f"<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
            f"<title>{html.escape(title)}</title></head><body style='max-width:780px;margin:32px auto;padding:0 18px;'>{frag}</body></html>\n"
        )
        files["llms.txt"] = f"# {title}\n\n> Built by WriteHub v{__version__} ({now_iso})\n\n- [{title}](index.html)\n- [Full Markdown](llms-full.txt)\n- [RSS](rss.xml) | [Atom](atom.xml) | [JSON Feed](feed.json)\n"
        files["llms-full.txt"] = f"# {title}\n\n{md}\n"
        feeds = build_syndication_feeds([{"title": title, "url": f"https://example.com/{slug}", "summary": md[:300], "date": now_iso}], site_title=title)
        files["rss.xml"] = feeds["rss_xml"]
        files["atom.xml"] = feeds["atom_xml"]
        files["feed.json"] = feeds["json_feed"]
        files["skill.md"] = f"---\nname: {slug}\ndescription: Published reference for {clean_title}\n---\n\n{md}\n"
        deploy_target = str(out_dir or f"./dist-{slug}")
        cmd_hint = [find_binary("cf") or "cf", "pages", "deploy", deploy_target]
    elif tgt == "notebooklm_pack":
        secs = [m.group(1).strip() for m in re.finditer(r"(?m)^#{1,3}\s+(.+)$", md)]
        files[f"{slug}.source.md"] = f"# {clean_title}\n\nSource SHA-256: {sha}\nPrepared: {now_iso}\n\n{md}\n"
        files["manifest.json"] = json.dumps({"title": clean_title, "sha256": sha, "sections": secs, "files": [f"{slug}.source.md"]}, ensure_ascii=False, indent=2) + "\n"
        cmd_hint = [find_binary("notebooklm") or "notebooklm", "source", "add", f"{slug}.source.md"]
    else:
        tlist = ", ".join(re.sub(r"[\r\n]+", " ", str(t)).strip() for t in tags if str(t).strip())
        files[f"{slug}.portable.md"] = f"---\ntitle: \"{clean_title.replace(chr(34), chr(39))}\"\ndate: {now_iso}\ntags: [{tlist}]\nstatus: draft\n---\n\n{md}\n"

    written: List[str] = []
    if out_dir is not None:
        od = Path(out_dir).resolve()
        od.mkdir(parents=True, exist_ok=True)
        # Stage all artifacts in a sibling temporary directory and verify before atomic replacement.
        with tempfile.TemporaryDirectory(dir=str(od), prefix=".writehub-stage-") as stage_dir:
            staged: List[Tuple[Path, Path]] = []
            for name, content in files.items():
                sp = Path(stage_dir) / name
                sp.parent.mkdir(parents=True, exist_ok=True)
                sp.write_text(content, encoding="utf-8", newline="\n")
                if sp.stat().st_size == 0 and content:
                    raise IOError(f"Staged artifact {name} wrote zero bytes.")
                staged.append((sp, od / name))
            for sp, dst in staged:
                dst.parent.mkdir(parents=True, exist_ok=True)
                os.replace(sp, dst)
                written.append(str(dst))
        if execute_local and tgt == "cf_pages_bundle":
            gres = run_local_cli_gated("cloudflare_cli", "cf", ["pages", "deploy", str(od)], confirm=True, timeout_sec=45.0)
            executed = bool(gres.get("executed"))
            cli_out = str(gres.get("output") or gres.get("error") or "")[:400]
            note = "Deployed Cloudflare Pages bundle via cf CLI." if executed else f"cf CLI skipped/error: {cli_out}"
        elif execute_local and tgt == "notebooklm_pack":
            src_f = od / f"{slug}.source.md"
            gres = run_local_cli_gated("notebooklm_cli", "notebooklm", ["source", "add", str(src_f)], confirm=True, timeout_sec=45.0)
            executed = bool(gres.get("executed"))
            cli_out = str(gres.get("output") or gres.get("error") or "")[:400]
            note = "Ingested source pack into NotebookLM." if executed else f"notebooklm CLI skipped/error: {cli_out}"

    return {
        "ok": True,
        "target": tgt,
        "title": title,
        "sha256": sha,
        "human_review_required": True,
        "auto_publish_forbidden": True,
        "executed_local": executed,
        "note": note,
        "cli_output": cli_out,
        "command_hint": cmd_hint,
        "files": list(files.keys()),
        "written_paths": written,
        "preview": next(iter(files.values()), "")[:800],
    }


__all__ = ["TARGETS", "build_cf_html", "copy_cf_html_win32", "export_feishu_tsv", "prepare_draftbox"]
