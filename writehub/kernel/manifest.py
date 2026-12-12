"""Declarative v9 modules.json registry: 4-state contracts, UsedBy blast radius, out-of-tree receipts & hash-chained changelog."""

from __future__ import annotations

import contextlib
import datetime as _dt
import hashlib
import importlib
import json
import os
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Set, Tuple

from .. import __version__

_MANIFEST_CACHE: Dict[str, Tuple[int, int, Dict[str, Any]]] = {}
_CHANGELOG_LOCK = threading.Lock()

# Backward-compatible module ID aliases so existing WRITEHUB_DISABLE_MODULES / scripts never break.
LEGACY_MODULE_ALIASES: Dict[str, str] = {
    "core.manifest": "kernel",
    "core.doc": "kernel",
    "core.store": "kernel.store",
    "core.sanitize": "kernel",
    "core.arch_audit": "kernel",
    "core.profiles": "kernel",
    "engines.registry": "connectors.lint_oss",
    "engines.lint_oss": "connectors.lint_oss",
    "engines.convert_oss": "connectors.convert_oss",
    "engines.publish_oss": "connectors.publish_oss",
    "engines.media_gpu": "connectors.local_gpu",
    "engines.capture_oss": "stages.intake",
    "engines.kb": "stages.knowledge",
    "engines.draftbox": "stages.publish",
    "craft.fact_verify": "stages.truth",
    "craft.cite_check": "stages.truth",
    "craft.cn_lint": "stages.craft",
    "craft.cn_polish": "stages.craft",
    "craft.voice_span": "stages.craft",
    "craft.editorial": "stages.craft",
    "craft.narrative": "stages.longform",
    "craft.redline_docx": "stages.publish",
    "craft.epub3": "stages.publish",
    "craft.derive_views": "stages.publish",
    "app.service": "surfaces",
    "app.cli": "surfaces",
    "app.http_server": "surfaces",
    "app.mcp_server": "surfaces",
    "app.hooks": "surfaces",
}


def canonical_module_id(module_id: str) -> str:
    raw = str(module_id or "").strip()
    if raw in LEGACY_MODULE_ALIASES:
        return LEGACY_MODULE_ALIASES[raw]
    # Map sub-module IDs like "stages.craft.editorial" -> "stages.craft"
    parts = raw.split(".")
    if len(parts) >= 3 and parts[0] == "stages":
        return f"stages.{parts[1]}"
    return raw


def repo_root() -> Path:
    """Resolve repo root (or bundled wheel asset root if installed via pip)."""
    here = Path(__file__).resolve().parents[2]
    if (here / "modules.json").is_file():
        return here
    bundled = Path(__file__).resolve().parents[1] / "_bundled"
    if (bundled / "modules.json").is_file():
        return bundled
    return here


def asset_path(*parts: str) -> Path:
    """Locate repo-root runtime asset (modules.json, packs/, public/, docs/) across dev and wheel installs."""
    root = repo_root()
    cand = root.joinpath(*parts)
    if cand.exists():
        return cand
    bundled = Path(__file__).resolve().parents[1] / "_bundled"
    bcand = bundled.joinpath(*parts)
    return bcand if bcand.exists() else cand


def resolve_home_dir() -> Path:
    """Resolve machine-local runtime directory (never inside public git)."""
    env = os.environ.get("WRITEHUB_HOME", "").strip()
    if env:
        return Path(env)
    return Path.home() / ".writehub"


def resolve_data_dir() -> Path:
    env = os.environ.get("WRITEHUB_DATA_DIR", "").strip()
    if env:
        return Path(env)
    return resolve_home_dir() / "data"


def resolve_status_dir() -> Path:
    return resolve_data_dir() / "status"


def load_local_resources() -> Dict[str, Any]:
    """Load machine-local untracked resources.json hints (extra_bin_dirs, default_kb_dir, vale_config)."""
    fp = resolve_home_dir() / "local" / "resources.json"
    if not fp.is_file():
        return {}
    try:
        raw = json.loads(fp.read_text(encoding="utf-8-sig"))
        return dict(raw) if isinstance(raw, Mapping) else {}
    except (OSError, ValueError):
        return {}


