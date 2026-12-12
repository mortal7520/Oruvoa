"""Zero-dependency native Word OOXML (.docx) exporter (GB/T 9704, academic, memo) + Track Changes (w:ins/w:del/comments)."""

from __future__ import annotations

import base64
import datetime as _dt
import difflib
import io
import re
import xml.sax.saxutils as _sax
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ...kernel.doc import clean_xml_text, iter_markdown_blocks, strip_frontmatter
from ...kernel.manifest import is_module_enabled

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_TOK_RE = re.compile(r"[\u4e00-\u9fff]|[A-Za-z0-9_'-]+|\s+|[\s\S]")


def _tokenize_lossless(text: str) -> List[str]:
    toks = _TOK_RE.findall(text or "")
    if "".join(toks) != (text or ""):
        raise ValueError("Redline tokenization violated lossless round-trip invariant.")
    return toks

_STYLES: Dict[str, Dict[str, str]] = {
    "gbt9704": {"top": "2098", "bot": "1985", "left": "1588", "right": "1474", "ea": "FangSong_GB2312", "asc": "Times New Roman", "sz": "32", "line": "560", "ind": "640"},
    "academic": {"top": "1440", "bot": "1440", "left": "1440", "right": "1440", "ea": "SimSun", "asc": "Times New Roman", "sz": "24", "line": "360", "ind": "360"},
    "memo": {"top": "1440", "bot": "1440", "left": "1440", "right": "1440", "ea": "Microsoft YaHei", "asc": "Calibri", "sz": "22", "line": "300", "ind": "0"},
}


def _esc(raw: str) -> str:
    return _sax.escape(clean_xml_text(raw), {'"': "&quot;", "'": "&apos;"})


def _run(tag: str, text: str, ea: str = "FangSong", asc: str = "Calibri", sz: str = "22", bold: bool = False) -> str:
    b = "<w:b/>" if bold else ""
    return (
        f'<w:r><w:rPr><w:rFonts w:ascii="{asc}" w:hAnsi="{asc}" w:eastAsia="{ea}"/>'
        f'{b}<w:sz w:val="{sz}"/><w:szCs w:val="{sz}"/></w:rPr>'
        f'<{tag} xml:space="preserve">{_esc(text)}</{tag}></w:r>'
    )


def _pack_docx(doc_xml: str, comments_xml: str = "") -> bytes:
    has_cm = bool(comments_xml)
    ct = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        + ('<Override PartName="/word/comments.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.comments+xml"/>' if has_cm else "")
        + "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )
    doc_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        + ('<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments" Target="comments.xml"/>' if has_cm else "")
        + "</Relationships>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", ct.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels.encode("utf-8"))
        zf.writestr("word/_rels/document.xml.rels", doc_rels.encode("utf-8"))
        zf.writestr("word/document.xml", doc_xml.encode("utf-8"))
        if has_cm:
            zf.writestr("word/comments.xml", comments_xml.encode("utf-8"))
    return buf.getvalue()


def _docx_table_from_rows(headers: Sequence[str], rows: Sequence[Sequence[str]], cfg: Mapping[str, str]) -> Optional[str]:
    parsed = [list(headers)] + [list(r) for r in rows]
    if not parsed:
        return None
    ncols = max(len(r) for r in parsed)
    trs: List[str] = []
    for ridx, r in enumerate(parsed):
        tcs = []
        for c in (r + [""] * (ncols - len(r))):
            shd = '<w:tcPr><w:shd w:val="clear" w:fill="F2EEE6"/></w:tcPr>' if ridx == 0 else ""
            tcs.append(f'<w:tc>{shd}<w:p>{_run("w:t", c, cfg["ea"], cfg["asc"], cfg["sz"], bold=(ridx == 0))}</w:p></w:tc>')
        trs.append(f"<w:tr>{''.join(tcs)}</w:tr>")
    bdr = '<w:tblBorders><w:top w:val="single" w:sz="4" w:color="CCCCCC"/><w:bottom w:val="single" w:sz="4" w:color="CCCCCC"/><w:insideH w:val="single" w:sz="4" w:color="DDDDDD"/></w:tblBorders>'
    return f"<w:tbl><w:tblPr>{bdr}</w:tblPr>{''.join(trs)}</w:tbl>"


