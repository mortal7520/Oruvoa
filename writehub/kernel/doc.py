"""Canonical Document IR: raw-offset->line mapping, protected spans, native dialogue spans, content-hash cache & SARIF/rdjsonl."""

from __future__ import annotations

import bisect
import hashlib
import math
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Mapping, Optional, Sequence, Set, Tuple

from .contracts import Diagnostic
from .manifest import resolve_home_dir

_FRONTMATTER_RE = re.compile(r"\A\ufeff?---\n[\s\S]*?\n---(?:\n|$)")
_HANZI_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9_'-]*")
_SENT_SPLIT_RE = re.compile(r"(?<=[。！？!?])|(?<=\.)\s+|\n+")
_DIALOGUE_RE = re.compile(r"“[^”\n]{1,600}”|「[^」\n]{1,600}」|『[^』\n]{1,600}』|(?<!\\)\"[^\"\n]{2,600}\"")

_FENCE_OPEN_RE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})[^\n]*$")
_SPAN_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("raw_html_block", re.compile(r"(?is)<(pre|code|script|style)\b[^>]*>[\s\S]*?</\1>")),
    ("indented_code", re.compile(r"(?m)(?:\A|\n[ \t]*\n)(?:(?: {4}|\t)(?![-*+] |\d+[.)] )[^\n]+(?:\n|$))+")),
    ("display_math", re.compile(r"\$\$[^$]{1,8000}\$\$|\\\[[\s\S]{1,8000}?\\\]")),
    ("inline_code", re.compile(r"`[^`\n]+`")),
    ("inline_math", re.compile(
        r"\\\([^\n]{1,400}?\\\)|"
        r"(?<!\\)\$(?!\s)(?:[^$\n]{1,400})(?<!\s)\$(?!\d)"
    )),
    ("latex_cmd", re.compile(r"\\(?:cite|citep|citet|ref|eqref|label|autoref|section|subsection|begin|end|bibitem)\*?(?:\[[^\]]*\])?\{[^}]+\}")),
    ("url", re.compile(r"https?://[^\s<>)\"']+")),
    ("md_link_dest", re.compile(r"\]\([^)\n]+\)")),
    ("placeholder", re.compile(r"\{\{[^{}\n]+\}\}|\{[A-Za-z0-9_.-]+\}|(?<!\d)%(?:\([A-Za-z0-9_]+\))?[#0\-+]?\d*(?:\.\d+)?[diouxXeEfFgGcrs%](?![A-Za-z0-9_])")),
    ("html_tag", re.compile(r"<[A-Za-z/!][^>\n]*>")),
)
_INLINE_MATH_OP_RE = re.compile(r"(?:[\\^_{}=<>+*/]|(?:[A-Za-z\u0370-\u03ff()]|(?<!\d)-).*-|^[A-Za-z0-9_]+$)")
_UNESCAPED_PIPE_RE = re.compile(r"(?<!\\)\|")
_TABLE_SEP_CELL_RE = re.compile(r"^:?-{1,}:?$")

_DOC_CACHE: "OrderedDict[str, DocumentIR]" = OrderedDict()
_DOC_CACHE_LOCK = threading.Lock()
_DOC_CACHE_SIZE = 128


@dataclass(frozen=True)
class ProtectedSpan:
    kind: str
    start: int
    end: int
    raw: str


