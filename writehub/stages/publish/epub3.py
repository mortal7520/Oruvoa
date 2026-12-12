"""Zero-dependency spec-valid EPUB 3 book compiler (uncompressed mimetype first entry)."""

from __future__ import annotations

import base64
import datetime as _dt
import hashlib
import io
import re
import xml.sax.saxutils as _sax
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ...kernel.doc import clean_xml_text, iter_markdown_blocks, strip_frontmatter
from ...kernel.manifest import is_module_enabled

EPUB_MIME = "application/epub+zip"
_CSS = (
    "body{font-family:Georgia,'Songti SC','Noto Serif CJK SC',serif;line-height:1.75;margin:1.2em;color:#1c1b18;}"
    "h1,h2,h3{line-height:1.3;margin:1.4em 0 .6em;}p{margin:0 0 .95em;}"
    "blockquote{margin:1em 0;padding:.4em 1em;border-left:3px solid #888;color:#444;}"
    "table{border-collapse:collapse;width:100%;margin:1em 0;}th,td{border:1px solid #ccc;padding:6px 8px;text-align:left;}"
    "pre,code{font-family:monospace;font-size:.9em;}"
)


def _esc(s: str) -> str:
    return _sax.escape(clean_xml_text(s or ""), {'"': "&quot;"})


def _inline(text: str) -> str:
    parts = re.split(r"(`[^`\n]+`)", text or "")
    out: List[str] = []
    for p in parts:
        if p.startswith("`") and p.endswith("`") and len(p) >= 2:
            out.append(f"<code>{_esc(p[1:-1])}</code>")
        else:
            s = _esc(p)
            s = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', s)
            s = re.sub(r"\*\*([^*\n]+)\*\*", r"<strong>\1</strong>", s)
            out.append(re.sub(r"\*([^*\n]+)\*", r"<em>\1</em>", s))
    return "".join(out)


def _md_to_xhtml(md: str) -> str:
    out: List[str] = []
    for blk in iter_markdown_blocks(md or ""):
        kind = blk["kind"]
        if kind == "code":
            out.append(f"<pre><code>{_esc(blk['content'])}</code></pre>")
        elif kind == "heading":
            lvl = min(6, max(1, int(blk["level"])))
            out.append(f"<h{lvl}>{_inline(blk['text'])}</h{lvl}>")
        elif kind == "table":
            head = "<tr>" + "".join(f"<th>{_inline(c)}</th>" for c in blk["headers"]) + "</tr>"
            body_r = "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in blk["rows"])
            out.append(f"<table><thead>{head}</thead><tbody>{body_r}</tbody></table>")
        elif kind == "list":
            tag = "ol" if blk.get("ordered") else "ul"
            items = "".join(f"<li>{_inline(it)}</li>" for it in blk["items"])
            out.append(f"<{tag}>{items}</{tag}>")
        elif kind == "blockquote":
            out.append(f"<blockquote><p>{_inline(' '.join(blk['lines']))}</p></blockquote>")
        elif kind == "math":
            out.append(f"<p><code>{_esc(blk['content'])}</code></p>")
        else:
            out.append(f"<p>{_inline(' '.join(ln.strip() for ln in blk['text'].splitlines()))}</p>")
    return "\n".join(out) or "<p></p>"


