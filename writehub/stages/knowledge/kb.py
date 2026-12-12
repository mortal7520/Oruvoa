"""Obsidian-compatible Living KB: ingest + SQLite FTS5 indexing, Karpathy LLM-Wiki lint, transclusion & Granola anchor expansion."""

from __future__ import annotations

import datetime as _dt
import hashlib
import os
import re
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from ...connectors.registry import find_binary, run_subprocess
from ...kernel.manifest import get_slot_provider, is_module_enabled, load_local_resources, resolve_home_dir
from ...kernel.store import WriteHubStore, kb_root_id, write_kb_note_atomic

_WIKILINK_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]+)?(?:\|[^\]]+)?\]\]")
_INCLUDE_RE = re.compile(r"\{\{include:([^\}\r\n]+)\}\}")
_PATH_TOK_RE = re.compile(r"`([A-Za-z0-9_./-]+\.(?:py|js|ts|mjs|json|md|yml|yaml|toml|sh|ps1))`")
_NUM_ENT_RE = re.compile(r"([A-Za-z\u4e00-\u9fff]{2,16})\s*(?:为|是|=|:|：)\s*(\d+(?:\.\d+)?\s*(?:%|％|ms|s|GB|MB|元|美元|万|亿))")


def default_kb_dir() -> Path:
    hints = load_local_resources()
    if hints.get("default_kb_dir"):
        return Path(str(hints["default_kb_dir"]))
    return resolve_home_dir() / "local" / "kb"


def _slug(title: str) -> str:
    s = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff_-]+", "-", (title or "note").strip().lower()).strip("-")
    return s[:64] or "note"


def ingest_note(
    kb_dir: Path,
    *,
    title: str,
    content: str,
    source_url: str = "",
    tags: Sequence[str] = (),
    subdir: str = "sources",
    extractor: str = "inline",
    store: Optional[WriteHubStore] = None,
) -> Dict[str, Any]:
    """Write a plain Obsidian-compatible Markdown note, update index.md & index into SQLite FTS5."""
    if not is_module_enabled("stages.knowledge"):
        return {"ok": False, "status": "module_detached", "module": "stages.knowledge", "error": "stages.knowledge is detached"}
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


def reindex_kb(kb_dir: Path, store: WriteHubStore) -> Dict[str, Any]:
    """Index all Markdown files under kb_dir into SQLite FTS5 and prune deleted/renamed notes."""
    if not is_module_enabled("stages.knowledge"):
        return {"ok": False, "status": "module_detached", "module": "stages.knowledge", "indexed": 0, "pruned": 0, "error": "stages.knowledge is detached"}
    root = Path(kb_dir).resolve()
    kid = kb_root_id(root)
    if not root.is_dir():
        pruned = store.prune_kb_notes(set(), kb_id=kid)
        store.rebuild_kb_fts()
        return {"ok": True, "kb_dir": str(root), "indexed": 0, "pruned": pruned}
    count = 0
    seen_rels: Set[str] = set()
    for fp in sorted(root.rglob("*.md")):
        rel_parts = fp.relative_to(root).parts
        if fp.name.lower() == "index.md" or any(p.startswith(".") for p in rel_parts):
            continue
        raw = fp.read_text(encoding="utf-8", errors="replace")
        rel = fp.relative_to(root).as_posix()
        seen_rels.add(rel)
        title = next((ln.lstrip("# ").strip() for ln in raw.splitlines() if ln.strip().startswith("# ")), fp.stem)
        m_url = re.search(r"(?m)^source_url:\s*(.*)$", raw)
        sha = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
        store.upsert_kb_note(rel, fp.stem, title, raw, source_url=m_url.group(1).strip() if m_url else "", sha256=sha, kb_id=kid, rebuild_fts=False)
        count += 1
    pruned = store.prune_kb_notes(seen_rels, kb_id=kid)
    store.rebuild_kb_fts()
    return {"ok": True, "kb_dir": str(root), "indexed": count, "pruned": pruned}