@dataclass
class DocumentIR:
    raw_text: str
    body_start: int
    body_text: str
    masked_raw: str
    line_starts: Tuple[int, ...]
    spans: Tuple[ProtectedSpan, ...]
    dialogue_spans: Tuple[Tuple[int, int], ...]
    paragraphs: Tuple[Tuple[int, int, str], ...]
    metrics: Dict[str, float | int | str]
    ignore_directives: Dict[int, Set[str]] = field(default_factory=dict)
    ignore_blocks: Tuple[Tuple[int, int, FrozenSet[str]], ...] = ()
    _span_starts: Tuple[int, ...] = field(default=(), init=False, repr=False)
    _span_ends: Tuple[int, ...] = field(default=(), init=False, repr=False)

    def __post_init__(self) -> None:
        self._span_starts = tuple(sp.start for sp in self.spans)
        self._span_ends = tuple(sp.end for sp in self.spans)

    def offset_to_line(self, offset: int) -> int:
        pos = max(0, min(offset, len(self.raw_text)))
        return bisect.bisect_right(self.line_starts, pos)

    def is_protected(self, start: int, end: int) -> bool:
        if start < self.body_start:
            return True
        if not self._span_starts:
            return False
        if start == end:
            idx = bisect.bisect_left(self._span_starts, start)
            if idx > 0 and self._span_starts[idx - 1] < start < self._span_ends[idx - 1]:
                return True
            return False
        idx = bisect.bisect_right(self._span_starts, start)
        if idx > 0 and self._span_ends[idx - 1] > start:
            return True
        if idx < len(self._span_starts) and self._span_starts[idx] < end:
            return True
        return False

    def is_in_dialogue(self, start: int, end: int) -> bool:
        """True when [start, end) falls inside quoted character speech (“...”, 「...」, 『...』, or \"...\")."""
        for ds, de in self.dialogue_spans:
            if de <= start:
                continue
            if ds >= end:
                break
            if start >= ds and end <= de:
                return True
        return False

    def should_ignore(self, start: int, end: int, rule_id: str = "") -> bool:
        if self.is_protected(start, end):
            return True
        ln = self.offset_to_line(start)
        blocked = self.ignore_directives.get(ln)
        if blocked and ("*" in blocked or (bool(rule_id) and rule_id in blocked)):
            return True
        for bs, be, rules in self.ignore_blocks:
            if bs <= ln <= be and ("*" in rules or (bool(rule_id) and rule_id in rules)):
                return True
        return False


_DISABLE_LINE_RE = re.compile(r"<!--\s*writehub-(disable(?:-next-line)?|enable)(?:\s+([A-Za-z0-9_,.* -]+))?\s*-->", re.I)


def _line_starts(text: str) -> Tuple[int, ...]:
    starts = [0]
    idx = text.find("\n")
    while idx != -1:
        starts.append(idx + 1)
        idx = text.find("\n", idx + 1)
    return tuple(starts)


def _parse_ignore_directives(text: str, starts: Tuple[int, ...]) -> Tuple[Dict[int, Set[str]], Tuple[Tuple[int, int, FrozenSet[str]], ...]]:
    out: Dict[int, Set[str]] = {}
    blocks: List[Tuple[int, int, FrozenSet[str]]] = []
    lines = text.split("\n")
    total_lines = len(lines)
    open_blocks: Dict[str, int] = {}
    for m in _DISABLE_LINE_RE.finditer(text):
        ln = bisect.bisect_right(starts, m.start())
        verb = m.group(1).lower()
        raw_rules = (m.group(2) or "").strip()
        rules = {r.strip() for r in re.split(r"[\s,]+", raw_rules) if r.strip()} if raw_rules else {"*"}
        raw_ln = lines[ln - 1].strip() if 1 <= ln <= total_lines else ""
        if verb == "enable":
            targets = list(open_blocks) if "*" in rules else [r for r in rules if r in open_blocks]
            for r in targets:
                st_ln = open_blocks.pop(r)
                if ln > st_ln:
                    blocks.append((st_ln, ln - 1, frozenset({r})))
        elif verb == "disable-next-line":
            out.setdefault(ln + 1, set()).update(rules)
        elif raw_ln == m.group(0).strip():
            for r in rules:
                open_blocks.setdefault(r, ln)
        else:
            out.setdefault(ln, set()).update(rules)
    for r, st_ln in open_blocks.items():
        blocks.append((st_ln, total_lines + 1, frozenset({r})))
    return out, tuple(blocks)


def _scan_fenced_blocks(text: str, body_start: int) -> List[ProtectedSpan]:
    """Linear O(n) fenced code block scanner (eliminates quadratic regex backtracking on unclosed fences)."""
    spans: List[ProtectedSpan] = []
    pos = body_start
    n = len(text)
    open_start: Optional[int] = None
    open_char = ""
    open_len = 0
    while pos < n:
        nl = text.find("\n", pos)
        line_end = nl if nl != -1 else n
        line = text[pos:line_end]
        if open_start is None:
            m = _FENCE_OPEN_RE.match(line)
            if m:
                marker = m.group(1)
                if marker[0] != "`" or "`" not in line[m.end(1) :]:
                    open_start = pos
                    open_char = marker[0]
                    open_len = len(marker)
        else:
            stripped = line.lstrip(" \t")
            lead = len(line) - len(stripped)
            tail = stripped.rstrip(" \t")
            if lead <= 3 and tail and len(tail) >= open_len and all(ch == open_char for ch in tail):
                spans.append(ProtectedSpan(kind="fenced_code", start=open_start, end=line_end, raw=text[open_start:line_end]))
                open_start = None
        if nl == -1:
            break
        pos = nl + 1
    if open_start is not None:
        spans.append(ProtectedSpan(kind="fenced_code", start=open_start, end=n, raw=text[open_start:n]))
    return spans


