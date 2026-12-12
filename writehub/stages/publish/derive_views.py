"""Absorbed local craft gem: 1-source Multi-View Markdown derivation (X thread, Xiaohongshu, TL;DR, Release) & zero-dep SVG cards."""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from ...kernel.doc import clean_xml_text, strip_frontmatter
from ...kernel.manifest import is_module_enabled


def _split_points(markdown_text: str) -> List[str]:
    clean = strip_frontmatter(markdown_text or "").strip()
    pts: List[str] = []
    for blk in re.split(r"\n\s*\n+", clean):
        s = re.sub(r"[#*`>]+", "", blk).strip()
        s = re.sub(r"\s+", " ", s)
        if len(s) >= 8:
            pts.append(s)
    return pts


def derive_markdown_views(markdown_text: str, *, title: str = "Update", views: Sequence[str] = ("x_thread", "xiaohongshu", "exec_tldr", "release_notes")) -> Dict[str, Any]:
    """Derive multiple clean distribution views from one canonical Markdown source."""
    if not is_module_enabled("stages.publish"):
        return {"ok": True, "status": "detached", "views": {}}
    pts = _split_points(markdown_text)
    out: Dict[str, Any] = {}
    want = {v.strip().lower() for v in views}

    if "x_thread" in want:
        tweets: List[str] = [f"1/ {title[:220]}"]
        for i, p in enumerate(pts[:8], 2):
            tweets.append(f"{i}/ {p[:260]}")
        out["x_thread"] = {"posts": tweets, "markdown": "\n\n---\n\n".join(tweets)}

    if "xiaohongshu" in want:
        bullets = "\n".join(f"- {p[:72]}" for p in pts[:5])
        out["xiaohongshu"] = {
            "title": title[:20],
            "body": f"{title}\n\n{bullets}\n\n#写作效率 #工具推荐 #复盘",
        }

    if "exec_tldr" in want:
        lead = pts[0][:180] if pts else title
        rest = "\n".join(f"- {p[:120]}" for p in pts[1:4])
        out["exec_tldr"] = f"## TL;DR: {title}\n\n{lead}\n\n{rest}".strip()

    if "release_notes" in want:
        items = "\n".join(f"- {p[:140]}" for p in pts[:8])
        out["release_notes"] = f"## {title}\n\n### Highlights\n{items}"

    return {"ok": True, "title": title, "points_used": len(pts), "views": out}


def render_svg_card(
    title: str,
    body: str,
    *,
    footer: str = "WriteHub v9.0",
    ratio: str = "3:4",
    accent: str = "#B85A3A",
    out_path: Optional[Path] = None,
    rasterize_png: bool = False,
    out_png: Optional[Path] = None,
) -> Dict[str, Any]:
    """Render an editorial SVG card & optionally rasterize crisp PNG via linebender/resvg."""
    w, h = (900, 1200) if ratio == "3:4" else (1280, 720)
    max_chars = 24 if ratio == "3:4" else 38
    wrapped: List[str] = []
    for para in (body or "").splitlines():
        st = para.strip()
        while len(st) > max_chars:
            wrapped.append(st[:max_chars])
            st = st[max_chars:]
        if st:
            wrapped.append(st)
    wrapped = wrapped[: (14 if ratio == "3:4" else 8)]

    y0 = 260 if ratio == "3:4" else 220
    line_h = 52 if ratio == "3:4" else 48
    body_svg = "\n".join(
        f'  <text x="72" y="{y0 + i * line_h}" font-size="30" fill="#2B2824">{html.escape(clean_xml_text(ln))}</text>'
        for i, ln in enumerate(wrapped)
    )
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">\n'
        f'  <rect width="{w}" height="{h}" fill="#FAF8F4"/>\n'
        f'  <rect x="44" y="44" width="{w - 88}" height="{h - 88}" rx="18" fill="#FFFFFF" stroke="#DFD9CD" stroke-width="2"/>\n'
        f'  <rect x="72" y="88" width="64" height="6" rx="3" fill="{html.escape(clean_xml_text(accent), quote=True)}"/>\n'
        f'  <text x="72" y="168" font-size="44" font-weight="700" fill="#1C1A17">{html.escape(clean_xml_text((title or "")[:36]))}</text>\n'
        f'{body_svg}\n'
        f'  <line x1="72" y1="{h - 118}" x2="{w - 72}" y2="{h - 118}" stroke="#E6E0D4" stroke-width="1"/>\n'
        f'  <text x="72" y="{h - 78}" font-size="22" fill="#6B655C">{html.escape(clean_xml_text(footer[:48]))}</text>\n'
        f'</svg>\n'
    )
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(svg, encoding="utf-8", newline="\n")
    res: Dict[str, Any] = {"ok": True, "ratio": ratio, "width": w, "height": h, "byte_length": len(svg.encode("utf-8")), "out_path": str(out_path) if out_path else "", "svg": svg}
    if rasterize_png or out_png is not None:
        from ...connectors.convert_oss import rasterize_svg_resvg
        png = rasterize_svg_resvg(svg, width=w, out_png=out_png)
        res["png"] = {k: v for k, v in png.items() if k != "png_base64"}
        if png.get("ok") and png.get("png_base64"):
            res["png_base64"] = png["png_base64"]
            res["byte_length"] = int(png.get("byte_length") or res["byte_length"])
            if out_png is not None:
                res["out_path"] = str(out_png)
        else:
            res["ok"] = False
            res["error"] = str(png.get("error") or "PNG rasterization failed")
    return res