def query_kb(kb_dir: Path, query: str, *, limit: int = 6, store: Optional[WriteHubStore] = None, use_qmd: bool = False) -> Dict[str, Any]:
    """Search KB honoring the declarative kb_search slot (fts5+qmd | fts5-only | scan-only | disabled)."""
    if not is_module_enabled("stages.knowledge"):
        return {"ok": False, "status": "module_detached", "module": "stages.knowledge", "query": query, "hits": [], "error": "stages.knowledge is detached"}
    slot = get_slot_provider("kb_search")
    if slot == "disabled":
        return {"ok": True, "backend": "disabled", "query": query, "hits": []}
    q_clean = (query or "").strip()
    root = Path(kb_dir).resolve()
    kid = kb_root_id(root)
    if slot == "fts5+qmd" and use_qmd and q_clean and not q_clean.startswith("-") and (qmd := find_binary("qmd")):
        res = run_subprocess([qmd, "search", "--json", "-n", str(max(1, int(limit))), "--", q_clean], timeout_sec=12.0)
        if res["status"] == "ok" and res["stdout"].strip():
            import json
            try:
                parsed = json.loads(res["stdout"])
                if isinstance(parsed, list):
                    return {"ok": True, "backend": "qmd_hybrid", "query": query, "hits": parsed[: max(1, int(limit))]}
            except ValueError:
                pass
    if slot != "scan-only" and store is not None:
        fts_hits = store.search_kb_fts(query, limit=limit, kb_id=kid)
        if fts_hits:
            return {"ok": True, "backend": "sqlite_fts5", "query": query, "hits": fts_hits}
    if not root.is_dir():
        return {"ok": True, "backend": "empty", "query": query, "hits": []}
    tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9_'-]{2,}|[\u4e00-\u9fff]{2,}", query or "")]
    if not tokens and (query or "").strip():
        tokens = [query.strip().lower()]
    hits: List[Dict[str, Any]] = []
    for fp in sorted(root.rglob("*.md")):
        rel_parts = fp.relative_to(root).parts
        if fp.name.lower() == "index.md" or any(p.startswith(".") for p in rel_parts):
            continue
        raw = fp.read_text(encoding="utf-8", errors="replace")
        low = raw.lower()
        score = sum(low.count(tok) for tok in tokens)
        if score <= 0:
            continue
        best_ln, best_snip = 1, ""
        for idx, ln in enumerate(raw.splitlines(), start=1):
            if any(tok in ln.lower() for tok in tokens):
                best_ln, best_snip = idx, ln.strip()[:180]
                break
        hits.append({"rel_path": fp.relative_to(root).as_posix(), "slug": fp.stem, "score": score, "line": best_ln, "excerpt": best_snip})
    hits.sort(key=lambda h: (-h["score"], h["rel_path"]))
    return {"ok": True, "backend": "filesystem_scan", "query": query, "hits": hits[: max(1, int(limit))]}


