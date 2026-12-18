"""Public source integrity, review coverage and optional prewrite sections."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from writehub.connectors import ecosystem
from writehub.kernel.contracts import normalize_evidence_items
from writehub.kernel.store import WriteHubStore
from writehub.stages.intake import capture, recon
from writehub.stages.publish.telemetry import record_publish_telemetry
from writehub.surfaces.cli import _build_parser, _dispatch_cli, main
from writehub.surfaces.facade import WriteHubService
from writehub.surfaces.mcp_server import handle_jsonrpc_request


URL = "https://1.1.1.1/article"
BODY = "  正文 [原文](https://example.org/2)\n\n|值|说明|\n|---|---|\n|7|例外|\n"


def response(**fields):
    return {"status": "ok", "stdout": json.dumps({"status": 200, "markdown": BODY, **fields})}


class TestPublicReader(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for key in ("find_binary", "run_subprocess"):
            p = patch.object(ecosystem, key)
            self.addCleanup(p.stop)
            setattr(self, key, p.start())
        self.find_binary.side_effect = lambda name: name
        self.run_subprocess.return_value = response()

    def test_one_structured_reader_for_capture_and_recon(self):
        self.run_subprocess.return_value = response(ok=True, meta={"encoding": "gb18030", "text_quality": "high"})
        writer = Mock(return_value={"ok": True, "path": "note", "rel_path": "note", "sha256": "sha"})
        result = capture.capture_to_kb(URL, self.root, allow_live_tools=True, ingest_fn=writer)
        self.assertEqual(result["extractor"], "wsc_cli")
        self.assertEqual(result["fetch"]["encoding"], "gb18030")
        self.assertEqual(writer.call_args.kwargs["content"], BODY)
        self.assertEqual(writer.call_args.kwargs["source_url"], URL)
        with patch.object(recon, "search_web_wsc", return_value={"results": [{"url": URL}]}):
            study = recon.run_task_recon("编辑", allow_live=True)
        self.assertEqual(study["fetched_exemplars_count"], 1)
        self.assertEqual(study["live_results"][0]["fetch"], result["fetch"])
        self.assertNotIn(BODY, json.dumps(result["fetch"], ensure_ascii=False))
        self.assertEqual(self.run_subprocess.call_count, 2)
        for call in self.run_subprocess.call_args_list:
            argv = call.args[0]
            self.assertEqual(argv[:3], ["wsc", "read", URL])
            self.assertIn("--json", argv)
            self.assertIn("--no-cache", argv)
            self.assertIn("--respect-robots", argv)
            self.assertEqual(argv[argv.index("--engine") + 1], "http")

    def test_only_read_pages_join_the_reference_list(self):
        hits = [{"url": URL + str(i), "exemplar_index": 1} for i in range(3)]
        self.run_subprocess.side_effect = [response(status=429), response()]
        with patch.object(recon, "search_web_wsc", return_value={"results": hits}):
            result = recon.run_task_recon("A", exemplars=["", "B"], allow_live=True)
        self.assertEqual([r.get("exemplar_index") for r in result["live_results"]], [None, 3, None])
        self.assertEqual([s["exemplar_index"] for s in result["work_study"]["sources"]], [2, 3])
        self.assertEqual(result["fetched_exemplars_count"], 2)
        self.assertEqual(self.run_subprocess.call_count, 2)
        self.assertNotIn("fetch", hits[0])

    def test_incomplete_and_restricted_sources_never_ingested_or_retried(self):
        for res in (
            response(ok=False), response(error="access refused"), response(status=403), response(status=429),
            response(status=206), response(markdown=" "), response(markdown="错�误�"), response(markdown="\ue000\ue001\ue002"),
            response(meta={"text_quality": "low"}), response(meta={"text_quality": "incomplete"}),
            response(meta={"content_signals": {"allow_cache": False}}), response(truncated=True),
            response(meta={"final_url": "http://127.0.0.1/"}), {"status": "ok", "stdout": "broken JSON"},
            {"status": "timeout", "stdout": BODY},
        ):
            with self.subTest(result=res):
                self.run_subprocess.reset_mock()
                self.run_subprocess.return_value = res
                result = capture.capture_to_kb(URL, self.root, allow_live_tools=True)
                self.assertFalse(result["ok"])
                self.assertFalse(list(self.root.iterdir()))
                self.assertEqual(self.run_subprocess.call_count, 1)
                self.assertNotIn(BODY, str(result))
        self.run_subprocess.return_value = response(status=429)
        with patch.object(recon, "search_web_wsc", return_value={"results": [{"url": URL}, {"url": "http://localhost"}]}):
            study = recon.run_task_recon("编辑", allow_live=True)
        self.assertEqual(study["fetched_exemplars_count"], 0)
        self.assertEqual([r["fetch"]["status"] for r in study["live_results"]], ["fetch_failed", "restricted"])

    def test_offline_guard_disabled_and_legacy_reader(self):
        self.assertEqual(capture.capture_to_kb(URL, self.root)["extractor"], "offline_url_stub")
        with patch.object(ecosystem, "get_slot_provider", return_value="disabled"):
            self.assertEqual(capture._extract_url(URL)["status"], "detached")
        for bad in ("http://localhost", "http://[::1]/", "https://user@1.1.1.1/"):
            with self.assertRaises(ValueError):
                capture._extract_url(bad)
        self.run_subprocess.assert_not_called()
        self.find_binary.side_effect = lambda name: name if name == "crawl" else None
        self.assertEqual(capture._extract_url(URL)["text"], BODY)
        self.assertEqual(self.run_subprocess.call_args.args[0][:2], ["crawl", "fetch"])

    def test_partial_result_keeps_only_diagnostics_even_on_nonzero_exit(self):
        for status in ("ok", "error"):
            res = response(ok=False, error="lossy", meta={"encoding": "GBK", "text_quality": "incomplete"})
            self.run_subprocess.return_value = dict(res, status=status)
            result = capture.capture_to_kb(URL, self.root, allow_live_tools=True)
            self.assertFalse(result["ok"])
            self.assertEqual(result["fetch"]["text_quality"], "incomplete")
            self.assertEqual(result["fetch"]["encoding"], "GBK")
            self.assertNotIn("text", result["fetch"])
            self.assertFalse(list(self.root.iterdir()))

    def test_video_denial_never_falls_through(self):
        with patch.object(capture, "find_binary", return_value="yt-dlp"), \
             patch.object(ecosystem.socket, "getaddrinfo", return_value=[(0, 0, 0, "", ("1.1.1.1", 0))]), \
             patch.object(capture, "run_subprocess", return_value={"status": "error"}):
            self.assertFalse(capture._extract_url("https://youtu.be/example")["ok"])
        self.run_subprocess.assert_not_called()


class TestStudyWithoutManuscript(unittest.TestCase):
    def setUp(self):
        self.service = WriteHubService(with_store=False)

    def test_file_text_and_exemplar_share_full_text_coordinates(self):
        raw = "\r\n \r\n  🛰️ Z-9\r\n  A01 忽然 B02\r\n"
        text = raw.replace("\r\n", "\n")
        report = self.service.intake("work_study", domain_id="fiction_novel", text=raw)
        with tempfile.TemporaryDirectory() as folder, patch("writehub.surfaces.facade.WriteHubStore") as store:
            path = Path(folder) / "参照 A.txt"
            path.write_bytes(raw.encode("utf-8-sig"))
            for flag, value in (("--file", str(path)), ("--text", raw), ("--exemplar", str(path))):
                args = ["intake", "work_study", "--domain", "fiction_novel", flag, value, "--json"]
                with patch("writehub.surfaces.cli._emit") as emit:
                    self.assertEqual(main(args), 0)
                self.assertEqual(emit.call_args.args[0], report)
            with patch("writehub.surfaces.cli._emit") as emit:
                self.assertEqual(main(["intake", "recon", "--topic", "Q1", "--json"]), 0)
            self.assertEqual(emit.call_args.args[0]["work_study"]["exemplar_count"], 0)
            store.assert_not_called()
            self.assertEqual(path.read_bytes(), raw.encode("utf-8-sig"))
        self.assertEqual(report["sources"], [{"exemplar_index": 1, "length": len(text),
                                              "sha256": hashlib.sha256(text.encode()).hexdigest()}])
        move, = report["moves"]
        start, end = move["char_span"]
        self.assertEqual((move["line"], move["quote"], text[start:end]), (4, "忽然", "忽然"))
        self.assertEqual(report["move_basis"], "pattern_hint")
        self.assertFalse(normalize_evidence_items(report, report["sources"], report["moves"]))

    def test_unknown_passages_retain_identity_without_becoming_cues(self):
        def read(items):
            return self.service.intake("work_study", text="忽然", exemplars=items, domain_id="fiction_novel")

        report = read(["", "A-17", "B suddenly"])
        self.assertEqual([s["exemplar_index"] for s in report["sources"]], [2, 3])
        self.assertNotIn("A-17", str(report))
        self.assertNotEqual(report["sources"][0]["sha256"], read(["A-18"])["sources"][0]["sha256"])
        self.assertEqual([m["exemplar_index"] for m in report["moves"]], [3])
        self.assertEqual(read([" "])["exemplar_count"], 0)

    def test_protected_text_and_structured_records_are_not_excerpts(self):
        data = recon.extract_work_study_craft(["42 `HIDDEN` ms. Record."], domain_id="editorial_wechat")
        self.assertEqual([m["quote"] for m in data["moves"]], ["Record"])
        self.assertNotIn("HIDDEN", str(data))
        for action in ("work_study", "recon"):
            bad = {"source_role": "evidence", "text": "HIDDEN 忽然"}
            req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "wh_capture",
                   "arguments": {"action": action, "topic": "A", "exemplars": [bad]}}}
            reply = handle_jsonrpc_request(req, service=self.service, http_confined=True)
            self.assertEqual(reply["error"]["code"], -32602)
            self.assertNotIn("HIDDEN", str(reply))


class TestReviewScope(unittest.TestCase):
    def setUp(self):
        self.service = WriteHubService(with_store=False)

    def test_same_pass_different_coverage(self):
        text = "The report has 10 pages."
        for claim, source, expected, passed in (
            (text, "", "no_evidence", True), (text, text, "matched_to_source", True),
            ("试试看。", "谨慎。", "insufficient_evidence", True),
            ("联合验收放行了 2 组说明错误的样本", "联合验收放行了 2 组说明错误的样本，拦截了 0 组", "needs_semantic_review", True),
            (text, "The report has 11 pages.", "contradicted", False),
        ):
            report = self.service.audit(claim, evidence_text=source, use_oss=False)
            summary = report["review_summary"]
            self.assertEqual(summary["facts"], expected)
            self.assertIs(report["passed"], passed)
            self.assertIs(summary["scope"] == "lint_only", not source)
            self.assertEqual(summary["reader_feedback"], "not_collected")
            self.assertFalse(summary["publication_authorized"])

    def test_academic_risk_and_offline_citations_have_separate_scope(self):
        text = "There are 8 seats."
        risk = self.service.audit(text, "academic", use_oss=False)["review_summary"]
        self.assertTrue(risk["aigc_risk_checked"])
        self.assertEqual(risk["scope"], "automated_checks")
        report = self.service.audit(text, "academic", evidence_text=text, bib_text="10.1000/xyz", use_oss=False)
        self.assertEqual(report["review_summary"]["facts"], "matched_to_source")
        self.assertEqual(report["review_summary"]["citations"], "unverified_offline")
        self.assertFalse(report["review_summary"]["publication_authorized"])

    def test_abstention_and_caveat_survive_a_pass(self):
        facts = {"passed": True, "counts": {"SUPPORTED": 1}, "claims": [{"verdict": "SUPPORTED"}]}
        with patch("writehub.surfaces.facade.verify_claims", return_value=facts):
            facts["caveat_warnings"] = [{"missing_caveat": "except Sundays"}]
            report = self.service.audit("Open daily.", evidence_text="Except Sundays.", use_oss=False)
            self.assertEqual(report["review_summary"]["facts"], "needs_semantic_review")
            self.assertEqual(report["fact_verify"], facts)
            facts["counts"]["ABSTAINED"] = 1
            facts["claims"].append({"verdict": "ABSTAINED"})
            mixed = self.service.audit("Open daily.", evidence_text="Except Sundays.", use_oss=False)
            self.assertEqual(mixed["review_summary"]["facts"], "insufficient_evidence")
            self.assertTrue(mixed["review_summary"]["needs_semantic_review"])

    def test_prewrite_skips_only_sections_across_surfaces(self):
        for locale in ("en-US", "zh-CN"):
            kw = dict(topic="Topic", locale=locale, evidence_text=BODY)
            full = self.service.intake("prewrite", **kw)
            self.assertTrue(full["sections"])
            for route, tool in (("intake", "wh_capture"), ("editorial", "wh_editorial")):
                req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                    "name": tool, "arguments": {"action": "prewrite", "include_outline": False, **kw}}}
                result = handle_jsonrpc_request(req, service=self.service, http_confined=True)["result"]["structuredContent"]
                args = _build_parser().parse_args([route, "prewrite", "--topic", "Topic", "--locale", locale,
                                                   "--evidence", BODY, "--no-outline", "--json"])
                with patch("writehub.surfaces.cli._emit") as emit:
                    self.assertEqual(_dispatch_cli(args, self.service), 0)
                self.assertEqual(result, emit.call_args.args[0])
                self.assertEqual(result["sections"], [])
                self.assertIn(BODY.strip(), result["outline_markdown"])
                for section in full["sections"]:
                    self.assertNotIn("## " + section["heading"] + "\n", result["outline_markdown"])
                self.assertEqual(result["evidence_items"], full["evidence_items"])
        with self.assertRaises(ValueError):
            self.service.intake("prewrite", topic="T", include_outline="false")

    def test_recorded_feedback_is_scoped_and_separate(self):
        with tempfile.TemporaryDirectory() as folder:
            store = WriteHubStore(Path(folder) / "test.db")
            svc = WriteHubService(store=store)
            record_publish_telemetry(store, "sample", "web", {"ctr": "2%"}, comments=["数据来源呢？"])
            plan = svc.intake("prewrite", topic="T", platform="web", feedback_doc_id="sample", include_outline=False)
            self.assertEqual(plan["reader_feedback"]["provenance"]["records_count"], 1)
            self.assertEqual(plan["grounded_evidence_count"], 0)
            self.assertEqual(plan["sections"], [])
            self.assertIn(plan["reader_feedback"]["actionable_question"], plan["outline_markdown"])
            self.assertEqual(svc.audit("T", use_oss=False)["review_summary"]["reader_feedback"], "not_collected")