def compile_epub3(
    markdown_text: str,
    *,
    title: str = "Untitled Book",
    author: str = "Author",
    language: str = "zh-CN",
    chapters: Optional[Sequence[Mapping[str, Any]]] = None,
    out_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Compile Markdown or explicit chapter dicts into a spec-valid EPUB 3 archive."""
    if not is_module_enabled("stages.publish"):
        return {"ok": False, "status": "module_detached", "module": "craft.epub3", "error": "craft.epub3 is detached"}
    ntitle = (title or "Untitled Book").strip()
    if chapters:
        ch_list = [(str(c.get("title") or f"Chapter {i}"), str(c.get("content") or "")) for i, c in enumerate(chapters, 1)]
    else:
        clean = strip_frontmatter(markdown_text or "").strip()
        ch_list, cur_t, cur_b = [], ntitle, []
        for blk in iter_markdown_blocks(clean):
            if blk["kind"] == "heading" and int(blk["level"]) <= 2:
                if cur_b:
                    ch_list.append((cur_t, "\n\n".join(cur_b).strip()))
                    cur_b = []
                cur_t = blk["text"].strip()
            else:
                cur_b.append(blk["raw"])
        if cur_b or not ch_list:
            ch_list.append((cur_t, "\n\n".join(cur_b).strip()))

    h = hashlib.sha256(f"{ntitle}|{author}|{len(ch_list)}".encode("utf-8")).hexdigest()
    uid = f"urn:uuid:{h[:8]}-{h[8:12]}-4{h[13:16]}-8{h[17:20]}-{h[20:32]}"
    mod = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    man_items = ['<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>', '<item id="css" href="style.css" media-type="text/css"/>']
    spine, nav_li, ch_files = [], [], []
    for idx, (ct, body) in enumerate(ch_list, 1):
        fn, cid = f"ch{idx:03d}.xhtml", f"ch{idx:03d}"
        man_items.append(f'<item id="{cid}" href="{fn}" media-type="application/xhtml+xml"/>')
        spine.append(f'<itemref idref="{cid}"/>')
        nav_li.append(f'<li><a href="{fn}">{_esc(ct)}</a></li>')
        body_norm = re.sub(r"\A#\s+" + re.escape(ct) + r"\s*(?:\n|$)", "", body.strip())
        ch_files.append((
            f"OEBPS/{fn}",
            f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="{_esc(language)}">\n'
            f'<head><title>{_esc(ct)}</title><link rel="stylesheet" type="text/css" href="style.css"/></head>\n'
            f'<body><h1>{_esc(ct)}</h1>\n{_md_to_xhtml(body_norm)}\n</body></html>\n',
        ))

    nav = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{_esc(language)}">\n'
        f'<head><title>{_esc(ntitle)}</title><link rel="stylesheet" type="text/css" href="style.css"/></head>\n'
        f'<body><nav epub:type="toc" id="toc"><h1>{_esc(ntitle)}</h1><ol>{"".join(nav_li)}</ol></nav></body></html>\n'
    )
    opf = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="pub-id">\n'
        f'  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n    <dc:identifier id="pub-id">{uid}</dc:identifier>\n'
        f'    <dc:title>{_esc(ntitle)}</dc:title>\n    <dc:creator>{_esc(author)}</dc:creator>\n'
        f'    <dc:language>{_esc(language)}</dc:language>\n    <meta property="dcterms:modified">{mod}</meta>\n  </metadata>\n'
        f'  <manifest>{"".join(man_items)}</manifest>\n  <spine>{"".join(spine)}</spine>\n</package>\n'
    )
    cont = '<?xml version="1.0" encoding="UTF-8"?>\n<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>\n'

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zi = zipfile.ZipInfo("mimetype")
        zi.compress_type = zipfile.ZIP_STORED
        zf.writestr(zi, EPUB_MIME.encode("ascii"))
        zf.writestr("META-INF/container.xml", cont.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/content.opf", opf.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/nav.xhtml", nav.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        zf.writestr("OEBPS/style.css", _CSS.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
        for zpath, content in ch_files:
            zf.writestr(zpath, content.encode("utf-8"), compress_type=zipfile.ZIP_DEFLATED)
    raw = buf.getvalue()
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(raw)
    return {"ok": True, "title": ntitle, "chapters_count": len(ch_list), "byte_length": len(raw), "out_path": str(out_path) if out_path else "", "epub_base64": base64.b64encode(raw).decode("ascii")}


__all__ = ["EPUB_MIME", "compile_epub3"]