def lint_kb(kb_dir: Path) -> Dict[str, Any]:
    """Karpathy LLM-Wiki lint: broken [[wikilinks]], orphan notes & cross-note numeric contradictions."""
    if not is_module_enabled("stages.knowledge"):
        return {"ok": False, "status": "module_detached", "module": "stages.knowledge", "passed": True, "notes_count": 0, "issues": [], "error": "stages.knowledge is detached"}
    root = Path(kb_dir).resolve()
    if not root.is_dir():
        return {"ok": True, "passed": True, "notes_count": 0, "issues": []}
    files = [
        fp for fp in sorted(root.rglob("*.md"))
        if fp.name.lower() != "index.md" and not any(p.startswith(".") for p in fp.relative_to(root).parts)
    ]
    slugs = {fp.stem.lower(): fp.relative_to(root).as_posix() for fp in files}
    inbound: Dict[str, int] = {k: 0 for k in slugs}
    issues: List[Dict[str, Any]] = []
    ent_nums: Dict[str, Dict[str, str]] = {}
    for fp in files:
        rel = fp.relative_to(root).as_posix()
        txt = fp.read_text(encoding="utf-8", errors="replace")
        for m in _WIKILINK_RE.finditer(txt):
            tgt = m.group(1).strip().lower()
            if tgt not in slugs:
                issues.append({"code": "kb-broken-wikilink", "severity": "review_required", "file": rel, "target": m.group(1).strip()})
            else:
                inbound[tgt] = inbound.get(tgt, 0) + 1
        for m in _NUM_ENT_RE.finditer(txt):
            ent_nums.setdefault(m.group(1).strip().lower(), {})[rel] = m.group(2).strip().lower()
    for sl, cnt in inbound.items():
        if cnt == 0 and sl != "index":
            issues.append({"code": "kb-orphan-note", "severity": "advisory", "file": slugs[sl]})
    for ent, vals in ent_nums.items():
        if len(set(vals.values())) >= 2:
            issues.append({"code": "kb-numeric-contradiction", "severity": "review_required", "entity": ent, "values": vals})
    return {"ok": True, "passed": not any(i["severity"] == "blocking" for i in issues), "notes_count": len(files), "issues": issues}


def expand_partials(text: str, kb_dir: Path, *, _seen: Optional[Set[Path]] = None, _depth: int = 0, _budget: Optional[List[int]] = None) -> Dict[str, Any]:
    """Antora-style single-source transclusion: expand {{include:partials/foo.md}} safely with depth<=8 & 2MiB budget."""
    if not is_module_enabled("stages.knowledge"):
        return {"ok": False, "status": "module_detached", "module": "stages.knowledge", "text": text or "", "included": [], "missing": [], "error": "stages.knowledge is detached"}
    if _depth > 8:
        return {"ok": False, "error": "Include depth exceeded maximum (8).", "text": text or "", "included": [], "missing": []}
    root = Path(kb_dir).resolve()
    seen = set(_seen or ())
    budget = _budget if _budget is not None else [2 * 1024 * 1024]
    included: List[str] = []
    missing: List[str] = []
    cycles: List[str] = []
    err_msg = ""

    def _sub(m: re.Match[str]) -> str:
        nonlocal err_msg
        if err_msg:
            return m.group(0)
        rel = m.group(1).strip()
        cand = (root / rel).resolve()
        if root not in cand.parents or not cand.is_file():
            missing.append(rel)
            return m.group(0)
        rel_norm = cand.relative_to(root).as_posix()
        if cand in seen:
            cycles.append(rel_norm)
            return m.group(0)
        included.append(rel_norm)
        sub_res = expand_partials(cand.read_text(encoding="utf-8", errors="replace").strip(), root, _seen=seen | {cand}, _depth=_depth + 1, _budget=budget)
        included.extend(x for x in (sub_res.get("included") or []) if x not in included)
        missing.extend(x for x in (sub_res.get("missing") or []) if x not in missing)
        cycles.extend(x for x in (sub_res.get("cycles") or []) if x not in cycles)
        if sub_res.get("error"):
            err_msg = str(sub_res["error"])
            return m.group(0)
        frag = str(sub_res["text"])
        budget[0] -= len(frag)
        if budget[0] < 0:
            err_msg = "Include expansion exceeded 2 MiB safety budget."
            return m.group(0)
        return frag

    expanded = _INCLUDE_RE.sub(_sub, text or "")
    if err_msg:
        return {"ok": False, "error": err_msg, "text": "", "included": included, "missing": missing, "cycles": cycles}
    if cycles:
        return {"ok": False, "error": f"include_cycle: {', '.join(cycles)}", "text": expanded, "included": included, "missing": missing, "cycles": cycles}
    return {"ok": not missing, "text": expanded, "included": included, "missing": missing, "cycles": cycles}


