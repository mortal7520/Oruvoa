"""Comprehensive v8.0 tests + security & regression tests for all Critical/Important adversarial findings."""

from __future__ import annotations

import base64
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from writehub.surfaces.mcp_server import handle_jsonrpc_request
from writehub.surfaces.facade import WriteHubService
from writehub.kernel.doc import format_diagnostics_rdjsonl, format_diagnostics_sarif
from writehub.kernel.store import WriteHubStore
from writehub.stages.truth.cite_check import _is_crossref_retracted, extract_dois, load_retraction_watch_csv, normalize_doi, verify_bibliography
from writehub.stages.publish.derive_views import build_storyboard_json, build_syndication_feeds, render_svg_card
from writehub.stages.craft.editorial import audit_eq_slop
from writehub.stages.intake.prewrite import build_prewrite_plan
from writehub.stages.longform.narrative import export_character_card_v3, verify_world_state
from writehub.stages.craft.voice_span import apply_criticmarkup, build_criticmarkup_diff, compute_stylometrics
from writehub.connectors.convert_oss import (
    audit_weavon_loss,
    compile_ink,
    convert_tylax,
    convert_typlite,
    convert_weavon,
    convert_zhconv,
    rasterize_svg_resvg,
    run_lychee_check,
)
from writehub.stages.knowledge.kb import build_kb_graph, ingest_note
from writehub.connectors.lint_oss import run_harper_fix, run_vale_lint
from writehub.connectors.local_gpu import call_local_llm, read_aloud_proof
from writehub.connectors.registry import find_binary