def parse_gfm_table_row(line: str) -> List[str]:
    """Split a GFM table row preserving empty cells and escaped pipes (\\|)."""
    s = (line or "").strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith(r"\|"):
        s = s[:-1]
    cells = _UNESCAPED_PIPE_RE.split(s)
    return [c.replace(r"\|", "|").strip() for c in cells]


def is_gfm_table_sep(line: str) -> bool:
    """True when line is a valid GFM table delimiter row (e.g. | --- | :---: |)."""
    st = (line or "").strip()
    if "|" not in st or "-" not in st:
        return False
    cells = parse_gfm_table_row(st)
    return bool(cells) and all(bool(_TABLE_SEP_CELL_RE.fullmatch(c)) for c in cells)


def _is_table_data_line(line: str) -> bool:
    st = (line or "").strip()
    if not st or not _UNESCAPED_PIPE_RE.search(st):
        return False
    if re.match(r"^(?:#{1,6}\s|>|`{3,}|~{3,})", st):
        return False
    return True


def iter_markdown_blocks(text: str) -> List[Dict[str, Any]]:
    """Line-oriented Markdown block parser: fenced code, display math, GFM tables, headings, lists, blockquotes, paragraphs."""
    norm = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = norm.split("\n")
    n = len(lines)
    i = 0
    blocks: List[Dict[str, Any]] = []

    while i < n:
        ln = lines[i]
        st = ln.strip()
        if not st:
            i += 1
            continue

        # 1. Fenced code block (preserves internal blank lines and # comments)
        fm = _FENCE_OPEN_RE.match(ln)
        if fm and (fm.group(1)[0] != "`" or "`" not in ln[fm.end(1) :]):
            open_char = fm.group(1)[0]
            open_len = len(fm.group(1))
            lang = ln[fm.end(1) :].strip()
            raw_lines = [ln]
            body_lines: List[str] = []
            i += 1
            while i < n:
                cur = lines[i]
                raw_lines.append(cur)
                stripped = cur.lstrip(" \t")
                lead = len(cur) - len(stripped)
                tail = stripped.rstrip(" \t")
                if lead <= 3 and tail and len(tail) >= open_len and all(ch == open_char for ch in tail):
                    i += 1
                    break
                body_lines.append(cur)
                i += 1
            blocks.append({"kind": "code", "lang": lang, "content": "\n".join(body_lines), "raw": "\n".join(raw_lines)})
            continue

        # 2. Display math block ($$...$$ single-line or multi-line)
        if st.startswith("$$"):
            if st.endswith("$$") and len(st) > 4:
                blocks.append({"kind": "math", "content": st[2:-2].strip(), "raw": ln})
                i += 1
                continue
            raw_lines = [ln]
            inner_lines: List[str] = []
            first_rest = st[2:].strip()
            if first_rest:
                inner_lines.append(first_rest)
            i += 1
            closed = False
            while i < n:
                cur = lines[i]
                raw_lines.append(cur)
                cst = cur.strip()
                if cst.endswith("$$"):
                    before = cst[:-2].strip()
                    if before:
                        inner_lines.append(before)
                    i += 1
                    closed = True
                    break
                inner_lines.append(cur)
                i += 1
            if closed:
                blocks.append({"kind": "math", "content": "\n".join(inner_lines).strip(), "raw": "\n".join(raw_lines)})
                continue
            # Unclosed $$ -> fall through as paragraph
            blocks.append({"kind": "paragraph", "text": "\n".join(raw_lines).strip(), "raw": "\n".join(raw_lines)})
            continue

        # 3. ATX Heading
        hm = re.match(r"^(#{1,6})\s+(.+?)\s*#*$", st)
        if hm:
            blocks.append({"kind": "heading", "level": len(hm.group(1)), "text": hm.group(2).strip(), "raw": ln})
            i += 1
            continue

        # 4. GFM Table (header + delimiter row + data rows; stops immediately at non-table lines like headings)
        if i + 1 < n and _is_table_data_line(ln) and is_gfm_table_sep(lines[i + 1]):
            raw_lines = [ln, lines[i + 1]]
            headers = parse_gfm_table_row(ln)
            data_rows: List[List[str]] = []
            i += 2
            while i < n and _is_table_data_line(lines[i]):
                raw_lines.append(lines[i])
                data_rows.append(parse_gfm_table_row(lines[i]))
                i += 1
            ncols = max([len(headers)] + [len(r) for r in data_rows])
            headers = headers + [""] * (ncols - len(headers))
            norm_rows = [r + [""] * (ncols - len(r)) for r in data_rows]
            blocks.append({"kind": "table", "headers": headers, "rows": norm_rows, "raw": "\n".join(raw_lines)})
            continue

        # 5. Blockquote
        if re.match(r"^[ \t]{0,3}>", ln):
            raw_lines = []
            q_lines: List[str] = []
            while i < n and re.match(r"^[ \t]{0,3}>", lines[i]):
                raw_lines.append(lines[i])
                q_lines.append(re.sub(r"^[ \t]{0,3}>\s?", "", lines[i]).strip())
                i += 1
            blocks.append({"kind": "blockquote", "lines": q_lines, "raw": "\n".join(raw_lines)})
            continue

        # 6. List (bullet or ordered)
        lm = re.match(r"^[ \t]*(?:([-*+])|(\d+)\.)\s+(.+)$", ln)
        if lm:
            ordered = lm.group(2) is not None
            raw_lines = []
            items: List[str] = []
            pat = re.compile(r"^[ \t]*\d+\.\s+(.+)$") if ordered else re.compile(r"^[ \t]*[-*+]\s+(.+)$")
            while i < n and (m := pat.match(lines[i])):
                raw_lines.append(lines[i])
                items.append(m.group(1).strip())
                i += 1
            blocks.append({"kind": "list", "ordered": ordered, "items": items, "raw": "\n".join(raw_lines)})
            continue

        # 7. Paragraph (stops before blank line, fence, heading, table, blockquote, list, or $$)
        raw_lines = [ln]
        i += 1
        while i < n:
            nxt = lines[i]
            nst = nxt.strip()
            if not nst:
                break
            if _FENCE_OPEN_RE.match(nxt) or nst.startswith("$$") or re.match(r"^#{1,6}\s+", nst) or re.match(r"^[ \t]{0,3}>", nxt) or re.match(r"^[ \t]*(?:[-*+]|\d+\.)\s+", nxt):
                break
            if i + 1 < n and _is_table_data_line(nxt) and is_gfm_table_sep(lines[i + 1]):
                break
            raw_lines.append(nxt)
            i += 1
        blocks.append({"kind": "paragraph", "text": "\n".join(raw_lines).strip(), "raw": "\n".join(raw_lines)})

    return blocks