def build_storyboard_json(markdown_text: str, *, title: str = "Storyboard", fps: int = 30) -> Dict[str, Any]:
    """Export HyperFrames-compatible Storyboard JSON + Podcast Chapters JSON (v1.2.0) from Markdown."""
    clean = strip_frontmatter(markdown_text or "").strip()
    scenes: List[Dict[str, Any]] = []
    chapters: List[Dict[str, Any]] = []
    cur_h, cur_t = title, 0.0
    for blk in re.split(r"\n\s*\n+", clean):
        st = blk.strip()
        if not st or st.startswith("```"):
            continue
        if (hm := re.match(r"^#{1,3}\s+(.+)$", st)):
            cur_h = hm.group(1).strip()
            chapters.append({"startTime": round(cur_t, 2), "title": cur_h})
            continue
        nar = re.sub(r"[*_`#>]+", "", st).strip()
        if not nar:
            continue
        hz = len(re.findall(r"[\u4e00-\u9fff]", nar))
        en = len(re.findall(r"[A-Za-z0-9_'-]+", nar))
        dur = max(2.0, round((hz / 220.0 + en / 150.0) * 60.0, 2))
        scenes.append({"id": f"scene-{len(scenes) + 1:02d}", "heading": cur_h, "start_sec": round(cur_t, 2), "duration_sec": dur, "narration": nar, "visual_cue": cur_h})
        cur_t += dur
    if not chapters and scenes:
        chapters.append({"startTime": 0.0, "title": title})
    return {
        "ok": True,
        "schema": "writehub-storyboard/v1",
        "target": "hyperframes",
        "title": title,
        "fps": int(fps),
        "total_duration_sec": round(cur_t, 2),
        "scenes": scenes,
        "podcast_chapters": {"version": "1.2.0", "chapters": chapters},
    }


def build_syndication_feeds(
    items: Sequence[Dict[str, Any]],
    *,
    site_title: str = "WriteHub Feed",
    site_url: str = "https://example.com",
    site_author: str = "WriteHub",
) -> Dict[str, Any]:
    """Emit zero-dependency spec-valid RSS 2.0 (RFC 822 pubDate), Atom 1.0 (RFC 4287 author) & JSON Feed 1.1."""
    import datetime as _dt
    import email.utils as _email_utils
    import json

    now_dt = _dt.datetime.now(_dt.timezone.utc)
    now_iso = now_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _parse_dt(raw: str) -> _dt.datetime:
        s = (raw or "").strip()
        if not s:
            return now_dt
        try:
            parsed = _dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=_dt.timezone.utc)
        except ValueError:
            try:
                parsed = _email_utils.parsedate_to_datetime(s)
                return parsed if parsed.tzinfo else parsed.replace(tzinfo=_dt.timezone.utc)
            except (TypeError, ValueError):
                return now_dt

    raw_base = (site_url or "https://example.com").strip().rstrip("/")
    base = raw_base if raw_base.startswith(("https://", "http://")) else "https://example.com"
    stitle = clean_xml_text(site_title or "WriteHub Feed")
    sauthor = clean_xml_text(site_author or "WriteHub") or "WriteHub"
    rss_items: List[str] = []
    atom_entries: List[str] = []
    jf_items: List[Dict[str, Any]] = []
    for idx, it in enumerate(items, 1):
        t = clean_xml_text(str(it.get("title") or f"Post {idx}"))
        cand_u = str(it.get("url") or f"{base}/post-{idx}").strip()
        url = cand_u if cand_u.startswith(("https://", "http://")) else f"{base}/post-{idx}"
        summary = clean_xml_text(str(it.get("summary") or it.get("content") or "")[:400])
        item_dt = _parse_dt(str(it.get("date") or ""))
        dt_iso = item_dt.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        dt_rfc822 = _email_utils.format_datetime(item_dt.astimezone(_dt.timezone.utc), usegmt=True)
        iauthor = clean_xml_text(str(it.get("author") or sauthor)) or sauthor
        rss_items.append(
            f"  <item><title>{html.escape(t)}</title><link>{html.escape(url)}</link><guid>{html.escape(url)}</guid>"
            f"<pubDate>{html.escape(dt_rfc822)}</pubDate><description>{html.escape(summary)}</description></item>"
        )
        atom_entries.append(
            f"  <entry><id>{html.escape(url)}</id><title>{html.escape(t)}</title><author><name>{html.escape(iauthor)}</name></author>"
            f"<link href=\"{html.escape(url, quote=True)}\"/><updated>{html.escape(dt_iso)}</updated><summary>{html.escape(summary)}</summary></entry>"
        )
        jf_items.append({"id": url, "url": url, "title": t, "authors": [{"name": iauthor}], "content_text": summary, "date_published": dt_iso})

    rss = f'<?xml version="1.0" encoding="UTF-8"?>\n<rss version="2.0"><channel>\n  <title>{html.escape(stitle)}</title><link>{html.escape(base)}</link><description>{html.escape(stitle)}</description>\n' + "\n".join(rss_items) + "\n</channel></rss>\n"
    atom = (
        f'<?xml version="1.0" encoding="UTF-8"?>\n<feed xmlns="http://www.w3.org/2005/Atom">\n'
        f'  <id>{html.escape(base)}/</id><title>{html.escape(stitle)}</title><author><name>{html.escape(sauthor)}</name></author><updated>{now_iso}</updated>\n'
        + "\n".join(atom_entries)
        + "\n</feed>\n"
    )
    jf = json.dumps({"version": "https://jsonfeed.org/version/1.1", "title": stitle, "home_page_url": base, "authors": [{"name": sauthor}], "items": jf_items}, ensure_ascii=False, indent=2)
    return {"ok": True, "items_count": len(jf_items), "rss_xml": rss, "atom_xml": atom, "json_feed": jf}


__all__ = ["build_storyboard_json", "build_syndication_feeds", "derive_markdown_views", "render_svg_card"]