def expand_human_anchors(anchors_markdown: str, kb_dir: Path, *, store: Optional[WriteHubStore] = None) -> Dict[str, Any]:
    """Granola-style expansion: ground each sparse human bullet strictly against matching local KB excerpts."""
    bullets = [re.sub(r"^(?:[-*]|\d+[.)])\s+", "", ln.strip()) for ln in (anchors_markdown or "").splitlines() if re.match(r"^(?:[-*]|\d+[.)])\s+", ln.strip())]
    sections: List[Dict[str, Any]] = []
    unbacked = 0
    for b in bullets:
        q = query_kb(kb_dir, b, limit=2, store=store)
        hits = q.get("hits") or []
        if not hits:
            unbacked += 1
        sections.append({
            "human_anchor": b,
            "grounded": bool(hits),
            "evidence": [{"rel_path": h["rel_path"], "excerpt": h.get("excerpt", "")} for h in hits],
            "draft_block": f"- **{b}**: {hits[0].get('excerpt', '')} (`{hits[0]['rel_path']}`)" if hits else f"- **{b}**: [NEED: source evidence in local KB]",
        })
    return {
        "ok": True,
        "anchors_count": len(sections),
        "unbacked_count": unbacked,
        "sections": sections,
        "compiled_markdown": "\n".join(s["draft_block"] for s in sections),
    }


