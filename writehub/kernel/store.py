"""SQLite WAL store with incremental row-level CJK trigram FTS5 (no O(N^2) rebuild), memories, CIPHER, trail & telemetry."""

from __future__ import annotations

import contextlib
import datetime as _dt
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Set

from .manifest import resolve_data_dir

_SCHEMA_VERSION = 2
_KB_LOCKS_GUARD = threading.Lock()
_KB_THREAD_LOCKS: Dict[str, threading.RLock] = {}

_SCHEMA_BASE_STATEMENTS: tuple[str, ...] = (
    """CREATE TABLE IF NOT EXISTS writing_memories (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        slug TEXT UNIQUE NOT NULL,
        domain_id TEXT NOT NULL DEFAULT 'general',
        title TEXT NOT NULL,
        body TEXT NOT NULL,
        tags_json TEXT NOT NULL DEFAULT '[]',
        trust_tier TEXT NOT NULL DEFAULT 'draft',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS wh_diff_rules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        rule_key TEXT UNIQUE NOT NULL,
        domain_id TEXT NOT NULL DEFAULT 'general',
        before_pat TEXT NOT NULL,
        after_pat TEXT NOT NULL,
        rationale TEXT NOT NULL DEFAULT '',
        enabled INTEGER NOT NULL DEFAULT 1,
        hits INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS kb_notes (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        kb_id TEXT NOT NULL DEFAULT '',
        rel_path TEXT NOT NULL,
        slug TEXT NOT NULL,
        title TEXT NOT NULL,
        content TEXT NOT NULL,
        source_url TEXT NOT NULL DEFAULT '',
        sha256 TEXT NOT NULL DEFAULT '',
        updated_at TEXT NOT NULL,
        UNIQUE(kb_id, rel_path)
    )""",
    """CREATE TABLE IF NOT EXISTS origin_trail (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        doc_id TEXT NOT NULL,
        event_type TEXT NOT NULL,
        char_delta INTEGER NOT NULL DEFAULT 0,
        prev_hash TEXT NOT NULL,
        event_hash TEXT NOT NULL,
        meta_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS wh_audit_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        domain_id TEXT NOT NULL,
        passed INTEGER NOT NULL,
        blocking_count INTEGER NOT NULL DEFAULT 0,
        summary_json TEXT NOT NULL,
        created_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS wh_cite_cache (
        doi TEXT PRIMARY KEY,
        title TEXT NOT NULL DEFAULT '',
        year INTEGER NOT NULL DEFAULT 0,
        retracted INTEGER NOT NULL DEFAULT 0,
        pulled INTEGER NOT NULL DEFAULT 0,
        notice_doi TEXT NOT NULL DEFAULT '',
        source TEXT NOT NULL DEFAULT 'cache',
        checked_at TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS wh_telemetry (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        doc_id TEXT NOT NULL,
        platform TEXT NOT NULL,
        metrics_json TEXT NOT NULL,
        comments_json TEXT NOT NULL DEFAULT '[]',
        recorded_at TEXT NOT NULL
    )""",
)


def kb_root_id(kb_dir: Optional[Path | str]) -> str:
    """Stable scope key for isolating KB notes per root directory."""
    if kb_dir is None or not str(kb_dir).strip():
        return ""
    norm = str(Path(kb_dir).resolve())
    if os.name == "nt":
        norm = norm.lower()
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


