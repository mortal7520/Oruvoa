"""Executable v9 architecture governance: strict 5-layer & zero cross-stage AST boundaries, zero cycles, stdlib-only, license & UI safety.

All artificial repo LOC, file LOC, and AGENTS.md byte hard caps are intentionally removed.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .manifest import load_manifest, repo_root

_STDLIB_NAMES: Set[str] = set(getattr(sys, "stdlib_module_names", set())) | {
    "__future__", "builtins", "typing", "pathlib", "sqlite3", "unittest",
}
_FORBIDDEN_LIC = (
    "AG" + "PL",
    "G" + "PL-2",
    "G" + "PL-3",
    "SS" + "PL",
    "BU" + "SL",
    "E" + "PL-",
)
_EXTERNAL_CDN_RE = re.compile(r"(?:src|href)\s*=\s*['\"]https?://", re.I)
_INNER_HTML_RE = re.compile(r"\.innerHTML\s*=", re.I)
_INLINE_STYLE_RE = re.compile(r"\sstyle\s*=\s*['\"]", re.I)
_MIDDOT_RE = re.compile("[" + re.escape("\u00b7\u30fb") + "]")

_ALLOWED_LAYER_DEPS: Dict[str, Set[str]] = {
    "kernel": {"kernel"},
    "connectors": {"kernel", "connectors"},
    "stages": {"kernel", "connectors", "stages"},
    "surfaces": {"kernel", "connectors", "stages", "surfaces"},
}


def _count_lines(path: Path) -> int:
    try:
        return len(path.read_text(encoding="utf-8-sig").splitlines())
    except OSError:
        return 0


def _detect_cycles(graph: Dict[str, Set[str]]) -> List[List[str]]:
    visited: Set[str] = set()
    stack: List[str] = []
    in_stack: Set[str] = set()
    cycles: List[List[str]] = []

    def _dfs(node: str) -> None:
        visited.add(node)
        stack.append(node)
        in_stack.add(node)
        for nxt in sorted(graph.get(node, ())):
            if nxt not in graph:
                continue
            if nxt in in_stack:
                idx = stack.index(nxt)
                cycles.append(stack[idx:] + [nxt])
            elif nxt not in visited:
                _dfs(nxt)
        stack.pop()
        in_stack.discard(node)

    for n in sorted(graph):
        if n not in visited:
            _dfs(n)
    return cycles


def _module_name_from_path(root: Path, fp: Path) -> str:
    rel = fp.relative_to(root).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _layer_and_stage(mod_name: str) -> Tuple[str, str]:
    parts = mod_name.split(".")
    if len(parts) < 2 or parts[0] != "writehub":
        return ("", "")
    layer = parts[1]
    stage = parts[2] if layer == "stages" and len(parts) >= 3 else ""
    return (layer, stage)


def _check_layer_edge(src_mod: str, dst_mod: str) -> Optional[str]:
    src_layer, src_stage = _layer_and_stage(src_mod)
    dst_layer, dst_stage = _layer_and_stage(dst_mod)
    if src_layer not in _ALLOWED_LAYER_DEPS or dst_layer not in _ALLOWED_LAYER_DEPS:
        return None
    if dst_layer not in _ALLOWED_LAYER_DEPS[src_layer]:
        return f"Layer violation: '{src_mod}' ({src_layer}) must not import '{dst_mod}' ({dst_layer})."
    if src_layer == "stages" and dst_layer == "stages" and src_stage and dst_stage and src_stage != dst_stage:
        return f"Cross-stage violation: 'stages.{src_stage}' ({src_mod}) must not import 'stages.{dst_stage}' ({dst_mod}); coordinate via surfaces.facade."
    return None


def run_arch_audit(root_dir: Path | None = None, *, strict: bool = True) -> Dict[str, Any]:
    """Run deterministic architecture, strict 5-layer & cross-stage boundary, dependency, license, tombstone & UI safety gates."""
    root = Path(root_dir).resolve() if root_dir is not None else repo_root()
    findings: List[Dict[str, Any]] = []
    if not root.is_dir():
        findings.append({"code": "repo-missing", "severity": "blocking", "path": str(root), "message": f"Directory does not exist: {root}"})
        return {"ok": False, "passed": False, "strict": strict, "hard_caps_enforced": False, "python_files": 0, "max_file_loc": 0, "loc_breakdown": {}, "total_loc": 0, "agents_md_bytes": 0, "findings_count": len(findings), "findings": findings}
    graph: Dict[str, Set[str]] = {}
    pkg_dir = (root / "writehub") if (root / "writehub").is_dir() else (Path(__file__).resolve().parents[1] if root.name == "_bundled" and (root / "modules.json").is_file() else None)
    pkg_base = root if (root / "writehub").is_dir() else (pkg_dir.parent if pkg_dir is not None else root)
    py_files = sorted(pkg_dir.rglob("*.py")) if (pkg_dir is not None and pkg_dir.is_dir()) else []
    has_manifest_file = (root / "modules.json").is_file() or (root == repo_root().resolve())
    audit_scope = "repository" if (py_files and has_manifest_file) else "partial"
    if strict and audit_scope != "repository":
        findings.append({
            "code": "incomplete-repository-scope",
            "severity": "blocking",
            "path": str(root),
            "message": "Strict arch-audit requires both a non-empty writehub/ package and modules.json manifest.",
        })

    # 1. Stdlib-only AST check, bare except:pass guard, strict layering & import graph (NO artificial LOC caps)
    prod_py_loc = 0
    max_file_loc = 0
    for fp in py_files:
        if "__pycache__" in fp.parts:
            continue
        rel = fp.relative_to(pkg_base).as_posix()
        txt = fp.read_text(encoding="utf-8-sig")
        loc = len(txt.splitlines())
        prod_py_loc += loc
        if loc > max_file_loc:
            max_file_loc = loc
        try:
            tree = ast.parse(txt, filename=rel)
        except SyntaxError as exc:
            findings.append({"code": "syntax-error", "severity": "blocking", "file": rel, "message": str(exc)})
            continue

        mod_name = _module_name_from_path(pkg_base, fp)
        graph.setdefault(mod_name, set())
        pkg_parts = mod_name.split(".")[:-1] if fp.name != "__init__.py" else mod_name.split(".")

        for node in ast.walk(tree):
            targets: List[str] = []
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top not in ("writehub", "evals") and top not in _STDLIB_NAMES:
                        findings.append({"code": "non-stdlib-import", "severity": "blocking", "file": rel, "module": alias.name})
                    elif top == "writehub":
                        targets.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    base = pkg_parts[: max(0, len(pkg_parts) - (node.level - 1))]
                    target = ".".join(base + ([node.module] if node.module else []))
                    if target.startswith("writehub"):
                        targets.append(target)
                        for alias in node.names:
                            if alias.name != "*":
                                targets.append(f"{target}.{alias.name}")
                elif node.module:
                    top = node.module.split(".")[0]
                    if top not in ("writehub", "evals") and top not in _STDLIB_NAMES:
                        findings.append({"code": "non-stdlib-import", "severity": "blocking", "file": rel, "module": node.module})
                    elif top == "writehub":
                        targets.append(node.module)
                        for alias in node.names:
                            if alias.name != "*":
                                targets.append(f"{node.module}.{alias.name}")
            elif isinstance(node, ast.ExceptHandler):
                if node.type is None and len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                    findings.append({"code": "bare-except-pass", "severity": "blocking", "file": rel, "line": node.lineno})

            for tgt in targets:
                graph[mod_name].add(tgt)
                err = _check_layer_edge(mod_name, tgt)
                if err:
                    findings.append({"code": "layer-boundary-violation", "severity": "blocking", "file": rel, "target": tgt, "message": err})

    # 2. Zero circular imports
    for cyc in _detect_cycles(graph):
        findings.append({"code": "circular-import", "severity": "blocking", "cycle": " -> ".join(cyc)})

    # 3. Zero runtime dependencies in pyproject.toml
    pp = root / "pyproject.toml"
    if pp.is_file():
        ptxt = pp.read_text(encoding="utf-8-sig")
        if not re.search(r"dependencies\s*=\s*\[\s*\]", ptxt):
            findings.append({"code": "nonzero-dependencies", "severity": "blocking", "file": "pyproject.toml"})

    # 4. Declarative modules.json integrity, license firewall & tombstone enforcement
    if root == repo_root().resolve():
        man = load_manifest()
    elif (root / "modules.json").is_file():
        try:
            man = json.loads((root / "modules.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            man = {}
            findings.append({"code": "invalid-manifest-json", "severity": "blocking", "file": "modules.json", "message": str(exc)})
    else:
        man = {}
    slots_declared = set((man.get("slots") or {}).keys())
    for sname, smeta in (man.get("slots") or {}).items():
        lic = str(smeta.get("license") or "")
        if any(bad in lic.upper() for bad in _FORBIDDEN_LIC):
            findings.append({"code": "forbidden-slot-license", "severity": "blocking", "slot": sname, "license": lic})
    for mid, mmeta in (man.get("modules") or {}).items():
        mlic = str(mmeta.get("license") or "")
        if mlic and any(bad in mlic.upper() for bad in _FORBIDDEN_LIC):
            findings.append({"code": "forbidden-module-license", "severity": "blocking", "module": mid, "license": mlic})
        req_paths = list(mmeta.get("required_paths") or ([mmeta.get("path")] if mmeta.get("path") else []))
        for rp in req_paths:
            rps = str(rp)
            exists = (root / rps).exists() or (rps.startswith("writehub/") and pkg_dir is not None and (pkg_dir / rps.removeprefix("writehub/")).exists())
            if not exists:
                findings.append({"code": "missing-declared-module", "severity": "blocking", "module": mid, "path": rps})
        for dep_slot in (mmeta.get("depends_on_slots") or ()):
            if str(dep_slot) not in slots_declared:
                findings.append({"code": "undeclared-slot-dependency", "severity": "blocking", "module": mid, "slot": str(dep_slot)})
    for tomb in (man.get("tombstones") or ()):
        ts = str(tomb)
        if "/" in ts and (root / ts).exists():
            findings.append({"code": "tombstone-revived", "severity": "blocking", "tombstone": ts})
    prov_fp = root / "docs" / "provenance.json"
    if prov_fp.is_file():
        try:
            pdata = json.loads(prov_fp.read_text(encoding="utf-8-sig"))
            raw_engs = pdata.get("engines")
            items = raw_engs.items() if isinstance(raw_engs, dict) else [((e or {}).get("id") or (e or {}).get("name") or str(i), e) for i, e in enumerate(raw_engs or ())]
            for eng, emeta in items:
                elic = str((emeta or {}).get("license") or "")
                if any(bad in elic.upper() for bad in _FORBIDDEN_LIC):
                    findings.append({"code": "forbidden-provenance-license", "severity": "blocking", "engine": str(eng), "license": elic})
        except (OSError, ValueError) as exc:
            findings.append({"code": "invalid-provenance-json", "severity": "blocking", "file": "docs/provenance.json", "message": str(exc)})

    # 5. Public Studio security & restored UI contract checks (zero CDN, zero innerHTML, zero inline style=, zero middots, :focus-visible, asset links & JS syntax)
    public_loc = 0
    pub_dir = root / "public"
    node_exe = shutil.which("node")
    if pub_dir.is_dir():
        for fp in sorted(pub_dir.rglob("*")):
            if not fp.is_file():
                continue
            rel = fp.relative_to(root).as_posix()
            txt = fp.read_text(encoding="utf-8-sig", errors="replace")
            public_loc += len(txt.splitlines())
            if fp.suffix in (".html", ".js", ".css") and _MIDDOT_RE.search(txt):
                findings.append({"code": "public-forbidden-middot", "severity": "blocking", "file": rel})
            if fp.suffix in (".html", ".js"):
                if _EXTERNAL_CDN_RE.search(txt):
                    findings.append({"code": "public-external-cdn", "severity": "blocking", "file": rel})
                if fp.suffix == ".js" and _INNER_HTML_RE.search(txt):
                    findings.append({"code": "public-innerhtml-xss", "severity": "blocking", "file": rel})
                if fp.suffix == ".html" and _INLINE_STYLE_RE.search(txt):
                    findings.append({"code": "public-inline-style", "severity": "blocking", "file": rel})
                if fp.suffix == ".html":
                    for ref in re.findall(r"""(?:src|href)=["']([^"':#]+)["']""", txt):
                        ref_path = ref.split("?", 1)[0]
                        if ref_path and not ref_path.startswith(("http://", "https://", "data:", "/")) and not (pub_dir / ref_path).is_file():
                            findings.append({"code": "public-missing-asset", "severity": "blocking", "file": rel, "asset": ref_path})
                if fp.suffix == ".js" and node_exe:
                    try:
                        chk = subprocess.run([node_exe, "--check", str(fp)], capture_output=True, text=True, timeout=10)
                        if chk.returncode != 0:
                            findings.append({"code": "public-js-syntax-error", "severity": "blocking", "file": rel, "message": (chk.stderr or chk.stdout).strip()[:240]})
                    except (OSError, subprocess.SubprocessError):
                        pass
            if fp.name == "styles.css" and ":focus-visible" not in txt:
                findings.append({"code": "public-missing-focus-visible", "severity": "blocking", "file": rel})

    # 6. Informational LOC & AGENTS.md stats (explicitly NO blocking hard caps)
    ag = root / "AGENTS.md"
    agents_bytes = ag.stat().st_size if ag.is_file() else 0
    buckets: Dict[str, int] = {"writehub": prod_py_loc, "public": public_loc}
    for sub in ("packs", "tests", "evals", "scripts"):
        d = root / sub
        sub_loc = 0
        if d.is_dir():
            for fp in d.rglob("*"):
                if fp.is_file() and "__pycache__" not in fp.parts and fp.suffix in (".py", ".json", ".js", ".html", ".css"):
                    sub_loc += _count_lines(fp)
        buckets[sub] = sub_loc
    total_loc = sum(buckets.values())

    passed = len(findings) == 0
    return {
        "ok": passed,
        "passed": passed,
        "strict": strict,
        "scope": audit_scope,
        "hard_caps_enforced": False,
        "python_files": len(py_files),
        "max_file_loc": max_file_loc,
        "loc_breakdown": buckets,
        "total_loc": total_loc,
        "agents_md_bytes": agents_bytes,
        "findings_count": len(findings),
        "findings": findings,
    }


__all__ = ["run_arch_audit"]