def build_closed_bundle(kb_dir: Path, rel_paths: Sequence[str]) -> Dict[str, Any]:
    """Seal a zero-web-retrieval evidence bundle with SHA-256 provenance anchors."""
    root = Path(kb_dir).resolve()
    sources: List[Dict[str, Any]] = []
    missing: List[str] = []
    parts: List[str] = []
    for rp in rel_paths:
        rps = str(rp).strip()
        if not rps:
            continue
        cand = (root / rps).resolve()
        if root not in cand.parents or not cand.is_file():
            missing.append(rps)
            continue
        raw = cand.read_text(encoding="utf-8", errors="replace")
        rel = cand.relative_to(root).as_posix()
        sources.append({"rel_path": rel, "sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16], "chars": len(raw)})
        parts.append(f"[SOURCE: {rel}]\n{raw.strip()}")
    combined = "\n\n".join(parts)
    ok = len(missing) == 0 and len(sources) > 0
    return {"ok": ok, "passed": ok, "closed_system": True, "sources_count": len(sources), "sources": sources, "missing": missing, "bundle_sha256": hashlib.sha256(combined.encode("utf-8")).hexdigest()[:16], "evidence_text": combined}


def check_docs_drift(repo_dir: Path, *, glossary_pairs: Sequence[Tuple[str, str]] = ()) -> Dict[str, Any]:
    """Detect stale backticked file paths and terminology drift across repo Markdown docs."""
    root = Path(repo_dir).resolve()
    files = [fp for fp in sorted(root.rglob("*.md")) if not any(p.startswith(".") or p in ("node_modules", "__pycache__", "dist", "build") for p in fp.relative_to(root).parts)]
    issues: List[Dict[str, Any]] = []
    hits: Dict[str, Set[str]] = {}
    for fp in files:
        rel = fp.relative_to(root).as_posix()
        txt = fp.read_text(encoding="utf-8", errors="replace")
        for idx, ln in enumerate(txt.splitlines(), start=1):
            for m in _PATH_TOK_RE.finditer(ln):
                tok = m.group(1)
                if "/" not in tok or tok.startswith(("http", "example/", "path/to/")):
                    continue
                cand = (root / tok).resolve()
                if (cand != root and root not in cand.parents) or not cand.exists():
                    issues.append({"code": "docs-stale-path", "severity": "review_required", "file": rel, "line": idx, "path": tok})
        low = txt.lower()
        for a, b in glossary_pairs:
            if a.lower() in low:
                hits.setdefault(a, set()).add(rel)
            if b.lower() in low:
                hits.setdefault(b, set()).add(rel)
    for a, b in glossary_pairs:
        if hits.get(a) and hits.get(b):
            issues.append({"code": "docs-terminology-drift", "severity": "advisory", "terms": [a, b]})
    return {"ok": True, "passed": not any(i["severity"] == "blocking" for i in issues), "docs_checked": len(files), "issues": issues}


def build_kb_graph(kb_dir: Path, *, stale_days: int = 90) -> Dict[str, Any]:
    """Build Karpathy LLM-Wiki knowledge graph: duplicate-stem-safe backlinks, hubs, orphans, stale notes & raw/."""
    if not is_module_enabled("stages.knowledge"):
        return {"ok": False, "status": "module_detached", "module": "stages.knowledge", "notes_count": 0, "hubs": [], "orphans": [], "stale_notes": [], "unlinked_raw": [], "backlinks": {}, "error": "stages.knowledge is detached"}
    root = Path(kb_dir).resolve()
    if not root.is_dir():
        return {"ok": True, "notes_count": 0, "hubs": [], "orphans": [], "stale_notes": [], "unlinked_raw": [], "backlinks": {}}
    files = [
        fp for fp in sorted(root.rglob("*.md"))
        if fp.name.lower() != "index.md" and not any(p.startswith(".") for p in fp.relative_to(root).parts)
    ]
    rels = [fp.relative_to(root).as_posix() for fp in files]
    rel_no_ext = {r[:-3].lower(): r for r in rels if r.lower().endswith(".md")}
    stem_to_rels: Dict[str, List[str]] = {}
    for fp, rel in zip(files, rels):
        stem_to_rels.setdefault(fp.stem.lower(), []).append(rel)
    backlinks: Dict[str, List[str]] = {r: [] for r in rels}
    outbound: Dict[str, List[str]] = {}
    stale: List[Dict[str, Any]] = []
    cutoff = _dt.datetime.now(_dt.timezone.utc) - _dt.timedelta(days=max(1, int(stale_days)))
    for fp, rel in zip(files, rels):
        txt = fp.read_text(encoding="utf-8", errors="replace")
        outs: List[str] = []
        for m in _WIKILINK_RE.finditer(txt):
            tgt = m.group(1).strip().lower()
            targets = [rel_no_ext[tgt]] if tgt in rel_no_ext else stem_to_rels.get(tgt, [])
            for trel in targets:
                if trel == rel:
                    continue
                outs.append(trel)
                if rel not in backlinks[trel]:
                    backlinks[trel].append(rel)
        outbound[rel] = sorted(set(outs))
        m_dt = re.search(r"(?m)^(?:updated_at|last_verified):\s*(\d{4}-\d{2}-\d{2})", txt)
        if m_dt:
            try:
                dt = _dt.datetime.strptime(m_dt.group(1), "%Y-%m-%d").replace(tzinfo=_dt.timezone.utc)
                if dt < cutoff:
                    stale.append({"file": rel, "last_date": m_dt.group(1)})
            except ValueError:
                pass
    hubs = sorted(({"file": r, "in_degree": len(b), "out_degree": len(outbound.get(r, ())), "backlinks": b} for r, b in backlinks.items()), key=lambda x: (-x["in_degree"], -x["out_degree"], x["file"]))
    orphans = [r for r, b in backlinks.items() if not b and not r.lower().endswith("index.md")]
    unlinked_raw = [r for r in orphans if r.startswith("raw/")]
    edges_count = sum(len(v) for v in backlinks.values())
    return {"ok": True, "notes_count": len(files), "edges_count": edges_count, "hubs": hubs, "orphans": orphans, "stale_notes": stale, "unlinked_raw": unlinked_raw, "backlinks": {k: v for k, v in backlinks.items() if v}}


__all__ = [
    "build_closed_bundle",
    "build_kb_graph",
    "check_docs_drift",
    "default_kb_dir",
    "expand_human_anchors",
    "expand_partials",
    "ingest_note",
    "lint_kb",
    "query_kb",
    "reindex_kb",
]