@contextlib.contextmanager
def kb_dir_lock(kb_dir: Path, *, timeout_sec: float = 10.0) -> Iterator[None]:
    """Cross-thread and cross-process exclusive lock scoped to one KB root directory."""
    root = Path(kb_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    key = str(root).lower() if os.name == "nt" else str(root)
    with _KB_LOCKS_GUARD:
        tlock = _KB_THREAD_LOCKS.setdefault(key, threading.RLock())
    lock_file = root / ".writehub.kb.lock"
    with tlock:
        fh = lock_file.open("a+b")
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
                        raise TimeoutError(f"Timed out acquiring KB write lock for {root}")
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


def _extract_note_body(raw_text: str) -> str:
    norm = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n")
    m = re.match(r"\A\ufeff?---\n[\s\S]*?\n---(?:\n|$)", norm)
    return norm[m.end() :].strip() if m else norm.strip()


def _extract_fm_field(raw_text: str, field_name: str) -> str:
    norm = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n")
    m = re.match(r"\A\ufeff?---\n([\s\S]*?)\n---(?:\n|$)", norm)
    if not m:
        return ""
    fm = m.group(1)
    fm_m = re.search(rf"(?m)^{re.escape(field_name)}:\s*(.+?)\s*$", fm)
    return fm_m.group(1).strip() if fm_m else ""


def _is_unmodified_duplicate(old_raw: str, content_sha: str, expected_body_sha: str) -> bool:
    old_csha = _extract_fm_field(old_raw, "sha256")
    if old_csha != content_sha:
        return False
    actual_bsha = hashlib.sha256(_extract_note_body(old_raw).encode("utf-8")).hexdigest()[:16]
    old_bsha = _extract_fm_field(old_raw, "body_sha256")
    if old_bsha:
        return actual_bsha == old_bsha and actual_bsha == expected_body_sha
    return actual_bsha == expected_body_sha


def write_kb_note_atomic(
    kb_dir: Path,
    *,
    title: str,
    content: str,
    source_url: str = "",
    tags: Sequence[str] = (),
    subdir: str = "sources",
    extractor: str = "inline",
    store: Optional["WriteHubStore"] = None,
) -> Dict[str, Any]:
    """Canonical tamper-safe & concurrency-safe Obsidian note writer shared by Knowledge and Intake."""
    Path(kb_dir).mkdir(parents=True, exist_ok=True)
    root = Path(kb_dir).resolve()
    target_dir = (root / subdir).resolve()
    try:
        target_dir.relative_to(root)
    except ValueError as exc:
        raise ValueError("subdir escapes kb_dir") from exc
    clean_title = re.sub(r"[\r\n]+", " ", title or "Note").strip() or "Note"
    clean_url = re.sub(r"[\r\n]+", " ", source_url or "").strip()
    tag_s = ", ".join(dict.fromkeys(re.sub(r"[\r\n]+", " ", str(t)).strip() for t in tags if str(t).strip()))
    base_slug = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff_-]+", "-", (title or "note").strip().lower()).strip("-")[:64] or "note"
    sha = hashlib.sha256((content or "").encode("utf-8")).hexdigest()[:16]
    rendered_body = f"# {clean_title}\n\n{(content or '').strip()}".strip()
    body_sha = hashlib.sha256(rendered_body.encode("utf-8")).hexdigest()[:16]
    now_iso = _now_iso()

    with kb_dir_lock(root):
        target_dir.mkdir(parents=True, exist_ok=True)
        slug = base_slug
        note_path = target_dir / f"{slug}.md"
        preserved_existing = ""
        if note_path.is_file():
            old_raw = note_path.read_text(encoding="utf-8", errors="replace")
            if not _is_unmodified_duplicate(old_raw, sha, body_sha):
                preserved_existing = str(note_path)
                cand_slug = f"{base_slug}-{sha[:6]}"
                cand_path = target_dir / f"{cand_slug}.md"
                ver = 2
                while cand_path.is_file():
                    cand_raw = cand_path.read_text(encoding="utf-8", errors="replace")
                    if _is_unmodified_duplicate(cand_raw, sha, body_sha):
                        break
                    cand_slug = f"{base_slug}-{sha[:6]}-v{ver}"
                    cand_path = target_dir / f"{cand_slug}.md"
                    ver += 1
                slug = cand_slug
                note_path = cand_path

        fm = [
            "---",
            f'title: "{clean_title.replace(chr(34), chr(39))}"',
            f"source_url: {clean_url}",
            f"extractor: {extractor}",
            f"updated_at: {now_iso}",
            f"sha256: {sha}",
            f"body_sha256: {body_sha}",
            f"tags: [{tag_s}]",
            "---",
            "",
            rendered_body,
            "",
        ]
        full_text = "\n".join(fm)
        tmp_note = target_dir / f".{slug}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
        tmp_note.write_text(full_text, encoding="utf-8", newline="\n")
        os.replace(tmp_note, note_path)

        rel = note_path.relative_to(root).as_posix()
        idx_path = root / "index.md"
        line = f"- [[{slug}]] (`{rel}`) - {clean_title}"
        existing = idx_path.read_text(encoding="utf-8") if idx_path.is_file() else "# Knowledge Base Index\n\n"
        if f"- [[{slug}]] (`{rel}`)" not in existing:
            tmp_idx = root / f".index.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
            tmp_idx.write_text(existing.rstrip() + "\n" + line + "\n", encoding="utf-8", newline="\n")
            os.replace(tmp_idx, idx_path)

        if store is not None:
            store.upsert_kb_note(rel, slug, title, content or "", source_url=source_url, sha256=sha, kb_id=kb_root_id(root))

    out: Dict[str, Any] = {"ok": True, "slug": slug, "path": str(note_path), "rel_path": rel, "sha256": sha, "body_sha256": body_sha}
    if preserved_existing:
        out["preserved_existing"] = preserved_existing
    return out