def _scan_table_and_blockquote_spans(text: str, body_start: int, overlaps_fn: Any) -> List[ProtectedSpan]:
    """Scan GFM table blocks and blockquote blocks outside already-protected fenced code spans."""
    spans: List[ProtectedSpan] = []
    pos = body_start
    n = len(text)
    line_records: List[Tuple[int, int, str]] = []
    while pos < n:
        nl = text.find("\n", pos)
        end = nl if nl != -1 else n
        line_records.append((pos, end, text[pos:end]))
        if nl == -1:
            break
        pos = nl + 1

    i = 0
    total = len(line_records)
    while i < total:
        ls, le, ln = line_records[i]
        if overlaps_fn(ls, le):
            i += 1
            continue
        if i + 1 < total and _is_table_data_line(ln) and is_gfm_table_sep(line_records[i + 1][2]) and not overlaps_fn(line_records[i + 1][0], line_records[i + 1][1]):
            tbl_start = ls
            tbl_end = line_records[i + 1][1]
            i += 2
            while i < total and _is_table_data_line(line_records[i][2]) and not overlaps_fn(line_records[i][0], line_records[i][1]):
                tbl_end = line_records[i][1]
                i += 1
            spans.append(ProtectedSpan(kind="md_table", start=tbl_start, end=tbl_end, raw=text[tbl_start:tbl_end]))
            continue
        if re.match(r"^[ \t]{0,3}>", ln):
            bq_start = ls
            bq_end = le
            i += 1
            while i < total and re.match(r"^[ \t]{0,3}>", line_records[i][2]) and not overlaps_fn(line_records[i][0], line_records[i][1]):
                bq_end = line_records[i][1]
                i += 1
            spans.append(ProtectedSpan(kind="blockquote", start=bq_start, end=bq_end, raw=text[bq_start:bq_end]))
            continue
        i += 1
    return spans