class TestV8DeepAndBroad(unittest.TestCase):
    def test_sarif_and_rdjsonl_export(self) -> None:
        fnds = [{"engine": "vale", "rule": "ai-tells.FigurativeWorth", "severity": "review_required", "line": 4, "column": 2, "message": "Avoid filler worth noting."}]
        sarif = format_diagnostics_sarif(fnds, uri="README.md")
        self.assertEqual(sarif["version"], "2.1.0")
        self.assertEqual(sarif["runs"][0]["results"][0]["level"], "warning")
        rec = json.loads(format_diagnostics_rdjsonl(fnds, path="README.md").strip())
        self.assertEqual(rec["severity"], "WARNING")
        self.assertEqual(rec["location"]["range"]["start"]["line"], 4)

    def test_cite_normalization_retraction_csv_and_ssrf_guard(self) -> None:
        self.assertEqual(normalize_doi("https://doi.org/10.1000/XYZ123."), "10.1000/xyz123")
        self.assertEqual(normalize_doi("doi:10.1000/ABC"), "10.1000/abc")
        self.assertTrue(_is_crossref_retracted({"updated-by": [{"type": "retraction"}]}))
        self.assertTrue(_is_crossref_retracted({"relation": {"is-retracted-by": [{"id": "10.1/r"}]}}))
        self.assertFalse(_is_crossref_retracted({"update-to": [{"type": "retraction"}]}))
        dois = extract_dois("See https://doi.org/10.1145/1234567.8901234 and 10.1000/xyz123.")
        self.assertEqual(dois, ["10.1145/1234567.8901234", "10.1000/xyz123"])
        with tempfile.TemporaryDirectory() as td:
            st = WriteHubStore(Path(td) / "wh.db")
            csv_p = Path(td) / "rw.csv"
            # Real Retraction Watch M/D/YYYY date format!
            csv_p.write_text("OriginalPaperDOI,Title,OriginalPaperDate,RetractionDOI\n10.1000/bad1,Bad Study,3/15/2019 0:00,10.1000/ret1\n", encoding="utf-8")
            self.assertEqual(load_retraction_watch_csv(csv_p, st)["loaded"], 1)
            self.assertEqual(st.get_cached_doi("10.1000/bad1")["year"], 2019)
            # Monotonic retraction: cannot be downgraded to False.
            st.upsert_cached_doi("10.1000/bad1", title="Bad Study", year=2019, retracted=False, pulled=False, source="weaker")
            self.assertTrue(st.get_cached_doi("10.1000/bad1")["retracted"])
            bib = "@article{k1, title={Bad Study}, year={2019}, doi={https://doi.org/10.1000/bad1}}"
            rep = verify_bibliography(bib, store=st, verify_live=False)
            self.assertFalse(rep["passed"])
            self.assertEqual(rep["entries"][0]["verdict"], "retracted")
        from writehub.stages.truth.cite_check import _fetch_json_https
        with self.assertRaises(ValueError):
            _fetch_json_https("http://127.0.0.1:8080/evil")

    def test_stylometrics_criticmarkup_and_nst_world_state_regressions(self) -> None:
        m = compute_stylometrics("Systems fail when caches drift silently across nodes. Logs expose the root cause fast.")
        self.assertGreater(m["shannon_entropy"], 2.0)
        cm = build_criticmarkup_diff("The old cat sat.", "The quick cat leaped.")
        self.assertTrue(cm["ok"])
        self.assertEqual(apply_criticmarkup(cm["criticmarkup"], accept=True)["text"], "The quick cat leaped.")
        self.assertEqual(apply_criticmarkup(cm["criticmarkup"], accept=False)["text"], "The old cat sat.")
        self.assertEqual(apply_criticmarkup("Keep {==highlighted==}{>>note<<} text.")["text"], "Keep highlighted text.")
        self.assertFalse(build_criticmarkup_diff("a", "b++}c")["ok"])
        # NST timeline regression fails passed & flashbacks do NOT clobber high-water mark!
        ws = verify_world_state(["第10天，林峰来到青云城。", "回忆第2天，林峰练剑。", "第5天，林峰出发。"])
        self.assertFalse(ws["passed"])
        self.assertIn("nst-timeline-regression", {c["code"] for c in ws["contradictions"]})
        ws2 = verify_world_state(["第5天，林峰已死。", "第6天，林峰起身拔剑。"])
        self.assertFalse(ws2["passed"])
        self.assertIn("lore-dead-character-acting", {c["code"] for c in ws2["contradictions"]})
        self.assertEqual(export_character_card_v3("Lin Feng", description="Swordsman")["card"]["spec"], "chara_card_v3")

    def test_security_confinement_http_mcp_ssrf_and_kb_graph(self) -> None:
        # Loopback SSRF path/fragment/query injection blocked
        for bad_u in ("https://evil.example.com", "http://127.0.0.1:5290/api/act#", "http://127.0.0.1:5292/api/publish?x=1"):
            r = call_local_llm("hi", server_url=bad_u)
            self.assertFalse(r["ok"])
            self.assertIn("SSRF", r["error"])
        # Ink INCLUDE & resvg external href rejected
        with self.assertRaises(ValueError):
            compile_ink("INCLUDE secret.ink\nHello\n")
        with self.assertRaises(ValueError):
            rasterize_svg_resvg('<svg xmlns="http://www.w3.org/2000/svg"><image href="file:///C:/Windows/win.ini"/></svg>')
        # Lychee file:// host oracle blocked without trusted base_dir
        lk_oracle = run_lychee_check("[a](file:///C:/Windows/win.ini)", offline=True)
        self.assertEqual(lk_oracle["findings"][0]["rule"], "disallowed-file-scheme")
        # HTTP-confined MCP blocks privileged admin/capture/fact mutations
        svc = WriteHubService(with_store=False)
        res_adm = handle_jsonrpc_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "wh_admin", "arguments": {"action": "disable", "module_id": "craft.cn_lint"}}}, service=svc, http_confined=True)
        self.assertIn("error", res_adm)
        # KB graph duplicate stems & self-link exclusion
        with tempfile.TemporaryDirectory() as td:
            kb = Path(td)
            ingest_note(kb, title="Dup", content="Self link [[raw/dup]] only.", subdir="raw")
            ingest_note(kb, title="Dup", content="Another dup.", subdir="sources")
            g = build_kb_graph(kb)
            self.assertEqual(g["notes_count"], 2)
            self.assertIn("raw/dup.md", g["unlinked_raw"])
            self.assertIn("sources/dup.md", g["orphans"])

    def test_editorial_prewrite_eq_slop_storyboard_feeds_and_read_aloud(self) -> None:
        self.assertIn("[RETRIEVE:", build_prewrite_plan("Local-First Engines", target_words=2400)["outline_markdown"])
        eq = audit_eq_slop("We delve into a tapestry of innovation. Ultimately, the future is a testament to the power of unity.")
        self.assertFalse(eq["passed"])
        # Protected code block should NOT trigger EQ slop!
        self.assertTrue(audit_eq_slop("```txt\ndelve into a tapestry of innovation\n```\nClear prose.").get("passed"))
        sb = build_storyboard_json("# Intro\n\nFirst beat explains latency.\n\n## Proof\n\nSecond beat shows 4x gain.")
        self.assertEqual(sb["target"], "hyperframes")
        self.assertEqual(sb["podcast_chapters"]["version"], "1.2.0")
        feeds = build_syndication_feeds([{"title": "Launch\x00", "url": "javascript:alert(1)", "summary": "Live now"}])
        self.assertNotIn("javascript:", feeds["rss_xml"])
        self.assertIn("jsonfeed.org/version/1.1", feeds["json_feed"])
        self.assertFalse(read_aloud_proof("Short line.\n" + "word " * 45 + ".")["passed"])

    def test_live_2026_oss_binaries_and_multiline_harper_regression(self) -> None:
        if os.environ.get("WRITEHUB_DISABLE_OSS_BINS") == "1":
            self.skipTest("OSS binaries disabled via WRITEHUB_DISABLE_OSS_BINS=1")
        executed = 0
        if find_binary("weavon"):
            executed += 1
            r = convert_weavon("# Hello\n\nWorld.", to_fmt="docx")
            self.assertTrue(r["ok"] and r["byte_length"] > 500)
            # Sandbox guard: local file image MUST NOT be embedded in EPUB!
            ep = convert_weavon("![x](C:/Windows/win.ini)", to_fmt="epub")
            if ep.get("ok") and ep.get("content_base64"):
                with zipfile.ZipFile(io.BytesIO(base64.b64decode(ep["content_base64"]))) as zf:
                    self.assertFalse(any("win.ini" in n.lower() or n.lower().endswith(".ini") for n in zf.namelist()))
            self.assertTrue(audit_weavon_loss("# Title\n\nBody.", to_fmt="docx")["ok"])
        if find_binary("lychee"):
            executed += 1
            lk = run_lychee_check("Broken ref: [missing](./does_not_exist_12345.md)\n", offline=True)
            self.assertTrue(lk["ok"] and lk["errors_count"] >= 1)
        if find_binary("t2l"):
            executed += 1
            self.assertIn("Hello", convert_tylax("= Hello\n\n$a + b = c$\n", direction="t2l")["text"])
        if find_binary("typlite"):
            executed += 1
            self.assertIn("Hello", convert_typlite("= Hello\n\nSimple paragraph.\n")["markdown"])
        if find_binary("zhconv"):
            executed += 1
            self.assertIn("軟體", convert_zhconv("软件工程与服务器", variant="zh-TW")["text"])
        if find_binary("resvg"):
            executed += 1
            card = render_svg_card("WriteHub v8", "Fast local Rust engines.", rasterize_png=True)
            self.assertTrue(card["png"]["ok"] and card.get("png_base64"))
        if find_binary("inklecate"):
            executed += 1
            self.assertIn("inkVersion", compile_ink("Hello world!\n* [Go] Done.\n-> END\n")["story_json"])
        if find_binary("harper-cli"):
            executed += 1
            # Critical regression: multi-line LF & CRLF MUST NOT corrupt offsets on Windows!
            self.assertEqual(run_harper_fix("Line one.\nThis is an test.")["text"], "Line one.\nThis is a test.")
            self.assertEqual(run_harper_fix("Line one.\r\nThis is an test.")["text"], "Line one.\r\nThis is a test.")
        if find_binary("vale"):
            executed += 1
            vr = run_vale_lint("It is worth noting that this tool carries weight.", profile_id="technical_doc")
            self.assertTrue(vr["ok"] and vr["available"])
        if executed == 0:
            self.skipTest("No optional 2026 OSS binaries installed on PATH")

    def test_existing_modules_v8_depth_upgrades(self) -> None:
        from writehub.stages.craft.editorial import compare_drafts_style_controlled
        from writehub.stages.publish.epub3 import compile_epub3
        from writehub.stages.truth.fact_verify import verify_claims
        from writehub.stages.publish.redline_docx import build_docx
        from writehub.connectors.convert_oss import diff_weavon
        from writehub.stages.publish.draftbox import prepare_draftbox
        from writehub.connectors.publish_oss import markdown_to_typst

        # 1. Typst: real Markdown tables, lists, GB/T 7714 CSL & json() data binding
        typ = markdown_to_typst("| Metric | Value |\n| --- | --- |\n| P99 | 2.4ms |\n\n- **Fast** `rust`", title="Bench", bib_filename="refs.bib", bib_style="gb-7714-2015-numeric", data_filename="data.json")
        self.assertIn("#table(columns: 2", typ)
        self.assertIn('style: "gb-7714-2015-numeric"', typ)
        self.assertIn('#let data = json("data.json")', typ)
        # 2. Fact verify: exact evidence_quote & evidence_line attribution
        fv = verify_claims("P99 latency dropped to 2.4ms.", "Benchmark proved P99 latency dropped to 2.4ms on Linux.")
        self.assertTrue(fv["passed"] and fv["claims"][0]["evidence_line"] == 1 and "2.4ms" in fv["claims"][0]["evidence_quote"])
        # 3. DOCX & EPUB3: real tables & lists
        dx = build_docx("| ColA | ColB |\n| --- | --- |\n| 1 | 2 |\n\n- Item one", title="TableDoc")
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(dx["docx_base64"]))) as zf:
            self.assertIn("<w:tbl>", zf.read("word/document.xml").decode("utf-8"))
        ep = compile_epub3("# Ch1\n\n| A | B |\n| --- | --- |\n| x | y |\n\n- bullet", title="Book")
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(ep["epub_base64"]))) as zf:
            ch1 = zf.read("OEBPS/ch001.xhtml").decode("utf-8")
            self.assertIn("<table>", ch1)
            self.assertIn("<ul>", ch1)
        # 4. Draftbox CF Pages: Mintlify-2026 RSS + Atom + JSON Feed + llms-full.txt
        db = prepare_draftbox("Release", "# Release\n\nBody text.", target="cf_pages_bundle")
        self.assertTrue({"rss.xml", "atom.xml", "feed.json", "llms-full.txt"}.issubset(set(db["files"])))
        # 5. Arena-Hard-v2.0 + WritingBench style-controlled comparator
        cmp_r = compare_drafts_style_controlled("Latency dropped from 48ms to 2.4ms across 12,000 QPS.", "We delve into a tapestry of innovation. Ultimately, the future is a testament to the power of unity.", evidence_text="48ms 2.4ms 12,000 QPS")
        self.assertEqual(cmp_r["winner"], "A")
        # 6. Weavon semantic diff -> Word Track Changes DOCX when installed
        if find_binary("weavon"):
            wd = diff_weavon("Old latency was 48ms.", "New latency is 2.4ms.", to_fmt="docx")
            self.assertTrue(wd["ok"] and wd["byte_length"] > 500)

    def test_cross_family_adversarial_regressions(self) -> None:
        import http.client
        import threading
        from writehub.surfaces.http_server import _FORBIDDEN_HTTP_KEYS, create_http_server
        from writehub.surfaces.mcp_server import HTTP_FORBIDDEN_ARGS
        from writehub.kernel.arch_audit import run_arch_audit
        from writehub.kernel.manifest import temporary_disabled_modules
        from writehub.kernel.sanitize import audit_repo_sanitization
        from writehub.stages.craft.cn_lint import lint_cn_and_vertical
        from writehub.stages.craft.cn_polish import polish_text
        from writehub.stages.craft.editorial import run_editorial_playbook
        from writehub.stages.publish.epub3 import compile_epub3
        from writehub.stages.truth.fact_verify import audit_summary_disagreement, check_bound_prose_drift
        from writehub.stages.publish.redline_docx import build_docx
        from writehub.stages.publish.draftbox import prepare_draftbox
        from writehub.stages.knowledge.kb import expand_partials
        from writehub.connectors.publish_oss import markdown_to_typst

        # C1: diamond include bomb blocked by depth/budget
        with tempfile.TemporaryDirectory() as td:
            k = Path(td)
            (k / "p").mkdir()
            for i in range(10):
                (k / "p" / f"l{i}.md").write_text(f"{{{{include:p/l{i+1}.md}}}}\n{{{{include:p/l{i+1}.md}}}}", encoding="utf-8")
            (k / "p" / "l10.md").write_text("X" * 200, encoding="utf-8")
            self.assertFalse(expand_partials("{{include:p/l0.md}}", k)["ok"])
            # H7: slug collision disambiguates instead of overwriting
            a = ingest_note(k, title="Weekly Report: Q3", content="FIRST v1")
            b = ingest_note(k, title="weekly report  q3", content="SECOND v2")
            self.assertNotEqual(a["path"], b["path"])
            # H3: concurrent origin_trail has zero forked GENESIS
            st = WriteHubStore(k / "t.db")
            ths = [threading.Thread(target=st.append_trail_event, args=("doc1", f"e{i}")) for i in range(6)]
            for t in ths: t.start()
            for t in ths: t.join()
            tr = st.get_trail("doc1")
            self.assertEqual(len(tr), 6)
            self.assertEqual(sum(1 for e in tr if e["prev_hash"] == "GENESIS"), 1)
            # H4: large audit summary stays valid JSON
            st.record_audit_run("d", True, 0, {"big": "x" * 4000})
            with st._connect() as c:
                json.loads(c.execute("SELECT summary_json FROM wh_audit_runs ORDER BY id DESC LIMIT 1").fetchone()[0])
            # H11 / P2-05: partial scan passes without false missing-module errors; strict repo audit rejects empty dir
            partial_aud = run_arch_audit(k, strict=False)
            self.assertTrue(partial_aud["passed"])
            self.assertEqual(partial_aud["scope"], "partial")
            strict_aud = run_arch_audit(k, strict=True)
            self.assertFalse(strict_aud["passed"])
            self.assertTrue(any(f["code"] == "incomplete-repository-scope" for f in strict_aud["findings"]))
            # H13/H14: sanitize multi-match + WSL mount path
            leak = k / "leak.md"
            leak.write_text("one /ho" + "me/alice/a and /ho" + "me/bob/b and /m" + "nt/d/secret/file\n", encoding="utf-8")
            san = audit_repo_sanitization(k, strict=True)
            self.assertFalse(san["passed"])
            self.assertGreaterEqual(san["findings_count"], 3)
            # C-2: svg_png NEVER writes SVG bytes into a .png path
            png_out = k / "card.png"
            res_p = WriteHubService(with_store=False).publish("svg_png", "Hello", title="T", out_path=str(png_out))
            if png_out.is_file():
                self.assertTrue(png_out.read_bytes().startswith(b"\x89PNG"))
            else:
                self.assertFalse(res_p["ok"])

        # C2: ReDoS custom regex rejected
        with self.assertRaises(ValueError):
            run_editorial_playbook("a" * 26 + "b", "legal_playbook", spec={"rules": [{"clause": "x", "red": ["(a+)+$"]}]})
        # H1/H12: BOM frontmatter preserved & standalone writehub-disable works
        bom_md = "\ufeff---\ntitle: 季度报告V8\n---\n\n本季度营收增长20%。\n"
        pol = polish_text(bom_md, use_oss=False)
        self.assertIn("title: 季度报告V8", pol["polished_text"])
        self.assertEqual(lint_cn_and_vertical("<!-- writehub-disable cn-ai-filler -->\n值得注意的是X。\n")["findings"], [])
        # H6/M6: Typst keeps second H1 & lone surrogates don't crash DOCX/EPUB
        self.assertIn("Chapter Two", markdown_to_typst("# T\n\nIntro.\n\n# Chapter Two\n\nBody.", title="T"))
        self.assertTrue(build_docx("bad \ud800 char", title="S")["ok"])
        self.assertTrue(compile_epub3("bad \ud800 char", title="S")["ok"])
        # H8/H9: BibTeX trailing comment keeps last entry & offline uncached DOI != fabricated_doi
        bib = "@article{a, doi={10.1000/a}}\n@article{b, doi={10.1000/b}}\n% trailing comment\n"
        rep_b = verify_bibliography(bib, verify_live=False)
        self.assertEqual(rep_b["entries_count"], 2)
        self.assertEqual(rep_b["entries"][1]["verdict"], "unverified_offline")
        # C-4: non-vacuous fact drift & disagreement
        with self.assertRaises(ValueError):
            check_bound_prose_drift("text", (), base_dir=Path("."))
        self.assertFalse(audit_summary_disagreement("src", ["only one"])["passed"])
        # R2-H1: module detachment enforced across kb/draftbox/epub3/docx
        with temporary_disabled_modules(("engines.kb", "engines.draftbox", "craft.epub3", "craft.redline_docx")):
            self.assertEqual(prepare_draftbox("T", "B")["status"], "module_detached")
            self.assertEqual(compile_epub3("B")["status"], "module_detached")
            self.assertEqual(build_docx("B")["status"], "module_detached")
        # R2-H14: HTTP security headers, 403/415/404/503 & shared forbidden keys
        self.assertEqual(_FORBIDDEN_HTTP_KEYS, HTTP_FORBIDDEN_ARGS)
        srv = create_http_server("127.0.0.1", 0, with_store=False)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=4)
            c.request("GET", "/../pyproject.toml")
            r1 = c.getresponse(); r1.read()
            self.assertEqual(r1.status, 404)
            self.assertIn("object-src 'none'", r1.getheader("Content-Security-Policy") or "")
            c.request("POST", "/api/lint", body='{"text":"x"}', headers={"Content-Type": "text/plain"})
            r2 = c.getresponse(); r2.read()
            self.assertEqual(r2.status, 415)
            c.request("POST", "/api/diff-rules/toggle", body='{"rule_key":"k"}', headers={"Content-Type": "application/json"})
            r3 = c.getresponse(); r3.read()
            self.assertEqual(r3.status, 503)
            c.close()
        finally:
            srv.shutdown(); srv.server_close(); th.join(timeout=2.0)


if __name__ == "__main__":
    unittest.main()