def load_overlay() -> Dict[str, Any]:
    """Load optional machine-local overlay from WRITEHUB_OVERLAY_PATH or local/config.json active_overlays."""
    if os.environ.get("WRITEHUB_DISABLE_OVERLAY", "").strip().lower() in ("1", "true", "yes"):
        return {}
    ov = os.environ.get("WRITEHUB_OVERLAY_PATH", "").strip()
    paths: List[Path] = []
    if ov:
        paths.append(Path(ov))
    else:
        cfg_p = resolve_home_dir() / "local" / "config.json"
        if cfg_p.is_file():
            try:
                cfg = json.loads(cfg_p.read_text(encoding="utf-8-sig"))
                if isinstance(cfg, Mapping):
                    for item in (cfg.get("active_overlays") or ()):
                        s = str(item).strip()
                        if s:
                            cand = Path(s)
                            paths.append(cand if cand.is_absolute() else (cfg_p.parent / cand))
            except (OSError, ValueError):
                pass
    merged: Dict[str, Any] = {}
    for fp in paths:
        if not fp.is_file():
            continue
        try:
            raw = json.loads(fp.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(raw, Mapping):
            continue
        for k, v in raw.items():
            if k == "blacklist_rules":
                if isinstance(v, list):
                    existing = merged.get("blacklist_rules")
                    merged["blacklist_rules"] = (list(existing) if isinstance(existing, list) else []) + list(v)
            elif k == "domain_overrides" and isinstance(v, Mapping):
                doms = dict(merged.get("domain_overrides") or {}) if isinstance(merged.get("domain_overrides"), Mapping) else {}
                for dk, dv in v.items():
                    if isinstance(dv, Mapping) and isinstance(doms.get(dk), Mapping):
                        comb = dict(doms[dk])
                        for fk, fv in dv.items():
                            if fk == "forbidden_terms" and isinstance(fv, list):
                                prev_ft = list(comb.get("forbidden_terms") or ()) if isinstance(comb.get("forbidden_terms"), list) else []
                                comb["forbidden_terms"] = list(dict.fromkeys(prev_ft + list(fv)))
                            else:
                                comb[fk] = fv
                        doms[dk] = comb
                    else:
                        doms[dk] = dict(dv) if isinstance(dv, Mapping) else dv
                merged["domain_overrides"] = doms
            else:
                merged[k] = v
    return merged


def load_manifest() -> Dict[str, Any]:
    """Read immutable declarative modules.json with mtime/size cache (never mutates tracked file)."""
    fp = asset_path("modules.json")
    st = fp.stat()
    key = str(fp)
    hit = _MANIFEST_CACHE.get(key)
    if hit is not None and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return hit[2]
    data = json.loads(fp.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        raise ValueError("modules.json must contain a JSON object.")
    _MANIFEST_CACHE[key] = (st.st_mtime_ns, st.st_size, data)
    return data


def derive_slot_used_by(manifest: Optional[Mapping[str, Any]] = None) -> Dict[str, List[str]]:
    """Reverse-derive each capability slot's blast radius (UsedBy) from module depends_on_slots."""
    man = manifest if manifest is not None else load_manifest()
    used_by: Dict[str, List[str]] = {str(s): [] for s in (man.get("slots") or {})}
    for mid, meta in (man.get("modules") or {}).items():
        if not isinstance(meta, Mapping):
            continue
        deps = meta.get("depends_on_slots") or meta.get("slots") or ()
        for s in deps:
            sn = str(s)
            used_by.setdefault(sn, [])
            if str(mid) not in used_by[sn]:
                used_by[sn].append(str(mid))
    return {k: sorted(v) for k, v in sorted(used_by.items())}


def _override_path() -> Path:
    return resolve_home_dir() / "local" / "modules-override.json"


def load_local_overrides() -> Dict[str, Any]:
    """Load out-of-tree enable/disable/swap overrides so tracked modules.json stays clean."""
    fp = _override_path()
    if not fp.is_file():
        return {"generation": 0, "disabled_modules": [], "slot_overrides": {}}
    try:
        raw = json.loads(fp.read_text(encoding="utf-8-sig"))
        if isinstance(raw, Mapping):
            return {
                "generation": int(raw.get("generation") or 0),
                "disabled_modules": [canonical_module_id(str(x)) for x in (raw.get("disabled_modules") or ())],
                "slot_overrides": {str(k): str(v) for k, v in (raw.get("slot_overrides") or {}).items()},
            }
    except (OSError, ValueError):
        pass
    return {"generation": 0, "disabled_modules": [], "slot_overrides": {}}


@contextlib.contextmanager
def _override_write_lock(*, timeout_sec: float = 10.0) -> Iterator[None]:
    """Cross-thread and cross-process exclusive lock covering override read-modify-write & changelog append."""
    import time

    fp = _override_path()
    fp.parent.mkdir(parents=True, exist_ok=True)
    lock_fp = fp.parent / ".modules-overrides.lock"
    with _CHANGELOG_LOCK:
        fh = lock_fp.open("a+b")
        locked = False
        deadline = time.monotonic() + max(0.5, float(timeout_sec))
        try:
            while True:
                try:
                    if os.name == "nt":
                        import msvcrt
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"Timed out acquiring override write lock: {lock_fp}")
                    time.sleep(0.02)
            yield
        finally:
            if locked:
                try:
                    if os.name == "nt":
                        import msvcrt
                        fh.seek(0)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
            fh.close()


def _save_local_overrides(data: Mapping[str, Any]) -> Path:
    fp = _override_path()
    fp.parent.mkdir(parents=True, exist_ok=True)
    tmp = fp.parent / f"{fp.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, fp)
    return fp


def _append_changelog(action: str, target: str, detail: Mapping[str, Any]) -> Optional[Path]:
    """Append a hash-chained record to WRITEHUB_HOME/data/status/modules-changelog.jsonl (caller holds _override_write_lock)."""
    try:
        sdir = resolve_status_dir()
        sdir.mkdir(parents=True, exist_ok=True)
        log_fp = sdir / "modules-changelog.jsonl"
        with log_fp.open("a+", encoding="utf-8", newline="\n") as fh:
            fh.seek(0)
            lines = [ln for ln in fh.read().splitlines() if ln.strip()]
            prev_hash = "0" * 64
            if lines:
                try:
                    prev_hash = str(json.loads(lines[-1]).get("entry_hash") or prev_hash)
                except ValueError:
                    pass
            now_iso = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            body = {
                "timestamp": now_iso,
                "action": action,
                "target": target,
                "detail": dict(detail),
                "prev_hash": prev_hash,
            }
            payload = json.dumps(body, ensure_ascii=False, sort_keys=True)
            body["entry_hash"] = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            fh.seek(0, os.SEEK_END)
            fh.write(json.dumps(body, ensure_ascii=False) + "\n")
            fh.flush()
        return log_fp
    except OSError:
        return None


def disabled_modules() -> Set[str]:
    """Compute effective disabled module IDs (canonical) from manifest + local override + env var."""
    man = load_manifest()
    out: Set[str] = set()
    for mid, meta in (man.get("modules") or {}).items():
        if isinstance(meta, Mapping) and not meta.get("enabled", True) and not meta.get("required", False):
            out.add(canonical_module_id(str(mid)))
    for mid in load_local_overrides().get("disabled_modules", ()):
        out.add(canonical_module_id(str(mid)))
    env = os.environ.get("WRITEHUB_DISABLE_MODULES", "")
    for tok in env.split(","):
        t = tok.strip()
        if t:
            out.add(canonical_module_id(t))
    for mid, meta in (man.get("modules") or {}).items():
        if isinstance(meta, Mapping) and meta.get("required", False):
            out.discard(canonical_module_id(str(mid)))
    return out


def is_module_enabled(module_id: str) -> bool:
    return canonical_module_id(module_id) not in disabled_modules()


def resolve_slot_state(slot_name: str) -> Dict[str, Any]:
    """Resolve and validate a capability slot against its declared provider enum (env > override > default)."""
    man = load_manifest()
    slots = man.get("slots") or {}
    meta = slots.get(slot_name)
    if not isinstance(meta, Mapping):
        return {"slot": slot_name, "provider": "disabled", "raw_provider": "disabled", "source": "undeclared", "valid": False, "allowed": [], "error": f"Unknown slot '{slot_name}'"}
    allowed = [str(p) for p in (meta.get("providers") or ())]
    default = str(meta.get("default") or "disabled")
    env_key = str(meta.get("env_override") or f"WRITEHUB_SLOT_{slot_name.upper()}")
    env_val = os.environ.get(env_key, "").strip()
    if env_val:
        raw_val, src = env_val, f"env:{env_key}"
    else:
        ov = load_local_overrides().get("slot_overrides", {})
        if slot_name in ov and ov[slot_name]:
            raw_val, src = str(ov[slot_name]), "local_override"
        else:
            raw_val, src = default, "default"
    valid = (not allowed) or (raw_val in allowed)
    err = "" if valid else f"Invalid provider '{raw_val}' ({src}) for slot '{slot_name}'; allowed: {allowed}"
    return {
        "slot": slot_name,
        "provider": raw_val if valid else default,
        "raw_provider": raw_val,
        "source": src,
        "valid": valid,
        "allowed": allowed,
        "error": err,
    }


def get_slot_provider(slot_name: str) -> str:
    """Resolve active validated provider for a capability slot (env > local override > manifest default)."""
    return str(resolve_slot_state(slot_name)["provider"])


def set_module_state(module_id: str, *, enabled: bool, expected_generation: Optional[int] = None) -> Dict[str, Any]:
    """Enable or disable a non-required module in out-of-tree local override with exclusive lock & generation check."""
    cid = canonical_module_id(module_id)
    man = load_manifest()
    mods = man.get("modules") or {}
    if cid not in mods:
        raise KeyError(f"Unknown module '{module_id}'.")
    if not enabled and mods[cid].get("required", False):
        raise ValueError(f"Module '{cid}' is required and cannot be detached.")
    with _override_write_lock():
        ov = load_local_overrides()
        cur_gen = int(ov.get("generation") or 0)
        if expected_generation is not None and cur_gen != int(expected_generation):
            raise ValueError(f"Override generation conflict: expected {expected_generation}, found {cur_gen}.")
        dis = set(ov["disabled_modules"])
        if enabled:
            dis.discard(cid)
        else:
            dis.add(cid)
        ov["disabled_modules"] = sorted(dis)
        ov["generation"] = cur_gen + 1
        fp = _save_local_overrides(ov)
        log_fp = _append_changelog("enable" if enabled else "disable", cid, {"enabled": enabled, "generation": ov["generation"]})
    return {
        "ok": True,
        "module": cid,
        "enabled": enabled,
        "override_generation": ov["generation"],
        "override_file": str(fp),
        "changelog_file": str(log_fp) if log_fp else "",
    }


def swap_slot_provider(slot_name: str, provider: str, *, expected_generation: Optional[int] = None) -> Dict[str, Any]:
    """Swap an external capability slot provider in out-of-tree local override with exclusive lock & generation check."""
    man = load_manifest()
    slots = man.get("slots") or {}
    if slot_name not in slots:
        raise KeyError(f"Unknown capability slot '{slot_name}'.")
    allowed = list(slots[slot_name].get("providers") or ())
    if provider not in allowed:
        raise ValueError(f"Provider '{provider}' not in allowed providers for '{slot_name}': {allowed}")
    with _override_write_lock():
        ov = load_local_overrides()
        cur_gen = int(ov.get("generation") or 0)
        if expected_generation is not None and cur_gen != int(expected_generation):
            raise ValueError(f"Override generation conflict: expected {expected_generation}, found {cur_gen}.")
        prev = ov["slot_overrides"].get(slot_name, slots[slot_name].get("default", ""))
        ov["slot_overrides"][slot_name] = provider
        ov["generation"] = cur_gen + 1
        fp = _save_local_overrides(ov)
        used_by = derive_slot_used_by(man).get(slot_name, [])
        log_fp = _append_changelog("swap", slot_name, {"from": prev, "to": provider, "used_by": used_by, "generation": ov["generation"]})
    return {
        "ok": True,
        "slot": slot_name,
        "provider": provider,
        "override_generation": ov["generation"],
        "used_by": used_by,
        "override_file": str(fp),
        "changelog_file": str(log_fp) if log_fp else "",
    }


@contextlib.contextmanager
def temporary_disabled_modules(module_ids: Sequence[str]) -> Iterator[None]:
    """Temporarily detach modules via env override for chaos/fallback testing."""
    key = "WRITEHUB_DISABLE_MODULES"
    prev = os.environ.get(key)
    cur = [canonical_module_id(x.strip()) for x in (prev or "").split(",") if x.strip()]
    merged = sorted(set(cur) | {canonical_module_id(str(m).strip()) for m in module_ids if str(m).strip()})
    os.environ[key] = ",".join(merged)
    try:
        yield
    finally:
        if prev is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = prev


def _path_exists(root: Path, rel: str) -> bool:
    if not rel:
        return False
    if (root / rel).exists():
        return True
    if rel.startswith("writehub/"):
        alt = Path(__file__).resolve().parents[1] / rel.removeprefix("writehub/")
        if alt.exists():
            return True
    bundled = Path(__file__).resolve().parents[1] / "_bundled" / rel
    return bundled.exists()


def verify_modules(*, emit_receipt: bool = True) -> Dict[str, Any]:
    """Verify 4-state contracts (READY/DETACHED/DEGRADED/MISSING_CONTRACT), derive UsedBy & emit out-of-tree receipt."""
    man = load_manifest()
    mods = man.get("modules") or {}
    dis = disabled_modules()
    root = repo_root()
    used_by = derive_slot_used_by(man)
    results: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []
    raw_bytes = asset_path("modules.json").read_bytes()
    spec_sha = hashlib.sha256(raw_bytes).hexdigest()[:16]
    generation = int(man.get("generation") or 1)

    for mid, meta in mods.items():
        if mid in dis:
            results.append({
                "id": mid,
                "layer": meta.get("layer", ""),
                "stage": meta.get("stage", ""),
                "status": "DETACHED",
                "fallback": meta.get("fallback", ""),
            })
            continue
        req_paths = list(meta.get("required_paths") or ([meta.get("path")] if meta.get("path") else []))
        missing = [p for p in req_paths if not _path_exists(root, str(p))]
        if missing:
            errors.append({"id": mid, "error": f"Missing contract path(s): {', '.join(missing)}"})
            results.append({
                "id": mid,
                "layer": meta.get("layer", ""),
                "stage": meta.get("stage", ""),
                "status": "MISSING_CONTRACT",
                "missing_paths": missing,
            })
            continue
        mod_name = f"writehub.{mid}"
        try:
            importlib.import_module(mod_name)
            deps = list(meta.get("depends_on_slots") or meta.get("slots") or ())
            disabled_slots = [s for s in deps if get_slot_provider(str(s)) == "disabled"]
            state = "DEGRADED" if disabled_slots else "READY"
            results.append({
                "id": mid,
                "layer": meta.get("layer", ""),
                "stage": meta.get("stage", ""),
                "status": state,
                "depends_on_slots": deps,
                "disabled_slots": disabled_slots,
                "verify_cmd": meta.get("verify_cmd", ""),
            })
        except Exception as exc:
            errors.append({"id": mid, "error": f"{type(exc).__name__}: {exc}"})
            results.append({
                "id": mid,
                "layer": meta.get("layer", ""),
                "stage": meta.get("stage", ""),
                "status": "ERROR",
                "error": str(exc),
            })

    slots_status: Dict[str, Dict[str, Any]] = {}
    for sname, smeta in (man.get("slots") or {}).items():
        st = resolve_slot_state(sname)
        if not st["valid"]:
            errors.append({"id": f"slot:{sname}", "error": st["error"]})
        slots_status[sname] = {
            "provider": st["raw_provider"],
            "effective_provider": st["provider"],
            "source": st["source"],
            "valid": st["valid"],
            "default": smeta.get("default", ""),
            "upstream": smeta.get("upstream", ""),
            "license": smeta.get("license", ""),
            "used_by": used_by.get(sname, []),
            **({"error": st["error"]} if st["error"] else {}),
        }
    passed = len(errors) == 0
    now_iso = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    conditions = [
        {"type": "ContractsValid", "status": "True" if passed else "False", "reason": "AllContractsPresent" if passed else "MissingOrBrokenModule"},
        {"type": "SpecSynced", "status": "True", "reason": f"Generation{generation}"},
    ]
    receipt: Dict[str, Any] = {
        "ok": passed,
        "passed": passed,
        "version": man.get("version", __version__),
        "schema_version": man.get("schema_version", "9.0"),
        "generation": generation,
        "observed_generation": generation,
        "spec_sha256": spec_sha,
        "observed_at": now_iso,
        "modules_total": len(mods),
        "ready_count": sum(1 for r in results if r["status"] == "READY"),
        "degraded_count": sum(1 for r in results if r["status"] == "DEGRADED"),
        "detached_count": sum(1 for r in results if r["status"] == "DETACHED"),
        "missing_contract_count": sum(1 for r in results if r["status"] == "MISSING_CONTRACT"),
        "conditions": conditions,
        "errors": errors,
        "modules": results,
        "slots": slots_status,
        "used_by": used_by,
        "tombstones": list(man.get("tombstones") or ()),
    }
    if emit_receipt:
        try:
            sdir = resolve_status_dir()
            sdir.mkdir(parents=True, exist_ok=True)
            rfp = sdir / "module-receipt.json"
            tmp = sdir / f"module-receipt.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
            tmp.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, rfp)
            receipt["receipt_file"] = str(rfp)
        except OSError:
            receipt["receipt_file"] = ""
    return receipt


__all__ = [
    "LEGACY_MODULE_ALIASES",
    "asset_path",
    "canonical_module_id",
    "derive_slot_used_by",
    "disabled_modules",
    "get_slot_provider",
    "is_module_enabled",
    "load_local_overrides",
    "load_local_resources",
    "load_manifest",
    "load_overlay",
    "repo_root",
    "resolve_data_dir",
    "resolve_home_dir",
    "resolve_status_dir",
    "set_module_state",
    "swap_slot_provider",
    "temporary_disabled_modules",
    "verify_modules",
]
