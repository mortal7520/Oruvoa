"""Dry-run-by-default client sync for Antigravity, Codex, Claude Code, Workspaces, and WSL."""
from __future__ import annotations
import argparse, base64, json, os, re, shutil, time
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Sequence
BEGIN_MARKER, END_MARKER = "<!-- BEGIN write-hub-default -->", "<!-- END write-hub-default -->"
def build_rule_block(repo_dir: str = "<write-hub-repo>", home_dir: str = "~/.writehub") -> str:
 w = bool(re.match(r"^[A-Za-z]:[/\\]", home_dir) or "\\" in home_dir)
 n = home_dir.rstrip("\\/" if w else "/")
 cli, loc = (f"{n}\\bin\\wh.cmd", f"{n}\\local") if w else ("wh", f"{n}/local")
 win_note = (
  "- On Windows, pass multiline drafts via UTF-8 `--file` (or redirected UTF-8 stdin, omitting `--file` and `--text`) and multiline `--evidence`/`--prompt` as existing short UTF-8 file paths, which works with `wh.cmd`. "
  "Passing multiline content inline in any `wh.cmd` argument can drop trailing lines and discard later options (even `--file`) with zero claims and exit 0, so use `python -m writehub.cli` or wheel `wh.exe`/`write-hub.exe` for inline multiline arguments.\n"
  if w
  else ""
 )
 return (
  f"{BEGIN_MARKER}\n## WriteHub Writing & Copywriting Policy\n\n"
  f"Use WriteHub (`{repo_dir}`, runtime `{home_dir}`, `:5292`, CLI `{cli}`) for drafting, polishing, auditing, citing, and deriving copy:\n\n"
  "- Ground claims in supplied sources or emit `[NEED: ...]`; preserve math, code, URLs, and tables via `wh polish`/`wh audit`.\n"
  f"- Keep private overlays in `{loc}`; run `.github/workflows/ci.yml` gates (`arch-audit --strict`, `eval --strict`, `sanitize --strict`) before release.\n"
  f"{win_note}{END_MARKER}"
 )
SKILL_MD = "---\nname: write-hub\ndescription: Zero-dependency WriteHub v9.0 writing orchestrator (5-layer / 6-stage architecture, 25 local OSS engines + sibling bridges, provenance/fact/editorial/narrative/manuscript kernels; `wh --help`, `:5292`).\n---\n# WriteHub v9.0\nStudio: `http://127.0.0.1:5292`. Run `wh --help` for commands and `wh module doctor` for active OSS engines and sibling ecosystem bridges.\n"
def build_mcp_entry(py: str, repo: str, home: str) -> Dict[str, Any]:
 return {"command": py, "args": ["-m", "writehub.cli", "mcp"], "env": {"PYTHONUTF8": "1", "PYTHONPATH": repo, "WRITEHUB_HOME": home, "WRITEHUB_DATA_DIR": str(Path(home) / "data")}}
def _backup_file(path: Path, backup_dir: Optional[Path]) -> None:
 if not path.is_file():
  return
 st, dst = f"{time.strftime('%Y%m%d-%H%M%S')}-{time.monotonic_ns() % 1_000_000:06d}", backup_dir or path.parent
 if backup_dir:
  dst.mkdir(parents=True, exist_ok=True)
 c, seq = dst / f"{path.name}.bak.{st}", 1
 while c.exists():
  c = dst / f"{path.name}.bak.{st}.{seq}"; seq += 1
 shutil.copy2(path, c)
def upsert_marked_block(existing: str, block: str) -> str:
 p, c = re.compile(rf"{re.escape(BEGIN_MARKER)}.*?{re.escape(END_MARKER)}", re.DOTALL), block.strip()
 if p.search(existing):
  return p.sub(lambda _m: c, existing, count=1).rstrip() + "\n"
 b = existing.rstrip()
 return f"{c}\n" if not b else f"{b}\n\n{c}\n"
def _wm(p: Path, blk: str, bak: Optional[Path]) -> str:
 p.parent.mkdir(parents=True, exist_ok=True); _backup_file(p, bak)
 p.write_text(upsert_marked_block(p.read_text("utf-8-sig") if p.is_file() else "", blk), "utf-8"); return str(p)
def _ws(p: Path) -> str:
 p.parent.mkdir(parents=True, exist_ok=True); p.write_text(SKILL_MD, "utf-8"); return str(p)