def _collect_spans(text: str, body_start: int) -> Tuple[ProtectedSpan, ...]:
    found: List[ProtectedSpan] = _scan_fenced_blocks(text, body_start)
    occ_starts: List[int] = [sp.start for sp in found]
    occ_ends: List[int] = [sp.end for sp in found]

    def _overlaps(a: int, b: int) -> bool:
        idx = bisect.bisect_right(occ_starts, a)
        if idx > 0 and occ_ends[idx - 1] > a:
            return True
        if idx < len(occ_starts) and occ_starts[idx] < b:
            return True
        return False

    def _insert(a: int, b: int) -> None:
        idx = bisect.bisect_left(occ_starts, a)
        occ_starts.insert(idx, a)
        occ_ends.insert(idx, b)

    for sp in _scan_table_and_blockquote_spans(text, body_start, _overlaps):
        if sp.end > sp.start and not _overlaps(sp.start, sp.end):
            _insert(sp.start, sp.end)
            found.append(sp)

    for kind, pat in _SPAN_PATTERNS:
        for m in pat.finditer(text, body_start):
            s, e = m.start(), m.end()
            if e <= s or _overlaps(s, e):
                continue
            raw = m.group(0)
            if kind == "inline_math" and raw.startswith("$") and raw.endswith("$"):
                if not _INLINE_MATH_OP_RE.search(raw[1:-1]):
                    continue
            _insert(s, e)
            found.append(ProtectedSpan(kind=kind, start=s, end=e, raw=raw))
    found.sort(key=lambda sp: sp.start)
    return tuple(found)


def _collect_dialogue_spans(masked_raw: str, body_start: int) -> Tuple[Tuple[int, int], ...]:
    out: List[Tuple[int, int]] = []
    for m in _DIALOGUE_RE.finditer(masked_raw, body_start):
        out.append((m.start(), m.end()))
    return tuple(out)


def _mask_preserving_newlines(raw: str, body_start: int, spans: Sequence[ProtectedSpan]) -> str:
    chars = list(raw)
    for i in range(body_start):
        if chars[i] != "\n":
            chars[i] = " "
    for sp in spans:
        for i in range(sp.start, sp.end):
            if chars[i] != "\n":
                chars[i] = " "
    return "".join(chars)


def is_pure_english_paragraph(para: str) -> bool:
    if not para or _HANZI_RE.search(para):
        return False
    return bool(_LATIN_WORD_RE.search(para))


def clean_xml_text(raw: str) -> str:
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", raw or "")


def strip_frontmatter(text: str) -> str:
    norm = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    m = _FRONTMATTER_RE.match(norm)
    return norm[m.end() :] if m else norm