def _now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class WriteHubStore:
    """Thread-safe SQLite WAL store with O(1) incremental FTS5 (CJK trigram + unicode61 fallback) & v6 compatibility."""

    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else (resolve_data_dir() / "writehub.db")
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._mem_cols: Set[str] = set()
        self._has_trigram: bool = False
        self._init_schema()

    @contextlib.contextmanager
    def _connect(self, *, write: bool = True) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=15000;")
        if write:
            conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            if write and conn.in_transaction:
                conn.execute("COMMIT")
        except Exception:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA busy_timeout=15000;")
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            # Acquire exclusive write lock (BEGIN IMMEDIATE) so concurrent first-start & crash recovery are atomic.
            conn.execute("BEGIN IMMEDIATE")
            try:
                user_ver = int(conn.execute("PRAGMA user_version").fetchone()[0])
                for stmt in _SCHEMA_BASE_STATEMENTS:
                    conn.execute(stmt)

                cols = {r["name"] for r in conn.execute("PRAGMA table_info(writing_memories)").fetchall()}
                if "trust_tier" not in cols and cols:
                    conn.execute("ALTER TABLE writing_memories ADD COLUMN trust_tier TEXT NOT NULL DEFAULT 'draft'")
                    cols.add("trust_tier")
                self._mem_cols = cols

                # Upgrade legacy kb_notes (missing kb_id or UNIQUE(kb_id, rel_path)) cleanly inside this transaction.
                kb_cols = {r["name"] for r in conn.execute("PRAGMA table_info(kb_notes)").fetchall()}
                needs_kb_rebuild = "kb_id" not in kb_cols
                if needs_kb_rebuild:
                    for trig in ("kb_notes_fts_ai", "kb_notes_fts_ad", "kb_notes_fts_au", "kb_notes_cjk_ai", "kb_notes_cjk_ad", "kb_notes_cjk_au"):
                        conn.execute(f"DROP TRIGGER IF EXISTS {trig}")
                    conn.execute("DROP TABLE IF EXISTS kb_notes_fts")
                    conn.execute("DROP TABLE IF EXISTS kb_notes_cjk_fts")
                    conn.execute(
                        """CREATE TABLE kb_notes_v2 (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            kb_id TEXT NOT NULL DEFAULT '',
                            rel_path TEXT NOT NULL,
                            slug TEXT NOT NULL,
                            title TEXT NOT NULL,
                            content TEXT NOT NULL,
                            source_url TEXT NOT NULL DEFAULT '',
                            sha256 TEXT NOT NULL DEFAULT '',
                            updated_at TEXT NOT NULL,
                            UNIQUE(kb_id, rel_path)
                        )"""
                    )
                    conn.execute(
                        "INSERT INTO kb_notes_v2(id, kb_id, rel_path, slug, title, content, source_url, sha256, updated_at) "
                        "SELECT id, '', rel_path, slug, title, content, source_url, sha256, updated_at FROM kb_notes"
                    )
                    conn.execute("DROP TABLE kb_notes")
                    conn.execute("ALTER TABLE kb_notes_v2 RENAME TO kb_notes")

                existing_fts = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='kb_notes_fts'").fetchone()
                created_main_fts = False
                if existing_fts is None:
                    conn.execute(
                        "CREATE VIRTUAL TABLE kb_notes_fts USING fts5("
                        "rel_path, slug, title, content, content='kb_notes', content_rowid='id')"
                    )
                    created_main_fts = True

                existing_cjk = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='kb_notes_cjk_fts'").fetchone()
                created_cjk_fts = False
                try:
                    if existing_cjk is None:
                        conn.execute(
                            "CREATE VIRTUAL TABLE kb_notes_cjk_fts USING fts5("
                            "rel_path, slug, title, content, content='kb_notes', content_rowid='id', tokenize='trigram')"
                        )
                        created_cjk_fts = True
                    self._has_trigram = True
                except sqlite3.OperationalError:
                    self._has_trigram = False

                for trig_sql in (
                    """CREATE TRIGGER IF NOT EXISTS kb_notes_fts_ai AFTER INSERT ON kb_notes BEGIN
                        INSERT INTO kb_notes_fts(rowid, rel_path, slug, title, content)
                        VALUES (new.id, new.rel_path, new.slug, new.title, new.content);
                    END""",
                    """CREATE TRIGGER IF NOT EXISTS kb_notes_fts_ad AFTER DELETE ON kb_notes BEGIN
                        INSERT INTO kb_notes_fts(kb_notes_fts, rowid, rel_path, slug, title, content)
                        VALUES ('delete', old.id, old.rel_path, old.slug, old.title, old.content);
                    END""",
                    """CREATE TRIGGER IF NOT EXISTS kb_notes_fts_au AFTER UPDATE ON kb_notes BEGIN
                        INSERT INTO kb_notes_fts(kb_notes_fts, rowid, rel_path, slug, title, content)
                        VALUES ('delete', old.id, old.rel_path, old.slug, old.title, old.content);
                        INSERT INTO kb_notes_fts(rowid, rel_path, slug, title, content)
                        VALUES (new.id, new.rel_path, new.slug, new.title, new.content);
                    END""",
                ):
                    conn.execute(trig_sql)

                if self._has_trigram:
                    for trig_sql in (
                        """CREATE TRIGGER IF NOT EXISTS kb_notes_cjk_ai AFTER INSERT ON kb_notes BEGIN
                            INSERT INTO kb_notes_cjk_fts(rowid, rel_path, slug, title, content)
                            VALUES (new.id, new.rel_path, new.slug, new.title, new.content);
                        END""",
                        """CREATE TRIGGER IF NOT EXISTS kb_notes_cjk_ad AFTER DELETE ON kb_notes BEGIN
                            INSERT INTO kb_notes_cjk_fts(kb_notes_cjk_fts, rowid, rel_path, slug, title, content)
                            VALUES ('delete', old.id, old.rel_path, old.slug, old.title, old.content);
                        END""",
                        """CREATE TRIGGER IF NOT EXISTS kb_notes_cjk_au AFTER UPDATE ON kb_notes BEGIN
                            INSERT INTO kb_notes_cjk_fts(kb_notes_cjk_fts, rowid, rel_path, slug, title, content)
                            VALUES ('delete', old.id, old.rel_path, old.slug, old.title, old.content);
                            INSERT INTO kb_notes_cjk_fts(rowid, rel_path, slug, title, content)
                            VALUES (new.id, new.rel_path, new.slug, new.title, new.content);
                        END""",
                    ):
                        conn.execute(trig_sql)

                # Always rebuild FTS when migrating from user_version < _SCHEMA_VERSION or newly creating FTS tables.
                needs_rebuild = (user_ver < _SCHEMA_VERSION) or needs_kb_rebuild or created_main_fts or created_cjk_fts
                has_rows = conn.execute("SELECT 1 FROM kb_notes LIMIT 1").fetchone() is not None
                if has_rows and needs_rebuild:
                    conn.execute("INSERT INTO kb_notes_fts(kb_notes_fts) VALUES ('rebuild')")
                    if self._has_trigram:
                        conn.execute("INSERT INTO kb_notes_cjk_fts(kb_notes_cjk_fts) VALUES ('rebuild')")
                if user_ver < _SCHEMA_VERSION:
                    conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
        finally:
            conn.close()

    def _mem_col_names(self) -> tuple[str, str, str]:
        dom = "domain_id" if "domain_id" in self._mem_cols else "domain"
        body = "body" if "body" in self._mem_cols else "content"
        tags = "tags_json" if "tags_json" in self._mem_cols else "tags"
        return dom, body, tags

    def upsert_memory(
        self,
        slug: str,
        title: str,
        content: str,
        *,
        domain: str = "general",
        tags: Sequence[str] = (),
        trust_tier: str = "verified",
    ) -> Dict[str, Any]:
        now = _now_iso()
        tags_s = json.dumps(list(tags), ensure_ascii=False)
        dom_c, body_c, tags_c = self._mem_col_names()
        with self._connect() as conn:
            row = conn.execute("SELECT 1 FROM writing_memories WHERE slug = ?", (slug,)).fetchone()
            if row:
                conn.execute(
                    f"UPDATE writing_memories SET {dom_c}=?, title=?, {body_c}=?, {tags_c}=?, trust_tier=?, updated_at=? WHERE slug=?",
                    (domain, title, content, tags_s, trust_tier, now, slug),
                )
            elif "mem_id" in self._mem_cols:
                mid = hashlib.sha256(f"{slug}|{now}".encode("utf-8")).hexdigest()[:16]
                conn.execute(
                    f"INSERT INTO writing_memories(mem_id, slug, kind, {dom_c}, title, {body_c}, {tags_c}, trust_tier, created_at, updated_at) "
                    "VALUES (?,?,'note',?,?,?,?,?,?,?)",
                    (mid, slug, domain, title, content, tags_s, trust_tier, now, now),
                )
            else:
                conn.execute(
                    f"INSERT INTO writing_memories(slug, {dom_c}, title, {body_c}, {tags_c}, trust_tier, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                    (slug, domain, title, content, tags_s, trust_tier, now, now),
                )
        return {"ok": True, "slug": slug, "updated_at": now}

    def search_memories(self, query: str, *, limit: int = 8) -> List[Dict[str, Any]]:
        q = (query or "").strip()
        dom_c, body_c, _ = self._mem_col_names()
        with self._connect(write=False) as conn:
            if not q:
                rows = conn.execute(
                    f"SELECT slug, {dom_c} AS domain, title, substr({body_c},1,240) AS excerpt, trust_tier, updated_at "
                    "FROM writing_memories ORDER BY updated_at DESC LIMIT ?",
                    (max(1, int(limit)),),
                ).fetchall()
                return [dict(r) for r in rows]
            esc = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like = f"%{esc}%"
            rows = conn.execute(
                f"SELECT slug, {dom_c} AS domain, title, substr({body_c},1,240) AS excerpt, trust_tier, updated_at "
                f"FROM writing_memories WHERE title LIKE ? ESCAPE '\\' OR {body_c} LIKE ? ESCAPE '\\' OR slug LIKE ? ESCAPE '\\' ORDER BY updated_at DESC LIMIT ?",
                (like, like, like, max(1, int(limit))),
            ).fetchall()
            return [dict(r) for r in rows]

    def upsert_kb_note(
        self,
        rel_path: str,
        slug: str,
        title: str,
        content: str,
        *,
        source_url: str = "",
        sha256: str = "",
        kb_id: str = "",
        rebuild_fts: bool = True,
    ) -> None:
        now = _now_iso()
        with self._connect() as conn:
            old = conn.execute("SELECT id FROM kb_notes WHERE kb_id = ? AND rel_path = ?", (kb_id, rel_path)).fetchone()
            try:
                if old:
                    conn.execute(
                        "UPDATE kb_notes SET slug=?, title=?, content=?, source_url=?, sha256=?, updated_at=? WHERE id=?",
                        (slug, title, content, source_url, sha256, now, int(old["id"])),
                    )
                else:
                    conn.execute(
                        "INSERT INTO kb_notes(kb_id, rel_path, slug, title, content, source_url, sha256, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                        (kb_id, rel_path, slug, title, content, source_url, sha256, now),
                    )
            except sqlite3.DatabaseError:
                conn.execute("INSERT INTO kb_notes_fts(kb_notes_fts) VALUES ('rebuild')")
                if self._has_trigram:
                    conn.execute("INSERT INTO kb_notes_cjk_fts(kb_notes_cjk_fts) VALUES ('rebuild')")
                if old:
                    conn.execute(
                        "UPDATE kb_notes SET slug=?, title=?, content=?, source_url=?, sha256=?, updated_at=? WHERE id=?",
                        (slug, title, content, source_url, sha256, now, int(old["id"])),
                    )
                else:
                    conn.execute(
                        "INSERT INTO kb_notes(kb_id, rel_path, slug, title, content, source_url, sha256, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                        (kb_id, rel_path, slug, title, content, source_url, sha256, now),
                    )

    def prune_kb_notes(self, keep_rel_paths: Set[str], *, kb_id: str = "") -> int:
        """Delete stale kb_notes rows in kb_id that no longer exist on disk (triggers sync FTS5)."""
        with self._connect() as conn:
            existing = [str(r["rel_path"]) for r in conn.execute("SELECT rel_path FROM kb_notes WHERE kb_id = ?", (kb_id,)).fetchall()]
            stale = [rp for rp in existing if rp not in keep_rel_paths]
            for rp in stale:
                conn.execute("DELETE FROM kb_notes WHERE kb_id = ? AND rel_path = ?", (kb_id, rp))
            return len(stale)

    def rebuild_kb_fts(self) -> None:
        with self._connect() as conn:
            conn.execute("INSERT INTO kb_notes_fts(kb_notes_fts) VALUES ('rebuild')")
            if self._has_trigram:
                try:
                    conn.execute("INSERT INTO kb_notes_cjk_fts(kb_notes_cjk_fts) VALUES ('rebuild')")
                except sqlite3.OperationalError:
                    pass

    def search_kb_fts(self, query: str, *, limit: int = 8, kb_id: Optional[str] = None) -> List[Dict[str, Any]]:
        q = (query or "").strip()
        if not q:
            return []
        lim = max(1, int(limit))
        has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in q)
        safe_q = " ".join(f'"{tok}"' for tok in q.replace('"', " ").split() if tok)
        scope_sql = " AND n.kb_id = ?" if kb_id is not None else ""
        scope_params: tuple[Any, ...] = (kb_id,) if kb_id is not None else ()
        with self._connect(write=False) as conn:
            if has_cjk and self._has_trigram and len(q) >= 3:
                try:
                    rows = conn.execute(
                        "SELECT n.rel_path, n.slug, n.title, substr(n.content,1,400) AS excerpt, n.source_url, n.sha256, n.kb_id "
                        "FROM kb_notes_cjk_fts f JOIN kb_notes n ON f.rowid = n.id "
                        f"WHERE kb_notes_cjk_fts MATCH ?{scope_sql} ORDER BY bm25(kb_notes_cjk_fts) LIMIT ?",
                        (safe_q, *scope_params, lim),
                    ).fetchall()
                    if rows:
                        return [{**dict(r), "index_backend": "fts5_trigram"} for r in rows]
                except sqlite3.OperationalError:
                    pass
            try:
                rows = conn.execute(
                    "SELECT n.rel_path, n.slug, n.title, substr(n.content,1,400) AS excerpt, n.source_url, n.sha256, n.kb_id "
                    "FROM kb_notes_fts f JOIN kb_notes n ON f.rowid = n.id "
                    f"WHERE kb_notes_fts MATCH ?{scope_sql} ORDER BY bm25(kb_notes_fts) LIMIT ?",
                    (safe_q, *scope_params, lim),
                ).fetchall()
                if rows:
                    return [{**dict(r), "index_backend": "fts5_unicode61"} for r in rows]
            except sqlite3.OperationalError:
                pass
            esc = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            like = f"%{esc}%"
            like_scope = "kb_id = ? AND " if kb_id is not None else ""
            rows = conn.execute(
                "SELECT rel_path, slug, title, substr(content,1,400) AS excerpt, source_url, sha256, kb_id "
                f"FROM kb_notes WHERE {like_scope}(title LIKE ? ESCAPE '\\' OR content LIKE ? ESCAPE '\\') LIMIT ?",
                (*scope_params, like, like, lim),
            ).fetchall()
            return [{**dict(r), "index_backend": "like_fallback"} for r in rows]

    def save_diff_rule(self, before: str, after: str, *, domain: str = "general", rationale: str = "") -> Dict[str, Any]:
        key = hashlib.sha256(f"{domain}|{before}|{after}".encode("utf-8")).hexdigest()[:16]
        now = _now_iso()
        with self._connect() as conn:
            row = conn.execute("SELECT hits FROM wh_diff_rules WHERE rule_key = ?", (key,)).fetchone()
            if row:
                conn.execute(
                    "UPDATE wh_diff_rules SET hits = hits + 1, rationale=?, enabled=1, updated_at=? WHERE rule_key=?",
                    (rationale, now, key),
                )
            else:
                conn.execute(
                    "INSERT INTO wh_diff_rules(rule_key, domain_id, before_pat, after_pat, rationale, enabled, hits, updated_at) "
                    "VALUES (?,?,?,?,?,1,1,?)",
                    (key, domain, before, after, rationale, now),
                )
        return {"ok": True, "rule_key": key, "before": before, "after": after, "domain": domain}

    def list_diff_rules(self, *, domain: str = "", include_disabled: bool = False) -> List[Dict[str, Any]]:
        with self._connect(write=False) as conn:
            sql = "SELECT rule_key, domain_id AS domain, before_pat, after_pat, rationale, enabled, hits, updated_at FROM wh_diff_rules"
            clauses: List[str] = []
            params: List[Any] = []
            if domain:
                clauses.append("(domain_id = ? OR domain_id = 'general')")
                params.append(domain)
            if not include_disabled:
                clauses.append("enabled = 1")
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY hits DESC, updated_at DESC"
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

    def toggle_diff_rule(self, rule_key: str, *, enabled: bool) -> Dict[str, Any]:
        with self._connect() as conn:
            conn.execute("UPDATE wh_diff_rules SET enabled=?, updated_at=? WHERE rule_key=?", (1 if enabled else 0, _now_iso(), rule_key))
        return {"ok": True, "rule_key": rule_key, "enabled": enabled}

    def delete_diff_rule(self, rule_key: str) -> Dict[str, Any]:
        with self._connect() as conn:
            conn.execute("DELETE FROM wh_diff_rules WHERE rule_key=?", (rule_key,))
        return {"ok": True, "rule_key": rule_key, "deleted": True}

    def append_trail_event(self, doc_id: str, event_type: str, *, char_delta: int = 0, meta: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        now = _now_iso()
        meta_s = json.dumps(dict(meta or {}), ensure_ascii=False, sort_keys=True)
        with self._connect(write=True) as conn:
            prev = conn.execute("SELECT event_hash FROM origin_trail WHERE doc_id = ? ORDER BY id DESC LIMIT 1", (doc_id,)).fetchone()
            prev_h = str(prev["event_hash"]) if prev else "GENESIS"
            ev_h = hashlib.sha256(f"{prev_h}|{doc_id}|{event_type}|{char_delta}|{meta_s}|{now}".encode("utf-8")).hexdigest()[:24]
            conn.execute(
                "INSERT INTO origin_trail(doc_id, event_type, char_delta, prev_hash, event_hash, meta_json, created_at) VALUES (?,?,?,?,?,?,?)",
                (doc_id, event_type, int(char_delta), prev_h, ev_h, meta_s, now),
            )
        return {"ok": True, "doc_id": doc_id, "event_type": event_type, "prev_hash": prev_h, "event_hash": ev_h, "created_at": now}

    def get_trail(self, doc_id: str) -> List[Dict[str, Any]]:
        with self._connect(write=False) as conn:
            rows = conn.execute(
                "SELECT event_type, char_delta, prev_hash, event_hash, meta_json, created_at FROM origin_trail WHERE doc_id=? ORDER BY id ASC",
                (doc_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def record_audit_run(self, domain: str, passed: bool, blocking_count: int, summary: Mapping[str, Any]) -> None:
        raw_s = json.dumps(dict(summary), ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO wh_audit_runs(domain_id, passed, blocking_count, summary_json, created_at) VALUES (?,?,?,?,?)",
                (domain, 1 if passed else 0, int(blocking_count), raw_s, _now_iso()),
            )

    def record_telemetry(self, doc_id: str, platform: str, metrics: Mapping[str, Any], comments: Sequence[str] = ()) -> Dict[str, Any]:
        now = _now_iso()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO wh_telemetry(doc_id, platform, metrics_json, comments_json, recorded_at) VALUES (?,?,?,?,?)",
                (doc_id, platform, json.dumps(dict(metrics), ensure_ascii=False), json.dumps(list(comments), ensure_ascii=False), now),
            )
        return {"ok": True, "doc_id": doc_id, "platform": platform, "recorded_at": now}

    def list_telemetry(self, *, doc_id: str = "", platform: str = "", limit: int = 50) -> List[Dict[str, Any]]:
        with self._connect(write=False) as conn:
            sql = "SELECT doc_id, platform, metrics_json, comments_json, recorded_at FROM wh_telemetry"
            clauses, params = [], []
            if doc_id:
                clauses.append("doc_id = ?")
                params.append(doc_id)
            if platform:
                clauses.append("platform = ?")
                params.append(platform)
            if clauses:
                sql += " WHERE " + " AND ".join(clauses)
            sql += " ORDER BY id DESC LIMIT ?"
            params.append(max(1, int(limit)))
            out = []
            for r in conn.execute(sql, params).fetchall():
                out.append({
                    "doc_id": r["doc_id"],
                    "platform": r["platform"],
                    "metrics": json.loads(r["metrics_json"]),
                    "comments": json.loads(r["comments_json"]),
                    "recorded_at": r["recorded_at"],
                })
            return out

    def get_cached_doi(self, doi: str, *, max_age_days: int = 30) -> Optional[Dict[str, Any]]:
        norm = (doi or "").strip().lower()
        if not norm:
            return None
        with self._connect(write=False) as conn:
            row = conn.execute(
                "SELECT doi, title, year, retracted, pulled, notice_doi, source, checked_at FROM wh_cite_cache WHERE doi = ?",
                (norm,),
            ).fetchone()
            if not row:
                return None
            rec = dict(row)
            rec["retracted"] = bool(rec["retracted"])
            rec["pulled"] = bool(rec["pulled"])
            if not (rec["retracted"] or rec["pulled"]) and max_age_days > 0:
                try:
                    ts = _dt.datetime.strptime(str(rec["checked_at"]), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=_dt.timezone.utc)
                    if (_dt.datetime.now(_dt.timezone.utc) - ts).days > max_age_days:
                        return None
                except ValueError:
                    pass
            return rec

    def upsert_cached_doi(
        self,
        doi: str,
        *,
        title: str = "",
        year: int = 0,
        retracted: bool = False,
        pulled: bool = False,
        notice_doi: str = "",
        source: str = "live",
    ) -> None:
        norm = (doi or "").strip().lower()
        if not norm:
            return
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO wh_cite_cache(doi, title, year, retracted, pulled, notice_doi, source, checked_at) "
                "VALUES (?,?,?,?,?,?,?,?) "
                "ON CONFLICT(doi) DO UPDATE SET title=CASE WHEN excluded.title<>'' THEN excluded.title ELSE title END, "
                "year=CASE WHEN excluded.year>0 THEN excluded.year ELSE year END, "
                "retracted=MAX(retracted, excluded.retracted), pulled=MAX(pulled, excluded.pulled), "
                "notice_doi=CASE WHEN excluded.notice_doi<>'' THEN excluded.notice_doi ELSE notice_doi END, "
                "source=excluded.source, checked_at=excluded.checked_at",
                (norm, title, int(year or 0), 1 if retracted else 0, 1 if pulled else 0, notice_doi, source, _now_iso()),
            )


__all__ = ["WriteHubStore", "kb_dir_lock", "kb_root_id", "write_kb_note_atomic"]
