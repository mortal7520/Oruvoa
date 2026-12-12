"""Comprehensive regression tests verifying all 44 findings from the gpt-6.3-astra adversarial review."""

from __future__ import annotations

import base64
import email.utils
import http.client
import io
import json
import os
import sqlite3
import tempfile
import threading
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest import mock

from scripts.sync_clients import upsert_codex_toml_mcp
from writehub.connectors.publish_oss import compile_typst, markdown_to_typst
from writehub.connectors.registry import find_binary
from writehub.kernel.arch_audit import run_arch_audit
from writehub.kernel.doc import iter_markdown_blocks, parse_document, parse_gfm_table_row
from writehub.kernel.manifest import (
    get_slot_provider,
    load_local_overrides,
    set_module_state,
    swap_slot_provider,
    temporary_disabled_modules,
    verify_modules,
)
from writehub.kernel.store import WriteHubStore, kb_root_id
from writehub.stages.craft.cn_lint import lint_cn_and_vertical
from writehub.stages.craft.cn_polish import polish_text
from writehub.stages.craft.editorial import run_editorial_playbook
from writehub.stages.craft.evolve_rewrite import pareto_rank_candidates, run_gepa_evolution
from writehub.stages.craft.voice_span import reconcile_span_edits
from writehub.stages.intake.capture import capture_to_kb
from writehub.stages.knowledge.kb import expand_partials, ingest_note, query_kb, reindex_kb
from writehub.stages.longform.narrative import build_revision_pages
from writehub.stages.publish.derive_views import build_syndication_feeds
from writehub.stages.publish.draftbox import prepare_draftbox
from writehub.stages.publish.epub3 import compile_epub3
from writehub.stages.publish.redline_docx import build_docx, build_redline_docx
from writehub.stages.publish.telemetry import analyze_publish_telemetry, record_publish_telemetry
from writehub.stages.truth.cite_check import verify_bibliography
from writehub.stages.truth.fact_verify import check_bound_prose_drift, compile_data_bound_prose, verify_claims
from writehub.surfaces.facade import WriteHubService
from writehub.surfaces.http_server import create_http_server
from writehub.surfaces.lsp_server import handle_lsp_message
from writehub.surfaces.mcp_server import handle_jsonrpc_request


def _docx_extract_accept_reject(docx_bytes: bytes) -> tuple[str, str]:
    """Extract full accepted-changes text and rejected-changes text from OOXML word/document.xml."""
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    accepted: list[str] = []
    rejected: list[str] = []
    for p in root.findall(".//w:body/w:p", ns):
        a_parts: list[str] = []
        r_parts: list[str] = []
        for child in p:
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "r":
                txt = "".join(t.text or "" for t in child.findall(".//w:t", ns))
                a_parts.append(txt)
                r_parts.append(txt)
            elif tag == "ins":
                txt = "".join(t.text or "" for t in child.findall(".//w:t", ns))
                a_parts.append(txt)
            elif tag == "del":
                txt = "".join(t.text or "" for t in child.findall(".//w:delText", ns))
                r_parts.append(txt)
        accepted.append("".join(a_parts))
        rejected.append("".join(r_parts))
    return "\n\n".join(accepted), "\n\n".join(rejected)


