"""Data-driven tests for telemetry rate/comment hygiene, opt-in prewrite feedback, audit scope/context, and honest bench."""

from __future__ import annotations

import contextlib
import http.client
import io
import json
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path
from typing import Any, Dict, Sequence
from unittest import mock

from writehub.kernel.manifest import temporary_disabled_modules
from writehub.kernel.profiles import SUPPORTED_LOCALES
from writehub.kernel.store import WriteHubStore
from writehub.stages.publish.telemetry import analyze_publish_telemetry, record_publish_telemetry
from writehub.surfaces import facade as facade_mod
from writehub.surfaces.cli import _build_parser, _dispatch_cli
from writehub.surfaces.facade import WriteHubService
from writehub.surfaces.http_server import create_http_server
from writehub.surfaces.mcp_server import handle_jsonrpc_request


def _run_cli_json(argv: Sequence[str], svc: WriteHubService) -> Dict[str, Any]:
    args = _build_parser().parse_args(list(argv))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = _dispatch_cli(args, svc)
    if rc != 0:
        raise AssertionError(f"CLI exited with {rc}: {buf.getvalue()}")
    return json.loads(buf.getvalue())


def _call_mcp(tool_name: str, arguments: Dict[str, Any], svc: WriteHubService) -> Dict[str, Any]:
    resp = handle_jsonrpc_request(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool_name, "arguments": arguments}},
        service=svc,
    )
    if "error" in resp:
        raise AssertionError(f"MCP error: {resp['error']}")
    return resp["result"]["structuredContent"]


