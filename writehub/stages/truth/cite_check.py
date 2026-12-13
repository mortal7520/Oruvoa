"""3-Tier Scholarly Citation & Retraction Verifier: L0 SQLite/Retraction-Watch + L1 OpenAlex/Crossref live HTTPS."""

from __future__ import annotations

import csv
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from ...kernel.manifest import is_module_enabled
from ...kernel.store import WriteHubStore

_ENTRY_HEAD_RE = re.compile(r"@(\w+)\s*\{\s*([^,\s]+)\s*,")
_FIELD_RE = re.compile(r"(\w+)\s*=\s*(?:\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}|\"([^\"]*)\"|(\d+))")
_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")
_DOI_PFX_RE = re.compile(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", re.I)
_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")
_ALLOWED_API_HOSTS = frozenset({"api.openalex.org", "api.crossref.org"})
_MAX_RESP_BYTES = 2 * 1024 * 1024
_UA = "WriteHub/9.1 (https://github.com/mortal7520/write-hub; polite scholarly verifier)"


class _AllowlistedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        p = urllib.parse.urlparse(newurl)
        if p.scheme != "https" or (p.hostname or "").lower() not in _ALLOWED_API_HOSTS:
            raise urllib.error.HTTPError(newurl, code, "Redirect rejected by scholarly host allowlist", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def normalize_doi(raw: str) -> str:
    """Normalize DOI by stripping https://doi.org/, dx.doi.org/, or doi: prefixes."""
    s = _DOI_PFX_RE.sub("", (raw or "").strip())
    return s.rstrip(".,;:)]}>").strip().lower()


def parse_bibtex(bib_text: str) -> List[Dict[str, str]]:
    """Parse BibTeX entries via balanced-brace scanning (handles trailing comments & nested braces)."""
    src = bib_text or ""
    entries: List[Dict[str, str]] = []
    pos = 0
    while (m := _ENTRY_HEAD_RE.search(src, pos)):
        depth, i, end = 1, m.end(), len(src)
        while i < end and depth > 0:
            ch = src[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            i += 1
        if depth != 0:
            break
        body = src[m.end() : i - 1]
        fields: Dict[str, str] = {"entry_type": m.group(1).lower(), "cite_key": m.group(2).strip()}
        for fm in _FIELD_RE.finditer(body):
            k = fm.group(1).lower()
            v = next((g for g in fm.groups()[1:] if g is not None), "").strip()
            fields[k] = re.sub(r"\s+", " ", v.replace("{", "").replace("}", ""))
        entries.append(fields)
        pos = i
    return entries


def extract_dois(text: str) -> List[str]:
    """Extract unique normalized DOIs from Markdown, Typst, or BibTeX text."""
    seen: List[str] = []
    for m in _DOI_RE.finditer(text or ""):
        d = normalize_doi(m.group(1))
        if d and d not in seen:
            seen.append(d)
    return seen


def _norm_title(t: str) -> str:
    cleaned = re.sub(r"\\[A-Za-z]+\{([^{}]*)\}", r"\1", t or "")
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", cleaned.lower()).strip()


def _titles_compatible(claimed_title: str, resolved_title: str) -> bool:
    """Allow subtitle prefixes & minor punctuation/LaTeX markup differences while catching truly hijacked DOIs."""
    a = _norm_title(claimed_title)
    b = _norm_title(resolved_title)
    if not a or not b or a == b:
        return True
    if a in b or b in a:
        shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
        if len(shorter) >= 12 or len(shorter.split()) >= 2:
            return True
    ta, tb = set(a.split()), set(b.split())
    if not ta or not tb:
        return False
    inter = len(ta & tb)
    jaccard = inter / len(ta | tb)
    overlap_min = inter / min(len(ta), len(tb))
    return jaccard >= 0.55 or (overlap_min >= 0.8 and inter >= 3)


def _fetch_json_https(url: str, *, timeout_sec: float = 8.0) -> Tuple[str, Optional[Dict[str, Any]]]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in _ALLOWED_API_HOSTS:
        raise ValueError(f"Scholarly API host rejected: {url}")
    opener = urllib.request.build_opener(_AllowlistedRedirect())
    req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "application/json"})
    try:
        with opener.open(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read(_MAX_RESP_BYTES).decode("utf-8", errors="replace"))
            return ("ok", data) if isinstance(data, dict) else ("error", None)
    except urllib.error.HTTPError as exc:
        return ("not_found", None) if exc.code == 404 else ("error", None)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return ("error", None)


def load_retraction_watch_csv(csv_path: Path, store: WriteHubStore, *, limit: int = 100000) -> Dict[str, Any]:
    """Import Crossref/Retraction Watch CSV (handles ISO & M/D/YYYY dates) into SQLite for <1ms offline blocking."""
    fp = Path(csv_path)
    if not fp.is_file():
        raise FileNotFoundError(f"Retraction CSV not found: {csv_path}")
    loaded = 0
    with fp.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        for row in csv.DictReader(fh):
            if loaded >= limit:
                break
            doi = normalize_doi(row.get("OriginalPaperDOI") or row.get("doi") or "")
            if not doi or doi == "unavailable":
                continue
            title = (row.get("Title") or row.get("title") or "").strip()
            notice = normalize_doi(row.get("RetractionDOI") or "")
            ym = _YEAR_RE.search(row.get("OriginalPaperDate") or row.get("year") or "")
            yr = int(ym.group(1)) if ym else 0
            store.upsert_cached_doi(doi, title=title, year=yr, retracted=True, pulled=True, notice_doi=notice, source="retraction_watch_csv")
            loaded += 1
    return {"ok": True, "loaded": loaded, "path": str(fp)}


def _is_crossref_retracted(msg: Mapping[str, Any]) -> bool:
    for u in (msg.get("updated-by") or ()):
        if isinstance(u, Mapping) and str(u.get("type") or "").lower() in ("retraction", "withdrawal", "removal"):
            return True
    rel = msg.get("relation")
    if isinstance(rel, Mapping) and (rel.get("is-retracted-by") or rel.get("is-withdrawn-by")):
        return True
    return False


def lookup_doi_live(doi: str, *, store: Optional[WriteHubStore] = None, timeout_sec: float = 8.0) -> Tuple[str, Optional[Dict[str, Any]]]:
    """Query OpenAlex (is_retracted + is_pulled) with Crossref REST fallback (updated-by / relation.is-retracted-by)."""
    norm = normalize_doi(doi)
    if not norm:
        return ("not_found", None)
    if store is not None and (cached := store.get_cached_doi(norm)):
        return ("ok", cached)

    q_doi = urllib.parse.quote(f"https://doi.org/{norm}", safe="")
    oa_url = f"https://api.openalex.org/works/{q_doi}?select=doi,title,publication_year,is_retracted,is_pulled,pull_notice_works&include_pulled=true"
    st_oa, oa = _fetch_json_https(oa_url, timeout_sec=timeout_sec)
    if st_oa == "ok" and oa and (oa.get("title") or oa.get("is_retracted") or oa.get("is_pulled")):
        pulled_notices = oa.get("pull_notice_works") or []
        rec = {
            "doi": norm,
            "title": str(oa.get("title") or ""),
            "year": int(oa.get("publication_year") or 0),
            "retracted": bool(oa.get("is_retracted")),
            "pulled": bool(oa.get("is_pulled")),
            "notice_doi": str(pulled_notices[0]) if pulled_notices else "",
            "source": "openalex",
        }
        if store is not None:
            store.upsert_cached_doi(**rec)
        return ("ok", rec)

    cr_url = f"https://api.crossref.org/works/{urllib.parse.quote(norm, safe='')}"
    st_cr, cr = _fetch_json_https(cr_url, timeout_sec=timeout_sec)
    msg = (cr or {}).get("message") if isinstance(cr, Mapping) else None
    if st_cr == "ok" and isinstance(msg, Mapping):
        titles = msg.get("title") or []
        title = str(titles[0]) if titles else ""
        yr = 0
        for key in ("published-print", "published-online", "issued", "created"):
            parts = ((msg.get(key) or {}).get("date-parts") or [[]])[0]
            if parts and str(parts[0]).isdigit():
                yr = int(parts[0])
                break
        is_ret = _is_crossref_retracted(msg)
        rec = {"doi": norm, "title": title, "year": yr, "retracted": is_ret, "pulled": is_ret, "notice_doi": "", "source": "crossref"}
        if store is not None:
            store.upsert_cached_doi(**rec)
        return ("ok", rec)

    if st_oa == "not_found" and st_cr == "not_found":
        return ("not_found", None)
    return ("error", None)


def verify_bibliography(
    bib_text: str,
    *,
    custom_index: Optional[Sequence[Mapping[str, Any]]] = None,
    verify_live: bool = False,
    store: Optional[WriteHubStore] = None,
) -> Dict[str, Any]:
    """Verify BibTeX entries or inline DOIs against local index, SQLite retraction cache, or opt-in OpenAlex+Crossref."""
    if not is_module_enabled("stages.truth"):
        return {"ok": True, "status": "detached", "passed": True, "entries": []}

    parsed = parse_bibtex(bib_text)
    if not parsed:
        inline_dois = extract_dois(bib_text)
        if not inline_dois:
            return {"ok": False, "status": "no_entries_parsed", "passed": False, "entries_count": 0, "entries": [], "error": "No valid BibTeX entries or DOIs parsed."}
        parsed = [{"cite_key": f"doi_{i}", "doi": d, "title": "", "year": ""} for i, d in enumerate(inline_dois, 1)]

    idx = list(custom_index or ())
    by_doi = {normalize_doi(str(r.get("doi", ""))): r for r in idx if r.get("doi")}
    by_title = {_norm_title(str(r.get("title", ""))): r for r in idx if r.get("title")}

    results: List[Dict[str, Any]] = []
    live_lookups_done = 0
    _MAX_LIVE_LOOKUPS = 25
    for ent in parsed:
        ck = ent.get("cite_key", "")
        doi = normalize_doi(ent.get("doi", ""))
        title = ent.get("title", "")
        ntitle = _norm_title(title)
        year = int(ent["year"]) if ent.get("year", "").isdigit() else 0

        verdict, reason = "verified", "Matched authoritative index."
        rec: Optional[Dict[str, Any]] = None

        if doi:
            base_rec = by_doi.get(doi)
            cached = store.get_cached_doi(doi) if store is not None else None
            if base_rec is not None:
                rec = dict(base_rec)
                if cached and (cached.get("retracted") or cached.get("pulled")):
                    rec["retracted"] = bool(rec.get("retracted")) or bool(cached.get("retracted"))
                    rec["pulled"] = bool(rec.get("pulled")) or bool(cached.get("pulled"))
            elif cached is not None:
                rec = cached
            elif verify_live:
                if live_lookups_done >= _MAX_LIVE_LOOKUPS:
                    verdict, reason = "unverified_offline", f"Per-request live lookup budget ({_MAX_LIVE_LOOKUPS}) reached for DOI '{doi}'."
                else:
                    live_lookups_done += 1
                    st, live_rec = lookup_doi_live(doi, store=store)
                    if st == "ok" and live_rec is not None:
                        rec = live_rec
                    elif st == "error":
                        verdict, reason = "lookup_error", f"Transient scholarly API error for DOI '{doi}' (not marked fabricated)."
            if rec is None and verdict == "verified":
                if verify_live or custom_index is not None:
                    verdict, reason = "fabricated_doi", f"DOI '{doi}' not found in authoritative index."
                else:
                    verdict, reason = "unverified_offline", f"DOI '{doi}' not cached offline; pass verify_live=True or custom_index."
        elif ntitle:
            base_rec = by_title.get(ntitle)
            rec = dict(base_rec) if base_rec is not None else None
            if rec is None:
                if custom_index is not None:
                    verdict, reason = "ghost_paper", f"Title '{title}' not found in authoritative index."
                else:
                    verdict, reason = "unverified_offline", f"DOI-less title '{title}' cannot be verified without a DOI or custom_index."
        else:
            verdict, reason = "malformed", "Entry missing both DOI and title."

        if rec is not None:
            if bool(rec.get("retracted")):
                verdict, reason = "retracted", f"Paper '{rec.get('title')}' is marked RETRACTED."
            elif bool(rec.get("pulled")):
                verdict, reason = "pulled", f"Paper '{rec.get('title')}' is marked PULLED/WITHDRAWN."
            elif ntitle and rec.get("title") and not _titles_compatible(title, str(rec.get("title", ""))):
                verdict, reason = "hijacked_doi", f"DOI resolves to '{rec.get('title')}', not '{title}'."
            elif year and int(rec.get("year", 0)) and int(rec.get("year", 0)) != year:
                verdict, reason = "year_mismatch", f"Claimed year {year} conflicts with indexed year {rec.get('year')}."

        results.append({
            "cite_key": ck,
            "doi": doi,
            "title": title or str((rec or {}).get("title") or ""),
            "year": year or int((rec or {}).get("year") or 0),
            "source": str((rec or {}).get("source") or ("custom_index" if rec else "none")),
            "verdict": verdict,
            "reason": reason,
        })

    verified_count = sum(1 for r in results if r["verdict"] == "verified")
    unverified_count = sum(1 for r in results if r["verdict"] == "unverified_offline")
    conflict_count = sum(1 for r in results if r["verdict"] not in ("verified", "unverified_offline"))
    no_known_conflicts = conflict_count == 0
    all_verified = len(results) > 0 and verified_count == len(results)
    if not no_known_conflicts:
        verification_status = "failed"
    elif all_verified:
        verification_status = "verified"
    else:
        verification_status = "unverified_offline"
    return {
        "ok": True,
        "status": "ok",
        "verify_live": bool(verify_live),
        "passed": no_known_conflicts,
        "no_known_conflicts": no_known_conflicts,
        "all_verified": all_verified,
        "verification_status": verification_status,
        "entries_count": len(results),
        "verified_count": verified_count,
        "unverified_count": unverified_count,
        "conflict_count": conflict_count,
        "entries": results,
    }


__all__ = ["extract_dois", "load_retraction_watch_csv", "lookup_doi_live", "normalize_doi", "parse_bibtex", "verify_bibliography"]