class AstraRegressionsTest(unittest.TestCase):
    # --- P0-01: Never overwrite manually edited KB notes on duplicate re-ingest ---
    def test_p0_01_reingest_preserves_human_annotated_note(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            kb = Path(td)
            r1 = ingest_note(kb, title="Weekly Report", content="原始报告")
            note_p = Path(r1["path"])
            annotated = note_p.read_text(encoding="utf-8") + "\n\n## 人工批注\n保留这条重要结论。\n"
            note_p.write_text(annotated, encoding="utf-8")

            r2 = ingest_note(kb, title="Weekly Report", content="原始报告")
            self.assertNotEqual(r2["path"], r1["path"])
            self.assertIn("人工批注", note_p.read_text(encoding="utf-8"))
            self.assertEqual(r2.get("preserved_existing"), str(note_p))

            # Same check via capture_to_kb path
            c1 = capture_to_kb("采集正文", kb, kind="note", title="Cap Note")
            cap_p = Path(c1["note_path"])
            cap_p.write_text(cap_p.read_text(encoding="utf-8") + "\n人工补充。\n", encoding="utf-8")
            c2 = capture_to_kb("采集正文", kb, kind="note", title="Cap Note")
            self.assertNotEqual(c2["note_path"], c1["note_path"])
            self.assertIn("人工补充", cap_p.read_text(encoding="utf-8"))

    # --- P0-02: Redline DOCX preserves Greek, accented Latin, kana, hangul, emoji losslessly ---
    def test_p0_02_redline_docx_unicode_lossless_roundtrip(self) -> None:
        orig = "公式 α=1 与 café 以及 かな 한글 😀"
        rev = "公式 β=1 与 naïve 以及 カナ 한국어 🚀"
        rl = build_redline_docx(orig, rev)
        self.assertTrue(rl["ok"])
        self.assertGreater(rl["revisions_count"], 0)
        raw = base64.b64decode(rl["docx_base64"])
        accepted, rejected = _docx_extract_accept_reject(raw)
        self.assertEqual(accepted, rev)
        self.assertEqual(rejected, orig)

    # --- P0-03 & P1-18: Unified GFM table parser (empty cells, escaped pipes, trailing headings) & fenced code ---
    def test_p0_03_and_p1_18_tables_and_fenced_code_in_docx_epub_typst(self) -> None:
        self.assertEqual(parse_gfm_table_row("|| 100 |"), ["", "100"])
        self.assertEqual(parse_gfm_table_row(r"| a \| b | c |"), ["a | b", "c"])

        md = (
            "# 章节一\n\n"
            "| 姓名 | 金额 |\n"
            "| --- | --- |\n"
            "|| 100 |\n"
            "| 张三 | 200 |\n"
            "### 审核说明\n\n"
            "```python\n"
            "# 初始化注释不是章节\n"
            "x = 1\n\n"
            "print(x)\n"
            "```\n"
        )
        blocks = iter_markdown_blocks(md)
        kinds = [b["kind"] for b in blocks]
        self.assertEqual(kinds, ["heading", "table", "heading", "code"])
        self.assertEqual(blocks[1]["rows"][0], ["", "100"])
        self.assertEqual(blocks[2]["text"], "审核说明")
        self.assertIn("print(x)", blocks[3]["content"])

        # DOCX preserves empty cell AND trailing heading
        dx = build_docx(md, title="TableDoc")
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(dx["docx_base64"]))) as zf:
            xml_txt = zf.read("word/document.xml").decode("utf-8")
        self.assertIn("审核说明", xml_txt)
        self.assertIn("<w:tc><w:p><w:r>", xml_txt)

        # EPUB preserves empty cell, trailing heading, single chapter (no false split on # 初始化), single <pre><code>
        ep = compile_epub3(md, title="Book")
        self.assertEqual(ep["chapters_count"], 1)
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(ep["epub_base64"]))) as zf:
            ch1 = zf.read("OEBPS/ch001.xhtml").decode("utf-8")
        self.assertIn("<td></td><td>100</td>", ch1)
        self.assertIn("<h3>审核说明</h3>", ch1)
        self.assertEqual(ch1.count("<pre><code>"), 1)
        self.assertIn("print(x)", ch1)

        # Typst preserves empty cell, trailing heading, and intact code block with blank line
        typ = markdown_to_typst(md, title="Book")
        self.assertIn("[], [100]", typ)
        self.assertIn("=== 审核说明", typ)
        self.assertIn("x = 1\n\nprint(x)", typ)

    # --- P0-04: Draftbox fails closed when Wenyan returns ok=False, never clobbering existing index.html ---
    def test_p0_04_draftbox_fail_closed_preserves_existing_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            od = Path(td)
            existing = od / "index.html"
            existing.write_text("<html><body>GOOD_EXISTING_PAGE</body></html>", encoding="utf-8")
            with mock.patch("writehub.stages.publish.draftbox.render_wenyan", return_value={"ok": False, "status": "error", "error": "wenyan crashed"}):
                res_cf = prepare_draftbox("Launch", "# Body", target="cf_pages_bundle", out_dir=od)
                res_wx = prepare_draftbox("Launch", "# Body", target="wechat_clipboard", out_dir=od)
            self.assertFalse(res_cf["ok"])
            self.assertFalse(res_wx["ok"])
            self.assertEqual(existing.read_text(encoding="utf-8"), "<html><body>GOOD_EXISTING_PAGE</body></html>")

    # --- P1-01..P1-05 & P2-07: Document IR, span lock, polish, glossary, GEPA, Editorial->Redline ---
    def test_p1_01_to_p1_05_ir_and_craft_pipeline(self) -> None:
        # P1-01: zero-length insertion inside locked span and frontmatter rejected
        src = "---\ntitle: A\n---\nValue $x$ end."
        dollar_inner = src.index("$x$") + 2
        res_ins = reconcile_span_edits(src, [{"start": dollar_inner, "end": dollar_inner, "replacement": "y"}], raise_on_conflict=False)
        self.assertFalse(res_ins["passed"])
        res_fm = reconcile_span_edits(src, [{"start": 4, "end": 4, "replacement": "X"}], raise_on_conflict=False)
        self.assertFalse(res_fm["passed"])

        # P1-02: tables, blockquotes, and $x - y$ preserved byte-for-byte in balanced mode
        doc = "我们用Python测试 $x  -  y$。\n\n| 型号A | 值 |\n| --- | --- |\n| 型号A | 1 |\n\n>  原始引文型号A\n"
        pl = polish_text(doc, mode="balanced", use_oss=False)
        self.assertTrue(pl["ok"] and pl["invariants_verified"])
        self.assertIn("我们用 Python 测试", pl["polished_text"])
        self.assertIn("$x  -  y$", pl["polished_text"])
        self.assertIn("| 型号A | 1 |", pl["polished_text"])
        self.assertIn(">  原始引文型号A", pl["polished_text"])

        # P1-03: overlapping glossary terms (WriteHub & Write) must NOT trigger rollback
        with tempfile.TemporaryDirectory() as td:
            pdir = Path(td)
            (pdir / ".writehub-dict.txt").write_text("WriteHub\nWrite\n", encoding="utf-8")
            pl_ud = polish_text("总而言之，使用WriteHub完成测试。", mode="full", use_oss=False, project_dir=pdir)
            self.assertTrue(pl_ud["ok"], pl_ud)
            self.assertIn("WriteHub", pl_ud["polished_text"])

        # P1-04: GEPA rejects candidates that delete math/code or alter Chinese-adjacent numbers
        draft = "实测延迟为12ms，满足 $E = mc^2$。"
        with mock.patch("writehub.stages.craft.evolve_rewrite.call_local_llm", return_value={"ok": True, "content": "实测延迟为99ms，更加流畅。"}):
            gepa = run_gepa_evolution(draft, evidence_text="实测延迟为12ms。", use_local_llm=True, rounds=1)
        self.assertEqual(gepa["best_text"], draft)
        self.assertEqual(gepa["recommended_label"], "orig")

        # Also verify pareto_rank_candidates flags broken candidate when source_text has protected math
        pr = pareto_rank_candidates(
            [{"label": "broken", "text": "实测延迟为99ms。"}],
            source_text=draft,
            evidence_text="实测延迟为12ms。",
        )
        self.assertTrue(pr["all_candidates_failed_gate"])
        self.assertFalse(pr["candidates"][0]["invariants_preserved"])

        # P1-05: Editorial legal_playbook passes exact spans so Redline modifies the 2nd (non-negated) match
        contract = "No unlimited liability.\nThe vendor accepts unlimited liability."
        ed = run_editorial_playbook(contract, "legal_playbook")
        self.assertTrue(ed["redline_edits"])
        self.assertGreater(ed["redline_edits"][0]["start"], 20)
        rl_c = build_redline_docx(contract, edits=ed["redline_edits"])
        self.assertTrue(rl_c["ok"])
        acc, rej = _docx_extract_accept_reject(base64.b64decode(rl_c["docx_base64"]))
        self.assertIn("No unlimited liability.", acc)
        self.assertNotIn("vendor accepts unlimited liability", acc)
        self.assertEqual(rej, contract)
        # Ambiguous un-anchored duplicate target returns conflict error instead of silently editing wrong match
        amb = build_redline_docx(contract, edits=[{"target": "unlimited liability", "replacement": "capped"}])
        self.assertFalse(amb["ok"])

    # --- P1-06..P1-10: KB isolation, reindex prune, concurrent index.md, SQLite migration, nested include ---
    def test_p1_06_to_p1_10_kb_sqlite_concurrency_and_includes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kb_a, kb_b = root / "kb_a", root / "kb_b"
            st = WriteHubStore(root / "shared.db")

            # P1-06: Two KBs with identical rel_path stay strictly isolated
            ingest_note(kb_a, title="Report", content="AlphaQuantum metric is 42ms.", store=st)
            ingest_note(kb_b, title="Report", content="BetaPhoton metric is 88ms.", store=st)
            qa = query_kb(kb_a, "BetaPhoton", store=st)
            qb = query_kb(kb_b, "BetaPhoton", store=st)
            self.assertEqual(len(qa["hits"]), 0)
            self.assertEqual(len(qb["hits"]), 1)

            # P1-07: reindex_kb prunes deleted notes even when KB becomes empty
            for md in list((kb_b / "sources").glob("*.md")):
                md.unlink()
            re_res = reindex_kb(kb_b, st)
            self.assertEqual(re_res["indexed"], 0)
            self.assertGreaterEqual(re_res["pruned"], 1)
            self.assertEqual(len(st.search_kb_fts("BetaPhoton", kb_id=kb_root_id(kb_b))), 0)

            # P1-08: Concurrent ingests into one KB do not lose index.md entries
            kb_c = root / "kb_c"
            ths = [threading.Thread(target=ingest_note, args=(kb_c,), kwargs={"title": f"Topic {i}", "content": f"Body {i}", "store": st}) for i in range(8)]
            for t in ths:
                t.start()
            for t in ths:
                t.join()
            idx_txt = (kb_c / "index.md").read_text(encoding="utf-8")
            for i in range(8):
                self.assertIn(f"[[topic-{i}]]", idx_txt)

            # P1-09: Legacy v8 DB (no kb_id, user_version=0, partial FTS without rebuild) migrates cleanly
            leg_db = root / "legacy_v8.db"
            c = sqlite3.connect(str(leg_db))
            c.execute("CREATE TABLE kb_notes (id INTEGER PRIMARY KEY AUTOINCREMENT, rel_path TEXT UNIQUE NOT NULL, slug TEXT NOT NULL, title TEXT NOT NULL, content TEXT NOT NULL, source_url TEXT NOT NULL DEFAULT '', sha256 TEXT NOT NULL DEFAULT '', updated_at TEXT NOT NULL)")
            c.execute("INSERT INTO kb_notes(rel_path, slug, title, content, updated_at) VALUES ('a.md','a','Legacy','量子调度延迟测试','2026-01-01T00:00:00Z')")
            c.execute("CREATE VIRTUAL TABLE kb_notes_fts USING fts5(rel_path, slug, title, content, content='kb_notes', content_rowid='id')")
            c.commit()
            c.close()
            migrated = WriteHubStore(leg_db)
            hits_m = migrated.search_kb_fts("量子调度", kb_id="")
            self.assertEqual(len(hits_m), 1)
            with migrated._connect(write=False) as mc:
                self.assertGreaterEqual(int(mc.execute("PRAGMA user_version").fetchone()[0]), 2)

            # P1-10: Nested missing include and cycle propagate ok=False to top level
            kb_inc = root / "kb_inc"
            kb_inc.mkdir()
            (kb_inc / "b.md").write_text("B includes {{include:missing_c.md}}", encoding="utf-8")
            res_miss = expand_partials("Top {{include:b.md}}", kb_inc)
            self.assertFalse(res_miss["ok"])
            self.assertIn("missing_c.md", res_miss["missing"])

            (kb_inc / "x.md").write_text("X -> {{include:y.md}}", encoding="utf-8")
            (kb_inc / "y.md").write_text("Y -> {{include:x.md}}", encoding="utf-8")
            res_cyc = expand_partials("Start {{include:x.md}}", kb_inc)
            self.assertFalse(res_cyc["ok"])
            self.assertIn("include_cycle", res_cyc.get("error", ""))

    # --- P1-11..P1-14: Truth exact status codes, no topic-free match, bound drift, offline cite status ---
    def test_p1_11_to_p1_14_truth_and_citations(self) -> None:
        # P1-11: HTTP 200 vs HTTP 201 must CONTRADICT (not pass 2% rel_tol)
        v_http = verify_claims("The endpoint returned HTTP 200.", "The endpoint returned HTTP 201.")
        self.assertFalse(v_http["passed"])
        self.assertEqual(v_http["counts"]["CONTRADICTED"], 1)

        # P1-12: Unrelated topic with identical number must NOT become SUPPORTED
        v_unrel = verify_claims("数据库备份耗时 12 秒。", "运动员完成比赛用时 12 秒。")
        self.assertFalse(v_unrel["passed"])
        self.assertEqual(v_unrel["counts"]["SUPPORTED"], 0)

        # P1-13: Data binding drift catches 12 -> 120 even though '12' is a substring of '120'
        with tempfile.TemporaryDirectory() as td:
            bdir = Path(td)
            (bdir / "metrics.json").write_text(json.dumps({"sec": 12}), encoding="utf-8")
            comp = compile_data_bound_prose("耗时 {{json:metrics.json#sec}} 秒。", base_dir=bdir)
            self.assertEqual(comp["rendered_text"], "耗时 12 秒。")
            ok_d = check_bound_prose_drift("耗时 12 秒。", comp["bindings"], base_dir=bdir)
            self.assertTrue(ok_d["passed"])
            bad_d = check_bound_prose_drift("耗时 120 秒。", comp["bindings"], base_dir=bdir)
            self.assertFalse(bad_d["passed"])

        # P1-14: Offline uncached DOI exposes distinct verification_status='unverified_offline' & all_verified=False
        cite = verify_bibliography("10.1234/uncached-offline-doi", verify_live=False)
        self.assertEqual(cite["verified_count"], 0)
        self.assertFalse(cite["all_verified"])
        self.assertEqual(cite["verification_status"], "unverified_offline")

    # --- P1-15, P1-16, P1-17, P2-08, P2-09, P2-11: Typst 0.15.1 symbols, relative paths, SVG isolation, feeds, narrative, telemetry ---
    def test_p1_15_to_p1_17_and_publish_p2_fixes(self) -> None:
        # P1-17: LaTeX -> Typst uses Typst 0.15.1 / Codex 0.3.0 symbols (partial & inter, NOT removed diff & sect)
        typ = markdown_to_typst(r"Compute $\partial x$ and $A \cap B$.", title="Math")
        self.assertIn("partial", typ)
        self.assertIn("inter", typ)
        self.assertNotIn("diff", typ)
        self.assertNotIn("sect", typ)

        # If Typst is installed locally, compile real PDF via relative path AND multi-page SVG without stale pages!
        if os.environ.get("WRITEHUB_DISABLE_OSS_BINS") != "1" and find_binary("typst"):
            orig_cwd = os.getcwd()
            with tempfile.TemporaryDirectory() as td:
                os.chdir(td)
                try:
                    # P1-15: relative output path resolves cleanly against caller cwd
                    pdf_res = compile_typst(r"# Math\n\n$\partial x$ and $A \cap B$.", fmt="pdf", out_path=Path("rel_out.pdf"))
                    self.assertTrue(pdf_res["ok"] and Path(td, "rel_out.pdf").is_file())
                    # P1-16: 2nd SVG render with fewer pages does NOT include stale page 2
                    two_pg = "= P1\n#pagebreak()\n= P2\n"
                    r_two = compile_typst(two_pg, fmt="svg", raw_typst=True, out_path=Path("deck.svg"))
                    self.assertTrue(r_two["ok"] and r_two["pages_count"] == 2)
                    r_one = compile_typst("= Only One\n", fmt="svg", raw_typst=True, out_path=Path("deck.svg"))
                    self.assertTrue(r_one["ok"] and r_one["pages_count"] == 1)
                    self.assertEqual(len(r_one["pages_base64"]), 1)
                finally:
                    os.chdir(orig_cwd)

        # P2-08: RSS pubDate is RFC 822 and Atom has <author><name>
        feeds = build_syndication_feeds([{"title": "Post 1", "url": "https://example.com/1", "date": "2026-12-12T10:00:00Z"}], site_title="Site")
        rss_root = ET.fromstring(feeds["rss_xml"])
        pub_date = rss_root.findtext(".//item/pubDate") or ""
        self.assertIsNotNone(email.utils.parsedate_to_datetime(pub_date))
        atom_root = ET.fromstring(feeds["atom_xml"])
        ns = {"a": "http://www.w3.org/2005/Atom"}
        self.assertTrue((atom_root.findtext("a:author/a:name", namespaces=ns) or "").strip())
        self.assertTrue((atom_root.findtext("a:entry/a:author/a:name", namespaces=ns) or "").strip())

        # P2-09: Narrative revision pages count pure deletions
        before_script = "\n".join(f"Line {i}" for i in range(1, 70))
        after_script = "\n".join(f"Line {i}" for i in range(1, 10))
        rev_p = build_revision_pages(before_script, after_script)
        self.assertGreater(rev_p["changed_lines"], 0)
        self.assertGreater(rev_p["deleted_lines"], 0)
        self.assertIn(2, rev_p["changed_pages"])

        # P2-11: Malformed telemetry ('N/A', '68%') never crashes analysis
        with tempfile.TemporaryDirectory() as td:
            st = WriteHubStore(Path(td) / "tel.db")
            record_publish_telemetry(st, "d1", "wechat", {"ctr": "N/A", "completion_rate": "68%"})
            # Also inject raw legacy malformed row directly to test historical tolerance
            st.record_telemetry("d1", "wechat", {"ctr": "broken", "completion_rate": "nan"}, [])
            ana = analyze_publish_telemetry(st, doc_id="d1")
            self.assertTrue(ana["ok"])
            self.assertAlmostEqual(ana["avg_completion_rate"], 0.68, places=4)
            self.assertGreaterEqual(ana["invalid_samples"], 2)

    # --- P1-20..P1-24 & P2-06: MCP JSON-RPC, HTTP body/UTF-8/411/413, LSP UTF-16 output, SARIF audit ---
    def test_p1_20_to_p1_24_protocols_and_surfaces(self) -> None:
        # P1-20: MCP validates jsonrpc, rejects non-object arguments (-32602), marks tool ok=False with isError=True
        bad_ver = handle_jsonrpc_request({"jsonrpc": "1.0", "id": 1, "method": "ping"})
        self.assertEqual(bad_ver["error"]["code"], -32600)
        bad_args = handle_jsonrpc_request({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "wh_lint", "arguments": ["bad"]}})
        self.assertEqual(bad_args["error"]["code"], -32602)
        unk_tool = handle_jsonrpc_request({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "wh_nope", "arguments": {}}})
        self.assertEqual(unk_tool["error"]["code"], -32602)
        with temporary_disabled_modules(("stages.knowledge",)):
            det_res = handle_jsonrpc_request({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "wh_kb", "arguments": {"action": "query", "query": "x"}}})
            self.assertTrue(det_res["result"].get("isError"))

        # P1-21: HTTP rejects chunked Transfer-Encoding (411), invalid UTF-8 (400), and >4MiB (413)
        srv = create_http_server("127.0.0.1", 0, with_store=False)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/api/lint", body=b"5\r\nhello\r\n0\r\n\r\n", headers={"Transfer-Encoding": "chunked", "Content-Type": "application/json"})
            self.assertEqual(conn.getresponse().status, 411)
            conn.close()

            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/api/lint", body=b'{"text":"\xff\xfe"}', headers={"Content-Type": "application/json"})
            self.assertEqual(conn.getresponse().status, 400)
            conn.close()

            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.putrequest("POST", "/api/lint")
            conn.putheader("Host", f"127.0.0.1:{port}")
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Content-Length", str(5 * 1024 * 1024))
            conn.endheaders()
            self.assertEqual(conn.getresponse().status, 413)
            conn.close()
        finally:
            srv.shutdown()
            srv.server_close()

        # P1-22: LSP output converts emoji prefix to UTF-16 column 2 (not 0 or 1)
        txt = "😀值得注意的是，系统运行正常。"
        cn = lint_cn_and_vertical(txt, "everyday_bilingual")
        self.assertTrue(cn["findings"])
        self.assertEqual(cn["findings"][0]["column"], 2)  # 1-based char index after 1 Python char '😀'
        lsp_msgs = handle_lsp_message(
            {"jsonrpc": "2.0", "method": "textDocument/didOpen", "params": {"textDocument": {"uri": "file:///t.md", "text": txt}}},
            use_oss=False,
        )
        diags = lsp_msgs[0]["params"]["diagnostics"]
        self.assertTrue(diags)
        # '😀' is a UTF-16 surrogate pair -> 2 UTF-16 code units!
        self.assertEqual(diags[0]["range"]["start"]["character"], 2)

        # P1-23: audit --sarif includes fact_verify blocking errors even when lint has 0 findings
        svc = WriteHubService(with_store=False)
        aud = svc.audit("Latency was 12ms.", "tech_security_report", evidence_text="Latency was 900ms.", sarif=True, use_oss=False)
        self.assertFalse(aud["passed"])
        self.assertGreaterEqual(aud["blocking_count"], 1)
        self.assertGreaterEqual(len(aud["sarif"]["runs"][0]["results"]), 1)
        self.assertTrue(any("fact_verify" in r["ruleId"] for r in aud["sarif"]["runs"][0]["results"]))

        # P2-06: polish returns effective profile_id and mode
        pol = svc.polish("Clean technical text.", "technical_doc", mode="auto", use_oss=False)
        self.assertEqual(pol["mode"], "formal-safe")
        self.assertEqual(pol["profile_id"], "technical_doc")

    # --- P1-25..P1-28 & P2-05: Detach knowledge, kb_search slot, concurrent overrides, TOML comments, arch-audit ---
    def test_p1_25_to_p1_28_governance_slots_locks_and_sync(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            kb = root / "kb"
            st = WriteHubStore(root / "gov.db")
            ingest_note(kb, title="FactNote", content="Latency is 12ms.", store=st)

            # P1-25: Detaching stages.knowledge blocks fact/verify KB fallback, capture KB writes, and kb/reindex
            with temporary_disabled_modules(("stages.knowledge",)):
                svc = WriteHubService(store=st)
                fv = svc.fact("verify", text="Latency is 12ms.", kb_dir=str(kb))
                self.assertEqual(fv["cards_count"], 0)
                cap = svc.capture("Detached capture text", kb_dir=kb, kind="note", title="DetachedNote")
                self.assertEqual(cap["status"], "knowledge_detached")
                self.assertEqual(cap["note_path"], "")
                ri = svc.kb("reindex", kb_dir=str(kb))
                self.assertEqual(ri["status"], "module_detached")

            # P1-26: kb_search slot='scan-only' bypasses SQLite FTS5; invalid env provider fails verify_modules()
            prev_slot = os.environ.get("WRITEHUB_SLOT_KB_SEARCH")
            try:
                os.environ["WRITEHUB_SLOT_KB_SEARCH"] = "scan-only"
                q_scan = query_kb(kb, "Latency", store=st)
                self.assertEqual(q_scan["backend"], "filesystem_scan")

                os.environ["WRITEHUB_SLOT_KB_SEARCH"] = "nonexistent-provider"
                ver_bad = verify_modules(emit_receipt=False)
                self.assertFalse(ver_bad["passed"])
                self.assertFalse(ver_bad["slots"]["kb_search"]["valid"])
            finally:
                if prev_slot is None:
                    os.environ.pop("WRITEHUB_SLOT_KB_SEARCH", None)
                else:
                    os.environ["WRITEHUB_SLOT_KB_SEARCH"] = prev_slot

            # P1-27: Concurrent module/slot override mutations do not lose updates
            prev_home = os.environ.get("WRITEHUB_HOME")
            try:
                os.environ["WRITEHUB_HOME"] = str(root / "wh_home")
                t1 = threading.Thread(target=set_module_state, args=("stages.longform",), kwargs={"enabled": False})
                t2 = threading.Thread(target=swap_slot_provider, args=("kb_search", "scan-only"))
                t1.start(); t2.start()
                t1.join(); t2.join()
                ov = load_local_overrides()
                self.assertIn("stages.longform", ov["disabled_modules"])
                self.assertEqual(ov["slot_overrides"].get("kb_search"), "scan-only")
                self.assertEqual(ov["generation"], 2)
            finally:
                if prev_home is None:
                    os.environ.pop("WRITEHUB_HOME", None)
                else:
                    os.environ["WRITEHUB_HOME"] = prev_home

            # P1-28: sync_clients preserves TOML section headers with trailing comments
            toml_in = (
                '[mcp_servers.write-hub]\ncommand = "old"\n\n'
                '[projects.workspace] # local project\ntrust_level = "trusted"\n'
            )
            toml_out = upsert_codex_toml_mcp(toml_in, {"command": "python", "args": ["-m", "writehub.cli", "mcp"], "env": {"PYTHONUTF8": "1"}})
            self.assertIn("[projects.workspace] # local project", toml_out)
            self.assertIn('trust_level = "trusted"', toml_out)

            # P2-05: Corrupt docs/provenance.json fails arch-audit
            bad_repo = root / "bad_repo"
            (bad_repo / "docs").mkdir(parents=True)
            (bad_repo / "docs" / "provenance.json").write_text("{corrupt json", encoding="utf-8")
            aud_bad = run_arch_audit(bad_repo, strict=False)
            self.assertFalse(aud_bad["passed"])
            self.assertTrue(any(f["code"] == "invalid-provenance-json" for f in aud_bad["findings"]))


if __name__ == "__main__":
    unittest.main()