class TestReaderFeedback(unittest.TestCase):
    def _make_store(self, tmpdir: str) -> WriteHubStore:
        return WriteHubStore(Path(tmpdir) / "test.db")

    def test_rate_validation_writes_and_legacy_reads(self) -> None:
        valid_cases = (
            ("zero_int", 0, 0.0),
            ("one_int", 1, 1.0),
            ("frac_float", 0.75, 0.75),
            ("frac_str", "0.25", 0.25),
            ("ascii_pct", "75%", 0.75),
            ("fullwidth_pct", "75％", 0.75),
            ("pct_zero", "0%", 0.0),
            ("pct_hundred", "100％", 1.0),
        )
        invalid_cases = (
            ("bare_75_int", 75),
            ("bare_75_str", "75"),
            ("over_one", 1.01),
            ("over_100_pct", "100.1%"),
            ("neg_float", -0.1),
            ("neg_pct", "-5％"),
            ("bool_true", True),
            ("bool_false", False),
            ("blank", ""),
            ("spaces", "   "),
            ("lone_pct", "%"),
            ("lone_fw_pct", "％"),
            ("alpha", "high"),
            ("nan_float", float("nan")),
            ("inf_float", float("inf")),
            ("ninf_float", float("-inf")),
            ("nan_str", "nan"),
            ("inf_pct", "inf%"),
            ("overflow_str", "1e500%"),
            ("overflow_int", 10**400),
            ("list_val", [0.5]),
        )

        with tempfile.TemporaryDirectory() as td:
            store = self._make_store(td)
            for label, raw_val, expected in valid_cases:
                with self.subTest(valid=label):
                    res = record_publish_telemetry(
                        store, f"v-{label}", "wechat", {"completion_rate": raw_val, "ctr": raw_val}
                    )
                    self.assertTrue(res["ok"])
                    self.assertNotIn("ignored_invalid_metrics", res)
                    rep = analyze_publish_telemetry(store, doc_id=f"v-{label}", platform="wechat")
                    self.assertEqual(rep["avg_completion_rate"], round(expected, 4))
                    self.assertEqual(rep["avg_ctr"], round(expected, 4))
                    self.assertEqual(rep["valid_samples"], 2)
                    self.assertEqual(rep["invalid_samples"], 0)
                    self.assertEqual(rep["rate_aggregation"], "unweighted_record_mean")
                    self.assertIn("unweighted", rep["metric_note"].lower())

            for label, bad_val in invalid_cases:
                with self.subTest(invalid_write=label):
                    res = record_publish_telemetry(
                        store, f"bad-{label}", "wechat", {"completion_rate": bad_val, "ctr": bad_val}
                    )
                    self.assertTrue(res["ok"])
                    self.assertEqual(res.get("ignored_invalid_metrics"), ["completion_rate", "ctr"])
                    rep = analyze_publish_telemetry(store, doc_id=f"bad-{label}", platform="wechat")
                    self.assertIsNone(rep["avg_completion_rate"])
                    self.assertIsNone(rep["avg_ctr"])
                    self.assertEqual(rep["valid_samples"], 0)

            # Legacy DB rows preserved without migration; invalid legacy values are rejected on read.
            legacy_rows = (
                ('{"completion_rate": 75, "ctr": "75%"}', '["ok"]'),
                ('{"completion_rate": "75％", "ctr": true}', '["ok"]'),
                ('{"completion_rate": -0.2, "ctr": "150%"}', '["ok"]'),
                ('{"completion_rate": "", "ctr": "1e500"}', '["ok"]'),
            )
            with contextlib.closing(sqlite3.connect(str(store.db_path))) as conn:
                with conn:
                    for mj, cj in legacy_rows:
                        conn.execute(
                            "INSERT INTO wh_telemetry(doc_id, platform, metrics_json, comments_json, recorded_at) VALUES (?,?,?,?,?)",
                            ("legacy-doc", "wechat", mj, cj, "2025-01-01T00:00:00Z"),
                        )
            rep = analyze_publish_telemetry(store, doc_id="legacy-doc", platform="wechat")
            self.assertEqual(rep["records_count"], 4)
            self.assertEqual(rep["valid_samples"], 2)
            self.assertEqual(rep["invalid_samples"], 6)
            self.assertEqual(rep["avg_completion_rate"], 0.75)
            self.assertEqual(rep["avg_ctr"], 0.75)

    def test_comments_string_and_malformed_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = self._make_store(td)
            # Single string comment must NOT split into individual letters.
            record_publish_telemetry(store, "doc-c", "wechat", {"completion_rate": 0.6}, comments="太长了，数据来源呢？")
            rep = analyze_publish_telemetry(store, doc_id="doc-c", platform="wechat")
            self.assertEqual(rep["recent_records"][0]["comments"], ["太长了，数据来源呢？"])
            sig_map = {x["signal"]: x["count"] for x in rep["top_reader_frictions"]}
            self.assertEqual(sig_map, {"missing_evidence": 1, "too_long_or_slow": 1})

            # Legacy string & malformed JSON shapes must not crash or split letters on read.
            with contextlib.closing(sqlite3.connect(str(store.db_path))) as conn:
                with conn:
                    conn.execute(
                        "INSERT INTO wh_telemetry(doc_id, platform, metrics_json, comments_json, recorded_at) VALUES (?,?,?,?,?)",
                        ("doc-mal", "web", '["not-a-dict"]', '"how do i run this? too long"', "2025-01-01T00:00:00Z"),
                    )
                    conn.execute(
                        "INSERT INTO wh_telemetry(doc_id, platform, metrics_json, comments_json, recorded_at) VALUES (?,?,?,?,?)",
                        ("doc-mal", "web", '{"ctr": "10%"}', '123', "2025-01-01T00:00:01Z"),
                    )
                    conn.execute(
                        "INSERT INTO wh_telemetry(doc_id, platform, metrics_json, comments_json, recorded_at) VALUES (?,?,?,?,?)",
                        ("doc-mal", "web", '{"ctr": 0.2}', '[null, 42, "证据呢"]', "2025-01-01T00:00:02Z"),
                    )
            mal_rep = analyze_publish_telemetry(store, doc_id="doc-mal", platform="web")
            self.assertEqual(mal_rep["records_count"], 3)
            self.assertEqual(mal_rep["avg_ctr"], 0.15)
            self.assertEqual(mal_rep["invalid_samples"], 1)
            mal_sigs = {x["signal"]: x["count"] for x in mal_rep["top_reader_frictions"]}
            self.assertEqual(mal_sigs, {"missing_evidence": 1, "too_long_or_slow": 1, "unclear_steps": 1})

            with self.assertRaises(ValueError):
                record_publish_telemetry(store, "doc-badm", "web", "not-a-mapping")  # type: ignore[arg-type]

    def test_prewrite_feedback_opt_in_scoping_isolation_and_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            store = self._make_store(td)
            svc = WriteHubService(store=store)
            secret_comment = "SECRET_COMMENT_999 数据来源呢？开头太长了"
            record_publish_telemetry(
                store, "doc-1", "wechat", {"completion_rate": "75％", "ctr": "12.34%"}, comments=[secret_comment]
            )
            record_publish_telemetry(
                store, "doc-1", "zhihu", {"completion_rate": 0.5}, comments=["怎么用？步骤没看懂"]
            )
            record_publish_telemetry(
                store, "doc-2", "wechat", {"completion_rate": 0.5}, comments=["AI味太重，像机器人"]
            )
            record_publish_telemetry(
                store, "doc-clean", "wechat", {"completion_rate": 0.8}, comments=["讲得很清楚，收藏了"]
            )

            # 1. Absent by default: never queries telemetry without feedback_doc_id.
            with mock.patch.object(facade_mod, "analyze_publish_telemetry", wraps=analyze_publish_telemetry) as spy:
                default_plan = svc.intake("prewrite", topic="缓存优化复盘", platform="wechat")
            self.assertEqual(spy.call_count, 0)
            self.assertNotIn("reader_feedback", default_plan)

            # 2. Missing platform fails closed with zero telemetry read across facade and MCP.
            for bad_plat in ("", "   "):
                with self.subTest(missing_platform=repr(bad_plat)):
                    with mock.patch.object(facade_mod, "analyze_publish_telemetry", wraps=analyze_publish_telemetry) as spy:
                        with self.assertRaises(ValueError):
                            svc.intake("prewrite", topic="缓存优化复盘", platform=bad_plat, feedback_doc_id="doc-1")
                    self.assertEqual(spy.call_count, 0)
            mcp_err = handle_jsonrpc_request(
                {
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "tools/call",
                    "params": {"name": "wh_capture", "arguments": {"action": "prewrite", "topic": "T", "feedback_doc_id": "doc-1"}},
                },
                service=svc,
            )
            self.assertIn("error", mcp_err)
            self.assertEqual(mcp_err["error"]["code"], -32602)

            # 3. Scoped to exact (doc_id, platform) across surfaces, no raw comment/CTR leak, evidence untouched.
            ev = "实测 P99 从 48ms 降到 12ms。"
            plan = svc.intake(
                "prewrite",
                topic="缓存优化复盘",
                platform="wechat",
                locale="zh-CN",
                evidence_text=ev,
                feedback_doc_id="doc-1",
            )
            for label, other in (
                ("facade_editorial", svc.editorial("prewrite", topic="缓存优化复盘", platform="wechat", locale="zh-CN", evidence_text=ev, feedback_doc_id="doc-1")),
                ("cli_intake", _run_cli_json(["intake", "prewrite", "--topic", "缓存优化复盘", "--platform", "wechat", "--locale", "zh-CN", "--evidence", ev, "--feedback-doc-id", "doc-1"], svc)),
                ("cli_editorial", _run_cli_json(["editorial", "prewrite", "--topic", "缓存优化复盘", "--platform", "wechat", "--locale", "zh-CN", "--evidence", ev, "--feedback-doc-id", "doc-1"], svc)),
                ("mcp_capture", _call_mcp("wh_capture", {"action": "prewrite", "topic": "缓存优化复盘", "platform": "wechat", "locale": "zh-CN", "evidence_text": ev, "feedback_doc_id": "doc-1"}, svc)),
                ("mcp_editorial", _call_mcp("wh_editorial", {"action": "prewrite", "topic": "缓存优化复盘", "platform": "wechat", "locale": "zh-CN", "evidence_text": ev, "feedback_doc_id": "doc-1"}, svc)),
            ):
                with self.subTest(surface=label):
                    self.assertEqual(other, plan)

            fb = plan["reader_feedback"]
            self.assertEqual(fb["status"], "signals_attached")
            self.assertEqual(fb["provenance"], {"doc_id": "doc-1", "platform": "wechat", "records_count": 1})
            self.assertEqual(fb["signal_counts"], {"missing_evidence": 1, "too_long_or_slow": 1})
            self.assertIn(fb["actionable_question"], plan["outline_markdown"])
            self.assertEqual(plan["grounded_evidence_count"], 1)
            self.assertEqual([e["text"] for e in plan["evidence_items"]], [ev])

            dumped = json.dumps(plan, ensure_ascii=False)
            for forbidden in ("SECRET_COMMENT_999", "recent_records", "avg_ctr", "avg_completion_rate", "12.34", "0.1234", "unclear_steps", "ai_tone_complaint"):
                self.assertNotIn(forbidden, dumped)

            # English localized retest question also shown in outline.
            en_plan = svc.intake("prewrite", topic="Cache Postmortem", platform="wechat", locale="en-US", feedback_doc_id="doc-1")
            self.assertIn("Retest with a reader", en_plan["reader_feedback"]["actionable_question"])
            self.assertIn(en_plan["reader_feedback"]["actionable_question"], en_plan["outline_markdown"])

            # Sensitive doc_id and raw counts stay in JSON provenance only, omitted from insertable outline Markdown.
            for md_out, fb_obj in ((plan["outline_markdown"], fb), (en_plan["outline_markdown"], en_plan["reader_feedback"])):
                self.assertNotIn("doc-1", md_out)
                self.assertNotIn("missing_evidence", md_out)
                self.assertNotIn("too_long_or_slow", md_out)
                self.assertNotIn("1 record(s)", md_out)
                self.assertNotIn("记录数", md_out)
                self.assertIn(fb_obj["boundary_note"], md_out)

            # 4. No fabricated feedback when no records or no friction signals exist.
            for doc_key, expected_status, expected_rc in (("doc-missing", "no_records", 0), ("doc-clean", "no_friction_signals", 1)):
                with self.subTest(empty_feedback=doc_key):
                    p = svc.intake("prewrite", topic="T", platform="wechat", locale="en-US", feedback_doc_id=doc_key)
                    self.assertEqual(p["reader_feedback"]["status"], expected_status)
                    self.assertEqual(p["reader_feedback"]["provenance"]["records_count"], expected_rc)
                    self.assertEqual(p["reader_feedback"]["signal_counts"], {})
                    self.assertEqual(p["reader_feedback"]["retest_questions"], [])
                    self.assertNotIn("actionable_question", p["reader_feedback"])
                    self.assertNotIn("Prior Reader Friction Signals", p["outline_markdown"])

            # 5. Disabled when intake is detached or store is disabled (zero telemetry query).
            with mock.patch.object(facade_mod, "is_module_enabled", side_effect=lambda m: m != "stages.intake"), \
                 mock.patch("writehub.stages.intake.prewrite.is_module_enabled", side_effect=lambda m: m != "stages.intake"), \
                 mock.patch.object(facade_mod, "analyze_publish_telemetry", wraps=analyze_publish_telemetry) as spy:
                detached_plan = svc.intake("prewrite", topic="T", platform="wechat", feedback_doc_id="doc-1")
            self.assertEqual(spy.call_count, 0)
            self.assertEqual(detached_plan["status"], "detached")
            self.assertNotIn("reader_feedback", detached_plan)

            no_store_svc = WriteHubService(with_store=False)
            with mock.patch.object(facade_mod, "analyze_publish_telemetry", wraps=analyze_publish_telemetry) as spy:
                nostore_plan = no_store_svc.intake("prewrite", topic="T", platform="wechat", locale="en-US", feedback_doc_id="doc-1")
            self.assertEqual(spy.call_count, 0)
            self.assertEqual(nostore_plan["reader_feedback"]["status"], "store_disabled")
            self.assertNotIn("Prior Reader Friction Signals", nostore_plan["outline_markdown"])

            # 6. MCP tool schemas advertise feedback_doc_id on wh_editorial/wh_capture and audit context on wh_audit.
            tools = {
                t["name"]: t["inputSchema"]["properties"]
                for t in handle_jsonrpc_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, service=svc)["result"]["tools"]
            }
            self.assertEqual(tools["wh_editorial"]["feedback_doc_id"]["type"], "string")
            self.assertEqual(tools["wh_capture"]["feedback_doc_id"]["type"], "string")
            self.assertEqual(tools["wh_audit"]["audience"]["type"], "string")
            self.assertEqual(tools["wh_audit"]["platform"]["type"], "string")
            self.assertEqual(tools["wh_audit"]["locale"].get("enum"), list(SUPPORTED_LOCALES))

    def test_audit_context_truthful_scope_strict_evidence_and_bench(self) -> None:
        svc = WriteHubService(with_store=False)

        # 1. audience/locale/platform wired into audit -> reader_check across facade, CLI, MCP, and HTTP.
        aud = svc.audit(
            "Measured latency dropped to 12ms.",
            "technical_doc",
            use_oss=False,
            audience="SREs",
            locale="en-US",
            platform="RFC",
        )
        self.assertTrue(aud["passed"])
        self.assertTrue(aud["strict_evidence_profile"])
        self.assertEqual(aud["evidence_status"], "strict_profile_missing_evidence")
        self.assertEqual(aud["executed_checks"], ["lint"])
        self.assertEqual(aud["reader_check"]["locale"], "en-US")
        self.assertEqual(aud["reader_check"]["author_context"], {"audience": "SREs", "platform": "RFC"})

        cli_aud = _run_cli_json(
            ["audit", "--text", "Measured latency dropped to 12ms.", "--domain", "technical_doc", "--audience", "SREs", "--locale", "en-US", "--platform", "RFC"],
            svc,
        )
        mcp_aud = _call_mcp(
            "wh_audit",
            {"text": "Measured latency dropped to 12ms.", "domain_id": "technical_doc", "use_oss": False, "audience": "SREs", "locale": "en-US", "platform": "RFC"},
            svc,
        )
        self.assertEqual(cli_aud["reader_check"], aud["reader_check"])
        self.assertEqual(mcp_aud["reader_check"], aud["reader_check"])

        srv = create_http_server("127.0.0.1", 0, with_store=False)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            port = srv.server_address[1]
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            body = json.dumps({
                "text": "Measured latency dropped to 12ms.",
                "domain_id": "technical_doc",
                "use_oss": False,
                "audience": "SREs",
                "locale": "en-US",
                "platform": "RFC",
            }).encode("utf-8")
            conn.request("POST", "/api/audit", body=body, headers={"Content-Type": "application/json", "Content-Length": str(len(body))})
            resp = conn.getresponse()
            http_aud = json.loads(resp.read().decode("utf-8"))
            conn.close()
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(timeout=2)
        self.assertEqual(http_aud["reader_check"], aud["reader_check"])
        self.assertEqual(http_aud["evidence_status"], "strict_profile_missing_evidence")

        # Non-strict profile reports not_supplied without failing.
        non_strict = svc.audit("Plain daily note.", "everyday_bilingual", use_oss=False)
        self.assertFalse(non_strict["strict_evidence_profile"])
        self.assertEqual(non_strict["evidence_status"], "not_supplied")
        self.assertTrue(non_strict["passed"])

        # strict_evidence_profile shared consistently across prewrite, reader_check, and audit.
        for dom_id, expected_strict in (("technical_doc", True), ("everyday_bilingual", False)):
            with self.subTest(strict_shared=dom_id):
                pre = svc.intake("prewrite", topic="T", domain_id=dom_id)
                rch = svc.editorial("reader_check", domain_id=dom_id)
                aud_chk = svc.audit("Plain note.", dom_id, use_oss=False)
                self.assertIs(pre["strict_evidence_profile"], expected_strict)
                self.assertIs(rch["strict_evidence_profile"], expected_strict)
                self.assertIs(aud_chk["strict_evidence_profile"], expected_strict)
                self.assertIs(aud_chk["reader_check"]["strict_evidence_profile"], expected_strict)

        # 2. Detached modules never appear in executed_checks or machine_checked_scope.
        with mock.patch("writehub.surfaces.facade.is_module_enabled", side_effect=lambda m: m != "stages.truth"), \
             mock.patch("writehub.stages.truth.fact_verify.is_module_enabled", side_effect=lambda m: m != "stages.truth"), \
             mock.patch("writehub.stages.truth.provenance.is_module_enabled", side_effect=lambda m: m != "stages.truth"), \
             mock.patch("writehub.stages.truth.cite_check.is_module_enabled", side_effect=lambda m: m != "stages.truth"):
            truth_off = svc.audit(
                "Measured latency is 12ms.",
                "technical_doc",
                evidence_text="Measured latency is 12ms.",
                assignment_prompt="Goal 300%",
                bib_text="10.1000/xyz",
                use_oss=False,
            )
        self.assertEqual(truth_off["executed_checks"], ["lint"])
        self.assertEqual(len(truth_off["reader_check"]["machine_checked_scope"]), 1)
        self.assertEqual(truth_off["evidence_status"], "truth_detached")

        with mock.patch("writehub.surfaces.facade.is_module_enabled", return_value=False), \
             mock.patch("writehub.stages.craft.cn_lint.is_module_enabled", return_value=False), \
             mock.patch("writehub.stages.craft.dynamic_rubric.is_module_enabled", return_value=False), \
             mock.patch("writehub.stages.truth.fact_verify.is_module_enabled", return_value=False):
            all_off = svc.audit("Measured latency is 12ms.", "technical_doc", evidence_text="Measured latency is 12ms.", model_family="gpt", use_oss=False)
        self.assertEqual(all_off["executed_checks"], [])
        self.assertEqual(all_off["reader_check"]["mode"], "static_prompts_only")
        self.assertNotIn("machine_checked_scope", all_off["reader_check"])

        # 3. Bench removes fixed 134ms baseline / 100x claim and labels measurement scope.
        b = svc.bench(iterations=5, include_oss=False)
        self.assertTrue(b["ok"])
        self.assertIn("passed", b)
        self.assertEqual(b["measurement_scope"], "core_lint_only")
        self.assertIn("cold_ms", b["timings_scope"])
        self.assertIn("ms_per_doc", b["timings_scope"])
        self.assertIn("batch_unseen_ms_per_doc", b["timings_scope"])
        for removed in ("v2_baseline_ms", "warm_speedup_vs_v2", "batch_speedup_vs_v2", "speed_100x_passed"):
            self.assertNotIn(removed, b)

    def test_audit_locale_honest_lint_labels_exemplars_and_detached_craft(self) -> None:
        svc = WriteHubService(with_store=False)

        # 1. Draft text participates in locale resolution; explicit locale always wins.
        locale_cases = (
            ("en_draft_technical_doc", "Orders fell 30% in April.", "technical_doc", "", "en-US"),
            ("en_draft_explicit_zh", "Orders fell 30% in April.", "technical_doc", "zh-CN", "zh-CN"),
            ("zh_draft_technical_doc", "四月订单下降了30%。", "technical_doc", "", "zh-CN"),
            ("zh_draft_explicit_en", "四月订单下降了30%。", "technical_doc", "en-US", "en-US"),
        )
        for name, txt, dom, loc, want_loc in locale_cases:
            with self.subTest(locale_case=name):
                aud = svc.audit(txt, dom, locale=loc, use_oss=False)
                self.assertEqual(aud["reader_check"]["locale"], want_loc)
                self.assertEqual(aud["executed_checks"], ["lint"])
                scope = aud["reader_check"]["machine_checked_scope"]
                self.assertEqual(len(scope), 1)
                lbl = scope[0].lower()
                for forbidden in ("grammar", "spelling", "formatting", "harper", "vale", "typos", "lychee", "语法", "拼写", "排版"):
                    self.assertNotIn(forbidden, lbl)

        # 2. External OSS engines are mentioned only when actually executed and available.
        with mock.patch.object(
            facade_mod,
            "run_english_oss_lint",
            return_value={
                "ok": True,
                "status": "ok",
                "available": True,
                "cached": False,
                "engines": {
                    "harper": {"ok": True, "status": "ok", "available": True, "findings_count": 0},
                    "vale": {"ok": False, "status": "unavailable", "available": False, "findings_count": 0},
                },
                "findings_count": 0,
                "findings": [],
            },
        ):
            oss_aud = svc.audit("Orders fell 30% in April.", "technical_doc", use_oss=True)
        self.assertEqual(oss_aud["executed_checks"], ["lint"])
        self.assertIn("harper", oss_aud["reader_check"]["machine_checked_scope"][0])
        self.assertNotIn("vale", oss_aud["reader_check"]["machine_checked_scope"][0])

        # 3. Never claim exemplar comparison for model_family only or blank exemplars; require positive exemplar count.
        for name, kw in (
            ("model_family_only", {"model_family": "gpt"}),
            ("blank_exemplars_only", {"exemplars": ["   ", ""], "model_family": "gpt"}),
        ):
            with self.subTest(exemplar_case=name):
                aud_mf = svc.audit("Orders fell 30% in April.", "technical_doc", use_oss=False, **kw)
                self.assertEqual(aud_mf["dynamic_rubric"]["exemplar_count"], 0)
                self.assertEqual(aud_mf["executed_checks"], ["lint"])
                joined_scope = " ".join(aud_mf["reader_check"]["machine_checked_scope"]).lower()
                self.assertNotIn("exemplar", joined_scope)
                self.assertNotIn("范文", joined_scope)

        aud_ex = svc.audit(
            "Orders fell 30% in April.",
            "technical_doc",
            exemplars=["Short sentence. Direct fact."],
            use_oss=False,
        )
        self.assertEqual(aud_ex["dynamic_rubric"]["exemplar_count"], 1)
        self.assertEqual(aud_ex["executed_checks"], ["lint", "dynamic_rubric"])
        self.assertIn("exemplar", " ".join(aud_ex["reader_check"]["machine_checked_scope"]).lower())

        # 4. Detached stages.craft cannot list lint (even with use_oss=True / check_links=True / exemplars).
        with temporary_disabled_modules(("stages.craft",)):
            det_craft = svc.audit(
                "Orders fell 30% in April.",
                "technical_doc",
                exemplars=["Short sentence. Direct fact."],
                use_oss=True,
                check_links=True,
            )
            self.assertEqual(det_craft["lint"]["status"], "detached")
            self.assertEqual(det_craft["executed_checks"], [])
            self.assertNotIn("lint", det_craft["executed_checks"])
            self.assertEqual(det_craft["reader_check"]["mode"], "static_prompts_only")
            self.assertNotIn("machine_checked_scope", det_craft["reader_check"])

            det_craft_with_ev = svc.audit(
                "Orders fell 30% in April.",
                "technical_doc",
                evidence_text="Orders fell 30% in April.",
                use_oss=True,
            )
            self.assertEqual(det_craft_with_ev["executed_checks"], ["fact_verify"])
            self.assertNotIn("lint", det_craft_with_ev["executed_checks"])
            self.assertEqual(det_craft_with_ev["evidence_status"], "checked")

    def test_audit_unparseable_bibliography_excluded_from_executed_checks(self) -> None:
        svc = WriteHubService(with_store=False)
        bad_bib = svc.audit("Measured latency dropped to 12ms.", "technical_doc", bib_text="not a reference", use_oss=False)
        self.assertFalse(bad_bib["passed"])
        self.assertFalse(bad_bib["cite_check"]["ok"])
        self.assertEqual(bad_bib["cite_check"]["status"], "no_entries_parsed")
        self.assertEqual(bad_bib["cite_check"]["entries_count"], 0)
        self.assertTrue(bool(bad_bib["cite_check"].get("error")))
        self.assertEqual(bad_bib["executed_checks"], ["lint"])
        self.assertNotIn("cite_check", bad_bib["executed_checks"])
        joined_scope = " ".join(bad_bib["reader_check"]["machine_checked_scope"]).lower()
        self.assertNotIn("citation", joined_scope)
        self.assertNotIn("bibliography", joined_scope)

        valid_bib = svc.audit("Measured latency dropped to 12ms.", "technical_doc", bib_text="10.1000/xyz", use_oss=False)
        self.assertEqual(valid_bib["cite_check"]["status"], "ok")
        self.assertEqual(valid_bib["cite_check"]["entries_count"], 1)
        self.assertEqual(valid_bib["executed_checks"], ["lint", "cite_check"])
        self.assertIn("citation", " ".join(valid_bib["reader_check"]["machine_checked_scope"]).lower())


if __name__ == "__main__":
    unittest.main()