def build_docx(markdown_text: str, *, title: str = "Document", style: str = "memo", out_path: Optional[Path] = None) -> Dict[str, Any]:
    """Compile Markdown (H1/H2/H3, tables & bullet lists) into a native .docx archive (GB/T 9704, academic, memo)."""
    if not is_module_enabled("stages.publish"):
        return {"ok": False, "status": "module_detached", "module": "craft.redline_docx", "error": "craft.redline_docx is detached"}
    cfg = _STYLES.get((style or "memo").strip().lower(), _STYLES["memo"])
    paras = [f'<w:p><w:pPr><w:jc w:val="center"/></w:pPr>{_run("w:t", title, cfg["ea"], cfg["asc"], str(int(cfg["sz"]) + 8), bold=True)}</w:p>']
    for blk in iter_markdown_blocks(strip_frontmatter(markdown_text or "").strip()):
        kind = blk["kind"]
        if kind == "table":
            tbl = _docx_table_from_rows(blk["headers"], blk["rows"], cfg)
            if tbl:
                paras.append(tbl)
            continue
        if kind == "list":
            for idx_i, txt in enumerate(blk["items"], start=1):
                bullet = f"{idx_i}. " if blk.get("ordered") else "• "
                paras.append(f'<w:p><w:pPr><w:ind w:left="360"/></w:pPr>{_run("w:t", bullet + txt, cfg["ea"], cfg["asc"], cfg["sz"])}</w:p>')
            continue
        if kind == "heading":
            hlvl = int(blk["level"])
            sz = str(int(cfg["sz"]) + max(0, (4 - hlvl) * 2))
            ppr = f'<w:pPr><w:spacing w:line="{cfg["line"]}" w:lineRule="exact"/></w:pPr>'
            paras.append(f'<w:p>{ppr}{_run("w:t", blk["text"], cfg["ea"], cfg["asc"], sz, bold=True)}</w:p>')
            continue
        if kind == "code":
            for cln in (blk["content"].splitlines() or [""]):
                paras.append(f'<w:p><w:pPr><w:ind w:left="360"/></w:pPr>{_run("w:t", cln, cfg["ea"], "Consolas", cfg["sz"])}</w:p>')
            continue
        if kind == "blockquote":
            txt = " ".join(blk["lines"])
            paras.append(f'<w:p><w:pPr><w:ind w:left="480"/></w:pPr>{_run("w:t", txt, cfg["ea"], cfg["asc"], cfg["sz"])}</w:p>')
            continue
        txt = blk["content"] if kind == "math" else blk["text"]
        ind = f'<w:ind w:firstLine="{cfg["ind"]}"/>' if cfg["ind"] != "0" else ""
        ppr = f'<w:pPr><w:spacing w:line="{cfg["line"]}" w:lineRule="exact"/>{ind}</w:pPr>'
        paras.append(f'<w:p>{ppr}{_run("w:t", txt, cfg["ea"], cfg["asc"], cfg["sz"], bold=False)}</w:p>')
    sect = f'<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="{cfg["top"]}" w:right="{cfg["right"]}" w:bottom="{cfg["bot"]}" w:left="{cfg["left"]}"/></w:sectPr>'
    doc_xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{_W_NS}" xmlns:r="{_R_NS}"><w:body>{"".join(paras)}{sect}</w:body></w:document>'
    raw = _pack_docx(doc_xml)
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(raw)
    return {"ok": True, "style": style, "byte_length": len(raw), "out_path": str(out_path) if out_path else "", "docx_base64": base64.b64encode(raw).decode("ascii")}