def parse_document(text: str) -> DocumentIR:
    """Single-pass canonical parser with content-hash LRU cache, protected spans & native dialogue spans."""
    norm = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    cache_key = f"{len(norm)}:{hashlib.blake2s(norm.encode('utf-8', errors='replace'), digest_size=12).hexdigest()}"
    with _DOC_CACHE_LOCK:
        hit = _DOC_CACHE.get(cache_key)
        if hit is not None and hit.raw_text == norm:
            _DOC_CACHE.move_to_end(cache_key)
            return hit

    starts = _line_starts(norm)
    fm = _FRONTMATTER_RE.match(norm)
    body_start = fm.end() if fm else 0
    spans = _collect_spans(norm, body_start)
    masked = _mask_preserving_newlines(norm, body_start, spans)
    dialogue = _collect_dialogue_spans(masked, body_start)
    ignores, ignore_blocks = _parse_ignore_directives(norm, starts)

    paras: List[Tuple[int, int, str]] = []
    for pm in re.finditer(r"(?:[^\n]+(?:\n(?!\s*\n)[^\n]+)*)", norm[body_start:]):
        ps, pe = body_start + pm.start(), body_start + pm.end()
        ptxt = pm.group(0).strip()
        if ptxt:
            paras.append((ps, pe, ptxt))

    body_masked = masked[body_start:]
    hanzi_n = len(_HANZI_RE.findall(body_masked))
    latin_n = len(_LATIN_WORD_RE.findall(body_masked))
    sents = [s.strip() for s in _SENT_SPLIT_RE.split(body_masked) if len(s.strip()) >= 4]
    sent_lens = [len(s) for s in sents]
    sc = len(sent_lens)
    mean_sl = round(sum(sent_lens) / sc, 2) if sc else 0.0
    cv = 0.0
    if sc >= 2 and mean_sl > 0:
        var = sum((x - mean_sl) ** 2 for x in sent_lens) / (sc - 1)
        cv = round(math.sqrt(var) / mean_sl, 3)

    if hanzi_n > 0 and latin_n > 0:
        lang = "zh" if hanzi_n >= latin_n * 0.6 else "mixed"
    elif hanzi_n > 0:
        lang = "zh"
    elif latin_n > 0:
        lang = "en"
    else:
        lang = "other"

    dialogue_chars = sum(e - s for s, e in dialogue)
    body_chars = max(1, len(norm) - body_start)
    metrics: Dict[str, float | int | str] = {
        "chars": len(norm),
        "hanzi_count": hanzi_n,
        "word_count": latin_n,
        "paragraph_count": len(paras),
        "sentence_count": sc,
        "sentence_mean": mean_sl,
        "sentence_cv": cv,
        "language": lang,
        "protected_spans": len(spans),
        "dialogue_spans": len(dialogue),
        "dialogue_ratio": round(dialogue_chars / body_chars, 3),
    }
    ir = DocumentIR(
        raw_text=norm,
        body_start=body_start,
        body_text=norm[body_start:],
        masked_raw=masked,
        line_starts=starts,
        spans=spans,
        dialogue_spans=dialogue,
        paragraphs=tuple(paras),
        metrics=metrics,
        ignore_directives=ignores,
        ignore_blocks=ignore_blocks,
    )
    with _DOC_CACHE_LOCK:
        _DOC_CACHE[cache_key] = ir
        if len(_DOC_CACHE) > _DOC_CACHE_SIZE:
            _DOC_CACHE.popitem(last=False)
    return ir


def load_user_dictionary(
    *,
    project_dir: Optional[Path] = None,
    extra_terms: Sequence[str] = (),
) -> Set[str]:
    terms: Set[str] = {str(t).strip() for t in extra_terms if str(t).strip()}
    candidates: List[Path] = [
        resolve_home_dir() / "local" / "dictionary.txt",
        resolve_home_dir() / "local" / ".harper-dictionary.txt",
    ]
    if project_dir is not None:
        pd = Path(project_dir)
        candidates.extend([pd / ".writehub-dict.txt", pd / ".harper-dictionary.txt"])
    for fp in candidates:
        if not fp.is_file():
            continue
        try:
            for ln in fp.read_text(encoding="utf-8-sig").splitlines():
                s = ln.strip()
                if s and not s.startswith("#"):
                    terms.add(s)
        except OSError:
            continue
    return terms


def _safe_pos_int(val: object, default: int = 1) -> int:
    try:
        return max(1, int(str(val).split(":", 1)[0]))
    except (TypeError, ValueError):
        return default


_UNSAFE_USER_REGEX_RE = re.compile(r"\\[1-9]|\(\?[=!<]|\([^)]*[+*{][^)]*\)[+*{?]|\([^)]*\|[^)]*\)[+*{]")
_UNBOUNDED_QUANT_RE = re.compile(r"(?<!\\)(?:[*+]|\{\d+,\s*\})")


