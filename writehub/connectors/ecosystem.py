"""Optional sibling host ecosystem bridge: WebSearchCrawl, CollabHub (:5290), AnchorWheel, Ego-Lite, CuaDriver, Gmail, cf & NotebookLM."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ..kernel.manifest import get_slot_provider, is_module_enabled, load_local_resources, resolve_home_dir
from .registry import find_binary, run_subprocess

_SIBLING_BINS: Mapping[str, tuple[str, str]] = {
    "web_search_crawl": ("wsc", "Public search, 59-platform recon & URL reader"),
    "collab_hub": ("collab-hub", "Multi-agent orchestration & cross-family blind review (:5290)"),
    "ego_lite": ("ego-browser", "Logged-in parallel browser automation"),
    "cua_driver": ("cua-driver", "Native Windows desktop UIA automation"),
    "gmail_cli": ("gmail", "Human-gated Gmail draft creator"),
    "cloudflare_cli": ("cf", "Cloudflare Pages / Workers deployment CLI"),
    "notebooklm_cli": ("notebooklm", "NotebookLM source pack ingestion"),
}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        raise urllib.error.HTTPError(newurl, code, "Redirects blocked by loopback guard", headers, fp)


def _validate_loopback(url: str) -> str:
    p = urllib.parse.urlparse(url)
    host = (p.hostname or "").lower()
    if p.scheme != "http" or host not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("Ecosystem HTTP endpoint must be loopback http:// only.")
    if p.username or p.password or p.query or p.fragment or p.path not in ("", "/"):
        raise ValueError("Ecosystem loopback URL must not contain credentials, path, query, or fragment.")
    return f"http://{p.netloc}"


def _is_non_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    eff = getattr(ip, "ipv4_mapped", None) or ip
    return (not eff.is_global) or eff.is_private or eff.is_loopback or eff.is_link_local or eff.is_reserved or eff.is_multicast or eff.is_unspecified


def _validate_public_http_url(url: str) -> str:
    u = (url or "").strip()
    if not re.match(r"^https?://", u, re.I) or any(ch.isspace() for ch in u):
        raise ValueError("URL must be http(s):// without whitespace.")
    p = urllib.parse.urlparse(u)
    host = (p.hostname or "").lower().strip(".")
    if not host or host in ("localhost",) or host.endswith((".local", ".localhost", ".internal")):
        raise ValueError("Loopback/local URLs are rejected by SSRF guard.")
    try:
        ip = ipaddress.ip_address(host)
        if _is_non_public_ip(ip):
            raise ValueError("Private/CGNAT/loopback IP URLs are rejected by SSRF guard.")
    except ValueError as exc:
        if "SSRF" in str(exc):
            raise
        try:
            infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        except OSError as dns_exc:
            raise ValueError(f"Unresolvable host rejected by SSRF guard: {host}") from dns_exc
        if not infos:
            raise ValueError(f"Host resolved to no addresses (SSRF guard): {host}")
        for info in infos:
            rip = ipaddress.ip_address(info[4][0])
            if _is_non_public_ip(rip):
                raise ValueError(f"Host '{host}' resolved to non-public/CGNAT/loopback IP (rejected by SSRF guard).")
    return u


def probe_ecosystem(*, check_live_http: bool = False) -> Dict[str, Any]:
    """Probe availability of all local sibling host capabilities without exposing secrets."""
    if not is_module_enabled("connectors.ecosystem"):
        return {"ok": True, "status": "detached", "siblings": {}}

    hints = load_local_resources()
    out: Dict[str, Any] = {}
    for slot, (bin_name, role) in _SIBLING_BINS.items():
        prov = get_slot_provider(slot)
        if prov == "disabled":
            out[slot] = {"status": "detached", "provider": "disabled", "available": False, "role": role}
            continue
        exe = find_binary(bin_name)
        out[slot] = {"status": "ready" if exe else "unavailable", "provider": prov, "binary": bin_name, "available": bool(exe), "role": role}

    # AnchorWheel sidebar edits directory probe (local file-based, zero network)
    aw_prov = get_slot_provider("anchor_wheel")
    aw_paths = _discover_anchor_wheel_files()
    out["anchor_wheel"] = {
        "status": "detached" if aw_prov == "disabled" else ("ready" if aw_paths else "unavailable"),
        "provider": aw_prov,
        "available": bool(aw_paths) and aw_prov != "disabled",
        "files_found": len(aw_paths),
        "role": "User-authored sidebar document edits & unified diffs",
    }

    if check_live_http and get_slot_provider("collab_hub") != "disabled":
        ch_url = str(os.environ.get("WRITEHUB_COLLAB_HUB_URL") or hints.get("collab_hub_url") or "http://127.0.0.1:5290").strip()
        out["collab_hub"]["live_http"] = False
        try:
            base = _validate_loopback(ch_url)
            opener = urllib.request.build_opener(_NoRedirect())
            for hpath in ("/api/health", "/health"):
                try:
                    with opener.open(f"{base}{hpath}", timeout=1.0) as resp:
                        data = json.loads(resp.read(65536).decode("utf-8", errors="replace"))
                        out["collab_hub"]["live_http"] = True
                        out["collab_hub"]["live_version"] = str(data.get("version") or "")
                        out["collab_hub"]["status"] = "ready"
                        out["collab_hub"]["available"] = True
                        break
                except urllib.error.HTTPError as exc:
                    if exc.code == 404:
                        continue
                    break
                except (urllib.error.URLError, TimeoutError, OSError, ValueError):
                    break
        except ValueError:
            pass

    ready_count = sum(1 for v in out.values() if v.get("available"))
    return {"ok": True, "status": "ok", "ready_count": ready_count, "total": len(out), "siblings": out}


def search_web_wsc(query: str, *, limit: int = 6, timeout_sec: float = 25.0) -> Dict[str, Any]:
    """Run live web/exemplar reconnaissance via local WebSearchCrawl (`wsc` / `agent-reach`)."""
    if not is_module_enabled("connectors.ecosystem") or get_slot_provider("web_search_crawl") == "disabled":
        return {"ok": False, "status": "detached", "results": []}
    q = (query or "").strip()
    if not q:
        raise ValueError("Search query must not be empty.")
    if q.startswith("-"):
        q = " " + q
    lim = max(1, int(limit))
    for bin_name, argv_fn in (
        ("wsc", lambda exe: [exe, "search", q]),
        ("agent-reach", lambda exe: [exe, "search", q, "--limit", str(lim)]),
    ):
        exe = find_binary(bin_name)
        if not exe:
            continue
        res = run_subprocess(argv_fn(exe), timeout_sec=timeout_sec)
        raw = (res.get("stdout") or "").strip()
        if res["status"] == "ok" and raw:
            items = _parse_search_output(raw)
            return {"ok": True, "status": "ok", "engine": bin_name, "query": q, "results": items[:lim], "raw_chars": len(raw)}
    return {"ok": False, "status": "unavailable", "engine": "none", "query": q, "results": [], "error": "Neither wsc nor agent-reach CLI succeeded."}


def _parse_search_output(raw: str) -> List[Dict[str, str]]:
    try:
        parsed = json.loads(raw)
        arr = parsed.get("results") or parsed.get("data") or (parsed if isinstance(parsed, list) else [])
        out: List[Dict[str, str]] = []
        for it in arr:
            if isinstance(it, Mapping):
                out.append({
                    "title": str(it.get("title") or it.get("name") or ""),
                    "url": str(it.get("url") or it.get("link") or ""),
                    "snippet": str(it.get("snippet") or it.get("description") or it.get("content") or ""),
                })
        if out:
            return out
    except ValueError:
        pass
    # Plaintext / Markdown fallback parser
    out = []
    for m in re.finditer(r"\[([^\]]{3,160})\]\((https?://[^\s)]+)\)", raw):
        out.append({"title": m.group(1).strip(), "url": m.group(2).strip(), "snippet": ""})
    if not out:
        for ln in raw.splitlines():
            u = re.search(r"https?://\S+", ln)
            if u:
                out.append({"title": ln.replace(u.group(0), "").strip(" -*:")[:140], "url": u.group(0).rstrip(").,;"), "snippet": ""})
    return out


def _wsc_read_result(request_url: str, raw: str) -> Optional[Dict[str, Any]]:
    """Consume the WSC page contract; a digest checks bytes, not the truth of a claim."""
    try:
        page = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(page, dict):
        return None
    markdown = page.get("markdown")
    status = page.get("status")
    if (
        not isinstance(markdown, str) or not markdown.strip()
        or type(status) is not int or not 200 <= status < 400 or page.get("error")
    ):
        return None
    result: Dict[str, Any] = {"ok": True, "status": "ok", "engine": "wsc", "url": request_url,
                              "text": markdown, "evidence_status": "unavailable"}
    evidence = page.get("evidence")
    if evidence is None:
        return result
    result["evidence_status"] = "invalid"
    if not isinstance(evidence, dict) or type(evidence.get("schema_version")) is not int or evidence["schema_version"] != 1:
        return result
    source_url, engine = page.get("url"), page.get("engine")
    if (
        not isinstance(source_url, str) or any(c.isspace() for c in source_url)
        or not isinstance(engine, str) or not engine
    ):
        return result
    try:
        source = urllib.parse.urlsplit(source_url)
        if source.scheme not in ("http", "https") or not source.hostname or source.username is not None or source.password is not None:
            return result
    except ValueError:
        return result
    # The URL is provenance only; never fetch the URL supplied in the response here.
    archive = page.get("body_sha") or None
    if archive is not None and not isinstance(archive, str):
        return result
    if (
        evidence.get("url") != source_url or evidence.get("engine") != engine
        or evidence.get("status") != status or evidence.get("body_sha") != archive
    ):
        return result
    try:
        digest = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
    except UnicodeEncodeError:
        return result
    if evidence.get("markdown_sha256") != digest:
        result["evidence_status"] = "digest_mismatch"
        return result
    result["evidence_status"] = "digest_verified"
    result["evidence"] = {"schema_version": 1, "url": source_url, "status": status,
                          "engine": engine, "body_sha": archive, "markdown_sha256": digest}
    return result


def fetch_url_wsc(url: str, *, timeout_sec: float = 25.0) -> Dict[str, Any]:
    """Fetch Markdown and, when supported, verify its WebSearchCrawl provenance envelope."""
    if not is_module_enabled("connectors.ecosystem") or get_slot_provider("web_search_crawl") == "disabled":
        return {"ok": False, "status": "detached", "text": "", "evidence_status": "unavailable"}
    u = _validate_public_http_url(url)
    exe = find_binary("wsc")
    legacy_wsc = False
    if exe:
        res = run_subprocess([exe, "read", u, "--json"], timeout_sec=timeout_sec)
        if res["status"] == "ok":
            structured = _wsc_read_result(u, res.get("stdout") or "")
            if structured is not None:
                return structured
        else:
            err = str(res.get("stderr") or "").lower()
            legacy_wsc = "--json" in err and any(
                label in err for label in ("unrecognized arguments", "unknown flag", "unknown option")
            )
    fallbacks = [("crawl", ["fetch", u, "--format", "markdown"])]
    if legacy_wsc:
        fallbacks.insert(0, ("wsc", ["read", u]))
    for bin_name, args in fallbacks:
        exe = find_binary(bin_name)
        if not exe:
            continue
        res = run_subprocess([exe, *args], timeout_sec=timeout_sec)
        if res["status"] == "ok" and res["stdout"].strip():
            return {"ok": True, "status": "ok", "engine": bin_name, "url": u,
                    "text": res["stdout"].strip(), "evidence_status": "unavailable"}
    return {"ok": False, "status": "unavailable", "engine": "none", "url": u,
            "text": "", "evidence_status": "unavailable"}


def request_collab_status(*, server_url: str = "", timeout_sec: float = 1.0) -> Dict[str, Any]:
    """Query local CollabHub (:5290) health & status over loopback HTTP."""
    if not is_module_enabled("connectors.ecosystem") or get_slot_provider("collab_hub") == "disabled":
        return {"ok": False, "status": "detached"}
    hints = load_local_resources()
    raw_url = (server_url or os.environ.get("WRITEHUB_COLLAB_HUB_URL") or str(hints.get("collab_hub_url") or "http://127.0.0.1:5290")).strip()
    try:
        base = _validate_loopback(raw_url)
    except ValueError as exc:
        return {"ok": False, "status": "error", "error": str(exc)}
    opener = urllib.request.build_opener(_NoRedirect())
    last_err = ""
    for hpath in ("/api/health", "/health"):
        try:
            with opener.open(f"{base}{hpath}", timeout=timeout_sec) as resp:
                data = json.loads(resp.read(131072).decode("utf-8", errors="replace"))
                return {"ok": True, "status": "ok", "endpoint": f"{base}{hpath}", "health": data}
        except urllib.error.HTTPError as exc:
            last_err = str(exc)
            if exc.code == 404:
                continue
            break
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            last_err = str(exc)
            break
    return {"ok": False, "status": "unavailable", "endpoint": base, "error": last_err}


def _discover_anchor_wheel_files(extra_paths: Sequence[Path] = ()) -> List[Path]:
    hints = load_local_resources()
    cands: List[Path] = [Path(p) for p in extra_paths if p]
    env_p = os.environ.get("WRITEHUB_ANCHOR_WHEEL_PATH", "").strip()
    if env_p:
        cands.append(Path(env_p))
    if hints.get("anchor_wheel_path"):
        cands.append(Path(str(hints["anchor_wheel_path"])))
    home = resolve_home_dir()
    user_home = Path.home()
    cands.extend([
        home / "local" / "RECENT_USER_EDITS.md",
        home / "local" / "anchor-wheel" / "RECENT_USER_EDITS.md",
        user_home / ".gemini" / "antigravity" / "sidecar_data" / "agy-anchor-wheel" / "anchor_wheel" / "data" / "edit_history" / "RECENT_USER_EDITS.md",
        user_home / ".gemini" / "config" / "plugins" / "agy-anchor-wheel" / "data" / "edit_history" / "RECENT_USER_EDITS.md",
    ])
    found: List[Path] = []
    for p in cands:
        if p.is_file() and p not in found:
            found.append(p)
        elif p.is_dir():
            for fp in sorted(p.glob("*.md")):
                if fp not in found:
                    found.append(fp)
    return found


def read_anchor_wheel_edits(extra_paths: Sequence[Path] = ()) -> Dict[str, Any]:
    """Read unified diff hunks saved by AnchorWheel (`RECENT_USER_EDITS.md`) for CIPHER preference evolution."""
    if not is_module_enabled("connectors.ecosystem") or get_slot_provider("anchor_wheel") == "disabled":
        return {"ok": True, "status": "detached", "files": [], "edit_pairs": []}
    files = _discover_anchor_wheel_files(extra_paths)
    pairs: List[Dict[str, str]] = []
    for fp in files:
        try:
            raw = fp.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        cur_minus: List[str] = []
        cur_plus: List[str] = []

        def _flush() -> None:
            if cur_minus and cur_plus:
                before = " ".join(cur_minus).strip()
                after = " ".join(cur_plus).strip()
                if before and after and before != after:
                    pairs.append({"file": fp.name, "before": before, "after": after})
            cur_minus.clear()
            cur_plus.clear()

        for ln in raw.splitlines():
            if ln.startswith("---") or ln.startswith("+++"):
                _flush()
            elif ln.startswith("-") and not ln.startswith("---"):
                if cur_plus:
                    _flush()
                cur_minus.append(ln[1:].strip())
            elif ln.startswith("+") and not ln.startswith("+++"):
                cur_plus.append(ln[1:].strip())
            else:
                _flush()
        _flush()
    return {"ok": True, "status": "ok" if files else "empty", "files": [str(f) for f in files], "edit_pairs": pairs}


def run_local_cli_gated(
    slot_name: str,
    bin_name: str,
    args: Sequence[str],
    *,
    confirm: bool = False,
    stdin_text: Optional[str] = None,
    timeout_sec: float = 30.0,
) -> Dict[str, Any]:
    """Human-gated executor for sibling host CLIs (gmail, cf, notebooklm, ego-browser, cua-driver)."""
    if not is_module_enabled("connectors.ecosystem") or get_slot_provider(slot_name) == "disabled":
        return {"ok": False, "status": "detached", "slot": slot_name, "executed": False, "cmd_hint": [bin_name, *args]}
    exe = find_binary(bin_name)
    cmd = [exe or bin_name, *[str(a) for a in args]]
    if not confirm:
        return {"ok": True, "status": "confirmation_required", "slot": slot_name, "available": bool(exe), "executed": False, "cmd_hint": cmd}
    if not exe:
        return {"ok": False, "status": "unavailable", "slot": slot_name, "available": False, "executed": False, "cmd_hint": cmd, "error": f"{bin_name} not installed"}
    res = run_subprocess(cmd, stdin_text=stdin_text, timeout_sec=timeout_sec)
    return {
        "ok": res["status"] == "ok",
        "status": res["status"],
        "slot": slot_name,
        "available": True,
        "executed": res["status"] == "ok",
        "cmd_hint": cmd,
        "output": (res["stdout"] or res["stderr"]).strip(),
    }


__all__ = [
    "fetch_url_wsc",
    "probe_ecosystem",
    "read_anchor_wheel_edits",
    "request_collab_status",
    "run_local_cli_gated",
    "search_web_wsc",
]