def build_redline_docx(
    original_text: str,
    revised_text: Optional[str] = None,
    *,
    edits: Sequence[Mapping[str, Any]] = (),
    comments: Sequence[Mapping[str, Any]] = (),
    author: str = "WriteHub Editor",
    out_path: Optional[Path] = None,
    use_weavon: bool = False,
) -> Dict[str, Any]:
    """Compile Word Track Changes .docx (optional Weavon semantic diff with zero-dep OOXML w:ins/w:del/comments fallback)."""
    if not is_module_enabled("stages.publish"):
        return {"ok": False, "status": "module_detached", "module": "craft.redline_docx", "error": "craft.redline_docx is detached"}
    if use_weavon and revised_text is not None and not comments and not edits:
        from ...connectors.convert_oss import diff_weavon
        wv = diff_weavon(original_text, revised_text, to_fmt="docx", author=author, out_path=out_path)
        if wv.get("ok") and wv.get("content_base64"):
            rc = 0 if (original_text or "") == (revised_text or "") else sum(1 for tag, *_ in difflib.SequenceMatcher(None, _tokenize_lossless(original_text or ""), _tokenize_lossless(revised_text or "")).get_opcodes() if tag != "equal")
            return {"ok": True, "engine": "weavon_diff", "revisions_count": rc, "comments_count": 0, "byte_length": wv["byte_length"], "out_path": wv["out_path"], "docx_base64": wv["content_base64"]}
    iso_ts = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    auto_cm: List[Dict[str, str]] = []
    edit_conflicts: List[Dict[str, Any]] = []
    if revised_text is None:
        base_txt = original_text or ""
        resolved_spans: List[Tuple[int, int, str, str, str]] = []
        for idx_e, ed in enumerate(edits):
            tgt = str(ed.get("matched_text") or ed.get("target") or ed.get("original") or "")
            rep = str(ed.get("replacement") if ed.get("replacement") is not None else ed.get("revised", ""))
            note = str(ed.get("comment") or ed.get("rationale") or "").strip()
            rid = str(ed.get("rule_id") or "").strip()
            if "start" in ed and "end" in ed and ed["start"] is not None and ed["end"] is not None:
                s, e = int(ed["start"]), int(ed["end"])
                if 0 <= s <= e <= len(base_txt) and (not tgt or base_txt[s:e] == tgt):
                    resolved_spans.append((s, e, rep, note, rid))
                else:
                    edit_conflicts.append({"index": idx_e, "reason": "span_mismatch", "start": s, "end": e, "target": tgt})
            elif tgt:
                occ = [m.start() for m in re.finditer(re.escape(tgt), base_txt)]
                if len(occ) == 1:
                    s = occ[0]
                    resolved_spans.append((s, s + len(tgt), rep, note, rid))
                elif len(occ) > 1:
                    edit_conflicts.append({"index": idx_e, "reason": "ambiguous_target_without_span", "occurrences": len(occ), "target": tgt})
        # Check pairwise overlap among resolved spans before applying in reverse offset order
        resolved_spans.sort(key=lambda x: (x[0], x[1]))
        non_overlapping: List[Tuple[int, int, str, str, str]] = []
        for item in resolved_spans:
            if non_overlapping and item[0] < non_overlapping[-1][1]:
                edit_conflicts.append({"reason": "overlapping_edit", "start": item[0], "end": item[1]})
                continue
            non_overlapping.append(item)
        if edit_conflicts:
            return {"ok": False, "error": "Ambiguous or conflicting redline edits.", "conflicts": edit_conflicts, "revisions_count": 0, "comments_count": 0}
        rev = base_txt
        for s, e, rep, note, rid in reversed(non_overlapping):
            orig_seg = rev[s:e]
            rev = rev[:s] + rep + rev[e:]
            if note or rid:
                auto_cm.append({"anchor": rep or orig_seg, "text": f"[{rid}] {note}" if rid else note})
        revised_text = rev

    all_cm = auto_cm + [{"anchor": str(c.get("anchor", "")), "text": str(c.get("text") or c.get("comment") or "")} for c in comments if str(c.get("text") or c.get("comment") or "").strip()]
    op = [p.strip() for p in re.split(r"\n\s*\n+", (original_text or "").replace("\r\n", "\n").strip()) if p.strip()] or [""]
    rp = [p.strip() for p in re.split(r"\n\s*\n+", (revised_text or "").replace("\r\n", "\n").strip()) if p.strip()] or [""]
    mx = max(len(op), len(rp))
    op += [""] * (mx - len(op))
    rp += [""] * (mx - len(rp))

    cm_xml_list: List[str] = []
    para_cm: Dict[int, List[int]] = {}
    for cid, cm in enumerate(all_cm):
        tidx = next((i for i, (a, b) in enumerate(zip(op, rp)) if cm["anchor"] and (cm["anchor"] in a or cm["anchor"] in b)), 0)
        para_cm.setdefault(tidx, []).append(cid)
        cm_xml_list.append(f'<w:comment w:id="{cid}" w:author="{_esc(author)}" w:date="{iso_ts}" w:initials="WH"><w:p>{_run("w:t", cm["text"])}</w:p></w:comment>')

    rev_start = len(all_cm) + 1
    rev_id = rev_start
    body_p: List[str] = []
    for idx, (a, b) in enumerate(zip(op, rp)):
        at, bt = _tokenize_lossless(a), _tokenize_lossless(b)
        parts: List[str] = [f'<w:commentRangeStart w:id="{cid}"/>' for cid in para_cm.get(idx, ())]
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, at, bt, autojunk=False).get_opcodes():
            if tag == "equal":
                seg = "".join(at[i1:i2])
                if seg:
                    parts.append(_run("w:t", seg))
            elif tag in ("delete", "replace"):
                ds = "".join(at[i1:i2])
                if ds:
                    parts.append(f'<w:del w:id="{rev_id}" w:author="{_esc(author)}" w:date="{iso_ts}">{_run("w:delText", ds)}</w:del>')
                    rev_id += 1
                if tag == "replace":
                    ins = "".join(bt[j1:j2])
                    if ins:
                        parts.append(f'<w:ins w:id="{rev_id}" w:author="{_esc(author)}" w:date="{iso_ts}">{_run("w:t", ins)}</w:ins>')
                        rev_id += 1
            elif tag == "insert":
                ins = "".join(bt[j1:j2])
                if ins:
                    parts.append(f'<w:ins w:id="{rev_id}" w:author="{_esc(author)}" w:date="{iso_ts}">{_run("w:t", ins)}</w:ins>')
                    rev_id += 1
        for cid in para_cm.get(idx, ()):
            parts.append(f'<w:commentRangeEnd w:id="{cid}"/><w:r><w:commentReference w:id="{cid}"/></w:r>')
        body_p.append(f"<w:p>{''.join(parts)}</w:p>")

    doc_xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{_W_NS}" xmlns:r="{_R_NS}"><w:body>'
        + "".join(body_p)
        + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr></w:body></w:document>'
    )
    cm_xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:comments xmlns:w="{_W_NS}">{"".join(cm_xml_list)}</w:comments>' if cm_xml_list else ""
    raw = _pack_docx(doc_xml, cm_xml)
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(raw)
    return {
        "ok": True,
        "revisions_count": rev_id - rev_start,
        "comments_count": len(cm_xml_list),
        "byte_length": len(raw),
        "out_path": str(out_path) if out_path else "",
        "docx_base64": base64.b64encode(raw).decode("ascii"),
    }


__all__ = ["build_docx", "build_redline_docx"]