def _strip_toml_comment(line: str) -> str:
 in_sq = False
 in_dq = False
 esc = False
 for idx, ch in enumerate(line):
  if esc:
   esc = False; continue
  if in_dq:
   if ch == "\\":
    esc = True
   elif ch == '"':
    in_dq = False
  elif in_sq:
   if ch == "'":
    in_sq = False
  else:
   if ch == '"':
    in_dq = True
   elif ch == "'":
    in_sq = True
   elif ch == "#":
    return line[:idx].rstrip()
 return line.rstrip()

def _parse_toml_header(line: str) -> Optional[str]:
 s = _strip_toml_comment(line).strip()
 if s.startswith("[[") and s.endswith("]]") and len(s) >= 4:
  return s[2:-2].strip()
 if s.startswith("[") and s.endswith("]") and len(s) >= 2:
  return s[1:-1].strip()
 return None

def _norm_toml_header_key(hdr: str) -> str:
 parts = [p.strip().strip('"').strip("'") for p in hdr.split(".") if p.strip()]
 return ".".join(parts)

def upsert_codex_toml_mcp(existing: str, entry: Mapping[str, Any]) -> str:
 out, skip = [], False
 for ln in existing.splitlines():
  hdr = _parse_toml_header(ln)
  if hdr is not None:
   skip = _norm_toml_header_key(hdr) in ("mcp_servers.write-hub", "mcp_servers.write-hub.env")
   if skip:
    continue
  if not skip:
   out.append(ln)
 while out and not out[-1].strip():
  out.pop()
 blk = ["", "[mcp_servers.write-hub]", f"command = {json.dumps(str(entry['command']), ensure_ascii=False)}", f"args = {json.dumps(list(entry['args']), ensure_ascii=False)}", "startup_timeout_sec = 30.0", "tool_timeout_sec = 120.0", "", "[mcp_servers.write-hub.env]", *[f"{k} = {json.dumps(str(v), ensure_ascii=False)}" for k, v in entry.get("env", {}).items()]]
 i = next((i for i, l in enumerate(out) if (_parse_toml_header(l) or "").startswith(("windows", "projects."))), len(out))
 result = "\n".join(out[:i] + blk + [""] + out[i:]).rstrip() + "\n"
 # Semantic preservation check via stdlib tomllib (Python 3.11+): never silently drop unrelated TOML sections.
 try:
  import tomllib
 except ImportError:
  return result
 if existing.strip():
  try:
   old_doc = tomllib.loads(existing)
  except ValueError:
   old_doc = None
  new_doc = tomllib.loads(result)
  if old_doc is not None:
   for k, v in old_doc.items():
    if k == "mcp_servers":
     old_mcp = {mk: mv for mk, mv in (v or {}).items() if mk != "write-hub"} if isinstance(v, dict) else {}
     new_mcp = {mk: mv for mk, mv in (new_doc.get("mcp_servers") or {}).items() if mk != "write-hub"}
     if old_mcp != new_mcp:
      raise ValueError("TOML sync aborted: unrelated mcp_servers entries would change.")
    elif new_doc.get(k) != v:
     raise ValueError(f"TOML sync aborted: unrelated section '{k}' would change.")
 return result
def _wj(p: Path, entry: Mapping[str, Any], bak: Optional[Path]) -> str:
 p.parent.mkdir(parents=True, exist_ok=True); d: Dict[str, Any] = {}
 if p.is_file():
  _backup_file(p, bak); raw = json.loads(p.read_text("utf-8-sig"))
  if isinstance(raw, dict):
   d = raw
 srv = d.setdefault("mcpServers", {})
 if isinstance(srv, dict):
  srv["write-hub"] = dict(entry)
 p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", "utf-8"); return str(p)
def _hc(py: str, r: str, h: str, ev: str) -> str:
 if ev not in ("session-start", "post-tool-use", "stop"):
  raise ValueError(f"Unsupported hook event: {ev}")
 b64 = base64.b64encode(json.dumps([r.replace("\\", "/"), h.replace("\\", "/"), (Path(h) / "data").as_posix()], ensure_ascii=False).encode("utf-8")).decode("ascii")
 return f'"{py}" -c "import base64,json,os,sys;r,h,d=json.loads(base64.b64decode(\'{b64}\'));sys.path.insert(0,r);os.environ.setdefault(\'WRITEHUB_HOME\',h);os.environ.setdefault(\'WRITEHUB_DATA_DIR\',d);from writehub.cli import main;raise SystemExit(main([\'hook\',\'{ev}\']))"'
def _ch(n: Any) -> set[str]:
 s: set[str] = set()
 for it in (n if isinstance(n, list) else ([n] if isinstance(n, dict) else [])):
  if isinstance(it, dict):
   if isinstance(it.get("command"), str):
    s.add(it["command"])
   s.update(_ch(it.get("hooks")))
 return s