def _has_nested_quantified_group(p: str) -> bool:
    stack: List[bool] = []
    esc = False
    in_class = False
    i = 0
    n = len(p)
    while i < n:
        ch = p[i]
        if esc:
            esc = False
        elif ch == "\\":
            esc = True
        elif in_class:
            if ch == "]":
                in_class = False
        elif ch == "[":
            in_class = True
        elif ch == "(":
            if stack:
                stack[-1] = True
            stack.append(False)
        elif ch == ")":
            if stack:
                had_complex = stack.pop()
                if had_complex and i + 1 < n and p[i + 1] in ("+", "*", "{"):
                    return True
                if had_complex and stack:
                    stack[-1] = True
        elif ch in ("|", "+", "*", "{") and stack:
            stack[-1] = True
        i += 1
    return False


def compile_safe_user_regex(pattern: str, flags: int = 0) -> re.Pattern[str]:
    p = str(pattern or "")
    if not p or len(p) > 200:
        raise ValueError("Custom regex pattern must be 1..200 chars.")
    if _UNSAFE_USER_REGEX_RE.search(p) or _has_nested_quantified_group(p) or len(_UNBOUNDED_QUANT_RE.findall(p)) >= 2:
        raise ValueError("Unsafe regex pattern rejected by ReDoS guard.")
    try:
        return re.compile(p, flags)
    except re.error as exc:
        raise ValueError(f"Invalid regex pattern: {exc}") from exc


def format_diagnostics_sarif(
    findings: Sequence[Mapping[str, Any] | Diagnostic],
    *,
    uri: str = "draft.md",
    tool_version: str = "9.0.0",
) -> Dict[str, object]:
    sev_map = {"blocking": "error", "review_required": "warning", "advisory": "note", "info": "note"}
    results: List[Dict[str, object]] = []
    rules_seen: Dict[str, Dict[str, object]] = {}
    for item in findings:
        f = item.to_dict() if isinstance(item, Diagnostic) else item
        rid = str(f.get("rule") or f.get("code") or "writehub.rule")
        eng = str(f.get("engine") or "writehub")
        full_id = f"{eng}/{rid}" if "/" not in rid else rid
        lvl = sev_map.get(str(f.get("severity") or "advisory").lower(), "note")
        ln = _safe_pos_int(f.get("line"), 1)
        col = _safe_pos_int(f.get("column"), 1)
        if full_id not in rules_seen:
            rules_seen[full_id] = {"id": full_id, "shortDescription": {"text": f"{eng}: {rid}"}}
        results.append({
            "ruleId": full_id,
            "level": lvl,
            "message": {"text": str(f.get("message") or rid)},
            "locations": [{
                "physicalLocation": {
                    "artifactLocation": {"uri": uri},
                    "region": {"startLine": ln, "startColumn": col},
                }
            }],
        })
    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {"name": "WriteHub", "version": tool_version, "rules": list(rules_seen.values())}},
            "results": results,
        }],
    }


def format_diagnostics_rdjsonl(findings: Sequence[Mapping[str, Any] | Diagnostic], *, path: str = "draft.md") -> str:
    import json

    sev_map = {"blocking": "ERROR", "review_required": "WARNING", "advisory": "INFO", "info": "INFO"}
    lines: List[str] = []
    for item in findings:
        f = item.to_dict() if isinstance(item, Diagnostic) else item
        ln = _safe_pos_int(f.get("line"), 1)
        col = _safe_pos_int(f.get("column"), 1)
        rec = {
            "message": f"[{f.get('engine') or 'writehub'}/{f.get('rule') or f.get('code') or 'rule'}] {f.get('message') or ''}".strip(),
            "location": {"path": path, "range": {"start": {"line": ln, "column": col}}},
            "severity": sev_map.get(str(f.get("severity") or "advisory").lower(), "INFO"),
        }
        lines.append(json.dumps(rec, ensure_ascii=False))
    return "\n".join(lines) + ("\n" if lines else "")


__all__ = [
    "DocumentIR",
    "ProtectedSpan",
    "clean_xml_text",
    "compile_safe_user_regex",
    "format_diagnostics_rdjsonl",
    "format_diagnostics_sarif",
    "is_gfm_table_sep",
    "is_pure_english_paragraph",
    "iter_markdown_blocks",
    "load_user_dictionary",
    "parse_document",
    "parse_gfm_table_row",
    "strip_frontmatter",
]