def _iw(c: str) -> bool:
 return ("writehub.hooks" in c or "writehub.cli" in c) and ("hook" in c)
def merge_claude_settings_hooks(settings_path: Path, python_exe: str, repo_dir: str, home_dir: str, backup_dir: Optional[Path] = None) -> str:
 settings_path.parent.mkdir(parents=True, exist_ok=True); d: Dict[str, Any] = {}
 if settings_path.is_file():
  _backup_file(settings_path, backup_dir); raw = json.loads(settings_path.read_text("utf-8-sig"))
  if isinstance(raw, dict):
   d = raw
 if "hooks" in d and d["hooks"] is not None and not isinstance(d["hooks"], dict):
  raise ValueError("Refusing write: 'hooks' is not a JSON object.")
 keep = {c for v in (d.get("hooks") or {}).values() for c in _ch(v) if not _iw(c)}
 root = d.get("hooks") if isinstance(d.get("hooks"), dict) else {}
 d["hooks"] = root
 for ek, ev, mt in (("SessionStart", "session-start", None), ("PostToolUse", "post-tool-use", "Write|Edit|MultiEdit|write_file|edit_file"), ("Stop", "stop", None)):
  obj = {"type": "command", "command": _hc(python_exe, repo_dir, home_dir, ev), "timeout": 4}
  cur = root.get(ek)
  if not isinstance(cur, list):
   root[ek] = [{"hooks": [obj], **({"matcher": mt} if mt else {})}]
  elif cur and all(isinstance(x, dict) and "hooks" not in x and "command" in x for x in cur):
   root[ek] = [x for x in cur if not _iw(str(x.get("command", "")))] + [obj]
  else:
   pr, tg = [], None
   for e in cur:
    if isinstance(e, dict) and isinstance(e.get("hooks"), list):
     e["hooks"] = [h for h in e["hooks"] if not (isinstance(h, dict) and _iw(str(h.get("command", ""))))]
     if e["hooks"] or e.get("matcher") == mt:
      pr.append(e)
      if tg is None and (mt is None or e.get("matcher") == mt):
       tg = e
    else:
     pr.append(e)
   (tg["hooks"].append(obj) if tg is not None else pr.append({"hooks": [obj], **({"matcher": mt} if mt else {})}))
   root[ek] = pr
 if not keep.issubset({c for v in root.values() for c in _ch(v)}):
  raise ValueError("Non-WriteHub hooks invariant failed.")
 tmp = settings_path.with_suffix(".json.tmp"); tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", "utf-8"); os.replace(tmp, settings_path)
 return str(settings_path)
def _sync_plugin(pd: Path, py: str, repo: str, home: str) -> None:
 (pd / "rules").mkdir(parents=True, exist_ok=True)
 (pd / "plugin.json").write_text(json.dumps({"name": "write-hub-default", "displayName": "WriteHub Modular Terminal", "version": "9.0.0", "description": "Modular detachable writing, audit, polish, citation, and derivation terminal (:5292).", "license": "MIT", "suggestedPrompts": ["Compile writing brief via WriteHub", "Run PUA pipeline and audit", "Verify citations", "Derive multi-view outputs"]}, ensure_ascii=False, indent=2) + "\n", "utf-8")
 (pd / "hooks.json").write_text(json.dumps({"write-hub-session": {ev: [{"type": "command", "command": _hc(py, repo, home, cli), "timeout": 4}] for ev, cli in (("SessionStart", "session-start"), ("PostToolUse", "post-tool-use"), ("Stop", "stop"))}}, ensure_ascii=False, indent=2) + "\n", "utf-8")
 (pd / "rules" / "AGENTS.md").write_text("---\ntrigger: always_on\n---\n" + build_rule_block(repo, home).replace(BEGIN_MARKER + "\n", "").replace("\n" + END_MARKER, "") + "\n", "utf-8")
 _ws(pd / "skills" / "write-hub" / "SKILL.md")
def apply_sync(*, target: str, confirm: bool, python_exe: str, repo_dir: str, home_dir: str, user_home: Optional[Path] = None, workspace_dir: Optional[Path] = None, extra_workspaces: Optional[Sequence[Path]] = None, wsl_distro: str = "", wsl_user: str = "") -> Dict[str, Any]:
 uh, entry = user_home or Path.home(), build_mcp_entry(python_exe, repo_dir, home_dir)
 if not confirm or target == "print-only":
  return {"dry_run": True, "target": target, "mcpServers": {"write-hub": entry}, "rule_marker": BEGIN_MARKER}
 bak, blk, ts, upd, warn = Path(home_dir) / "backups", build_rule_block(repo_dir, home_dir), {"antigravity", "codex", "claude", "workspace", "wsl"} if target == "all" else {target}, [], []
 if "antigravity" in ts:
  g = uh / ".gemini" / "config"; upd.append(_wj(g / "mcp_config.json", entry, bak))
  if (leg := uh / ".gemini" / "antigravity").is_dir():
   upd.append(_wj(leg / "mcp_config.json", entry, bak))
  if (cj := g / "config.json").is_file():
   _backup_file(cj, bak); cd = json.loads(cj.read_text("utf-8-sig"))
   if isinstance(cd, dict) and isinstance(cd.setdefault("plugins", {}), dict):
    cd["plugins"]["write-hub-default"] = {"enabled": True}; cj.write_text(json.dumps(cd, ensure_ascii=False, indent=2) + "\n", "utf-8"); upd.append(str(cj))
  pd = g / "plugins" / "write-hub-default"; _sync_plugin(pd, python_exe, repo_dir, home_dir); upd.extend([str(pd), _ws(g / "skills" / "write-hub" / "SKILL.md")])
 if "claude" in ts:
  c = uh / ".claude"; upd.extend([_wj(uh / ".claude.json", entry, bak), _wm(c / "CLAUDE.md", blk, bak), _ws(c / "skills" / "write-hub" / "SKILL.md"), merge_claude_settings_hooks(c / "settings.json", python_exe, repo_dir, home_dir, bak)])
 if "codex" in ts:
  x, tp = uh / ".codex", uh / ".codex" / "config.toml"; x.mkdir(parents=True, exist_ok=True); _backup_file(tp, bak)
  rendered_toml = upsert_codex_toml_mcp(tp.read_text("utf-8-sig") if tp.is_file() else "", entry)
  tmp_tp = tp.with_suffix(".toml.tmp"); tmp_tp.write_text(rendered_toml, "utf-8"); os.replace(tmp_tp, tp)
  upd.extend([str(tp), _wm(x / "AGENTS.md", blk, bak), _ws(x / "skills" / "write-hub" / "SKILL.md")])
 if "workspace" in ts:
  upd.extend(_wm(ws / "AGENTS.md", blk, bak) for ws in ([workspace_dir] if workspace_dir else []) + list(extra_workspaces or []) if ws and ws.is_dir())
 if "wsl" in ts:
  if os.name != "nt":
   warn.append("WSL sync skipped: not Windows.")
  elif not wsl_distro or not wsl_user:
   warn.append("WSL sync skipped: --wsl-distro & --wsl-user required.")
  elif not (wr := Path(f"//wsl.localhost/{wsl_distro}/home/{wsl_user}")).is_dir():
   warn.append(f"WSL mount unavailable: {wr}")
  else:
   upd.extend([_wm(wr / r, blk, bak) for r in (".dsh/AGENTS.md", ".claude/CLAUDE.md", ".codex/AGENTS.md")] + [_ws(wr / s) for s in (".claude/skills/write-hub/SKILL.md", ".codex/skills/write-hub/SKILL.md")])
 return {"dry_run": False, "target": target, "updated": upd, "warnings": warn, "entry": entry}
def main(argv: Optional[Sequence[str]] = None) -> int:
 ap = argparse.ArgumentParser(description="Sync WriteHub v9.0.")
 ap.add_argument("--python", default="python"); ap.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent)); ap.add_argument("--home", default=str(Path.home() / ".writehub"))
 ap.add_argument("--target", choices=["antigravity", "codex", "claude", "workspace", "wsl", "all", "print-only"], default="print-only")
 ap.add_argument("--workspace", default=""); ap.add_argument("--extra-workspace", action="append", default=[]); ap.add_argument("--wsl-distro", default=""); ap.add_argument("--wsl-user", default=""); ap.add_argument("--confirm", "--apply", dest="confirm", action="store_true")
 a = ap.parse_args(list(argv) if argv is not None else None)
 res = apply_sync(target=a.target, confirm=a.confirm, python_exe=a.python, repo_dir=a.repo, home_dir=a.home, workspace_dir=Path(a.workspace) if a.workspace else None, extra_workspaces=[Path(x) for x in a.extra_workspace if x], wsl_distro=a.wsl_distro, wsl_user=a.wsl_user)
 print(json.dumps(res, ensure_ascii=False, indent=2)); return 1 if a.target == "wsl" and res.get("warnings") else 0
if __name__ == "__main__":
 raise SystemExit(main())
