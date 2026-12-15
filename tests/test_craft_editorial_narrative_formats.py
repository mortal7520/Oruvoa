"""Craft tests: editorial playbooks + negation guard + DF-QuAD, narrative POV firewall, Redline DOCX & EPUB 3."""

from __future__ import annotations

import base64
import contextlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from writehub.stages.publish.derive_views import derive_markdown_views, render_svg_card
from writehub.stages.craft.editorial import analyze_de_spin, evaluate_dfquad, run_editorial_playbook, run_hostile_review
from writehub.stages.publish.epub3 import EPUB_MIME, compile_epub3
from writehub.stages.longform.narrative import (
    audit_golden_three,
    build_revision_pages,
    build_rolling_arc_plan,
    check_pov_firewall,
    extract_lorebook,
    fdx_to_fountain,
    fountain_to_fdx,
)
from writehub.stages.publish.redline_docx import build_docx, build_redline_docx
from writehub.stages.craft.voice_span import audit_revision_integrity, audit_voice_drift, extract_voice_dna, reconcile_span_edits
from writehub.surfaces.cli import _build_parser, _dispatch_cli
from writehub.surfaces.facade import WriteHubService
from writehub.surfaces.mcp_server import handle_jsonrpc_request


class TestEditorialNarrativeFormats(unittest.TestCase):
    def test_editorial_playbooks_legal_negation_and_dfquad(self) -> None:
        neg_clause = "Vendor shall NOT have unlimited liability under this Agreement."
        self.assertTrue(run_editorial_playbook(neg_clause, "legal_playbook")["passed"])
        red_clause = "Vendor accepts unlimited liability and Net 120 payment terms."
        red_rep = run_editorial_playbook(red_clause, "legal_playbook")
        self.assertFalse(red_rep["passed"])
        self.assertGreaterEqual(len(red_rep["redline_edits"]), 2)

        pm = run_editorial_playbook("## In-Scope\nCore API\n## Out-of-Scope\nMobile App", "pm_scope_lock")
        self.assertTrue(pm["passed"])
        ds = analyze_de_spin("This revolutionary game-changing tool reserves sole discretion to change terms.")
        self.assertGreaterEqual(len(ds["pushback_questions"]), 2)

        dfq = evaluate_dfquad(
            [{"id": "c1", "base_score": 0.6}, {"id": "a1", "base_score": 0.9}],
            [{"from": "a1", "to": "c1", "relation": "attack"}],
        )
        self.assertLess(dfq["scores"]["c1"], 0.2)
        self.assertIn("c1", dfq["weak_nodes"])

        hr = run_hostile_review("We improved speed without a baseline.", persona="reviewer2")
        self.assertEqual(hr["mode"], "structural_checklist_only")
        self.assertFalse(hr["passed"])

    def test_narrative_golden3_lorebook_pov_firewall_and_fdx(self) -> None:
        g3 = audit_golden_three(["陈野拔刀挡住追杀，欠条染血，门外忽然响起脚步声？"])
        self.assertTrue(g3["passed"])

        lore = extract_lorebook(["林默冷哼一声，随后在混战中身亡。", "次日，林默说道大家跟我走。"])
        self.assertFalse(lore["passed"])
        self.assertEqual(lore["contradictions"][0]["code"], "lore-dead-character-acting")

        secrets = [{"id": "s_killer", "terms": ["幕后黑手是老周"], "known_by": ["老周"], "revealed_in_chapter": 10, "visibility": "detected"}]
        leak = check_pov_firewall("陈野猜到幕后黑手是老周。", pov_character="陈野", chapter_num=3, secrets=secrets)
        self.assertFalse(leak["passed"])
        self.assertEqual(leak["leaks"][0]["code"], "pov-epistemic-leak")
        ok_pov = check_pov_firewall("陈野猜到幕后黑手是老周。", pov_character="陈野", chapter_num=12, secrets=secrets)
        self.assertTrue(ok_pov["passed"])

        arc = build_rolling_arc_plan(5, arc_length=10, active_threads=["debt"])
        self.assertEqual(arc["active_arc"]["arc"], 1)

        fnt = "INT. LAB - NIGHT\n\nALICE\n(quietly)\nShip it.\n"
        fdx = fountain_to_fdx(fnt, title="Demo")
        self.assertIn("<FinalDraft", fdx["fdx_xml"])
        back = fdx_to_fountain(fdx["fdx_xml"])
        self.assertIn("INT. LAB - NIGHT", back["fountain_text"])
        rev = build_revision_pages(fnt, fnt.replace("Ship it.", "Ship v7."))
        self.assertGreaterEqual(rev["changed_lines"], 1)

    def test_redline_docx_and_epub3(self) -> None:
        dx = build_docx("# 通知\n\n各单位请按期完成复核。", title="通知", style="gbt9704")
        self.assertTrue(dx["ok"] and dx["byte_length"] > 300)
        rl = build_redline_docx("Vendor accepts unlimited liability.", edits=[{"target": "unlimited liability", "replacement": "liability capped at 12 months", "rule_id": "red:cap", "comment": "Cap exposure"}])
        self.assertTrue(rl["ok"] and rl["revisions_count"] >= 1 and rl["comments_count"] == 1)
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(rl["docx_base64"])), "r") as zf:
            xml = zf.read("word/document.xml").decode("utf-8")
            self.assertIn("w:del", xml)
            self.assertIn("w:ins", xml)
            self.assertIn("word/comments.xml", zf.namelist())

        ep = compile_epub3("# Ch 1\n\nHello **world**.", title="Book")
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(ep["epub_base64"])), "r") as zf:
            first = zf.infolist()[0]
            self.assertEqual(first.filename, "mimetype")
            self.assertEqual(first.compress_type, zipfile.ZIP_STORED)
            self.assertEqual(zf.read("mimetype").decode("ascii"), EPUB_MIME)

    def test_absorbed_local_gems_voice_span_revision_views_and_overlay(self) -> None:
        import json, os, tempfile
        from pathlib import Path
        from writehub.stages.craft.cn_lint import lint_cn_and_vertical

        dna = extract_voice_dna("我直接说结论。延时从 48ms 降到了 2.4ms！你怎么看？", profile_name="direct")
        drift = audit_voice_drift("我直接说结论。延时从 40ms 降到了 2.4ms！你觉得呢？", dna)
        self.assertTrue(drift["passed"])

        locked_src = "Intro text.\n<!-- lock:start -->\nDo not touch me.\n<!-- lock:end -->\nTail."
        ok_ed = reconcile_span_edits(locked_src, [{"edit_id": "e1", "matched_text": "Intro text.", "replacement": "Lead."}])
        self.assertTrue(ok_ed["passed"] and ok_ed["text"].startswith("Lead."))
        bad_ed = reconcile_span_edits(locked_src, [{"edit_id": "e2", "matched_text": "Do not touch me.", "replacement": "X"}], raise_on_conflict=False)
        self.assertFalse(bad_ed["passed"])

        rev = audit_revision_integrity("Measured 12ms latency.", "Measured latency improved dramatically with zero numbers.")
        self.assertFalse(rev["passed"])
        self.assertIn("12ms", rev["dropped_numbers"])

        views = derive_markdown_views("# Launch\n\nWriteHub v7 cuts 75% bloat.\n\nRuns Harper and Vale natively.", title="WriteHub v7")
        self.assertIn("x_thread", views["views"])
        self.assertIn("xiaohongshu", views["views"])
        svg = render_svg_card("WriteHub v7", "Zero bloat.\nReal OSS engines.", ratio="3:4")
        self.assertIn("<svg", svg["svg"])

        with tempfile.TemporaryDirectory() as tmp:
            ovp = Path(tmp) / "overlay.json"
            ovp.write_text(json.dumps({"blacklist_rules": [{"id": "veto-x", "reason": "vetoed", "patterns": ["forbidden-track-99"]}], "domain_overrides": {"novel_male": {"forbidden_terms": ["禁词甲"]}}}), encoding="utf-8")
            prev = os.environ.get("WRITEHUB_OVERLAY_PATH")
            os.environ["WRITEHUB_OVERLAY_PATH"] = str(ovp)
            try:
                r1 = lint_cn_and_vertical("Launch forbidden-track-99 now.", "tech_security_report")
                self.assertEqual(r1["blocking_count"], 1)
                r2 = lint_cn_and_vertical("他开口提到禁词甲。", "novel_male")
                self.assertEqual(r2["review_count"], 1)
            finally:
                if prev is None:
                    os.environ.pop("WRITEHUB_OVERLAY_PATH", None)
                else:
                    os.environ["WRITEHUB_OVERLAY_PATH"] = prev

    def test_mcp_wh_narrative_schema_and_roundtrip(self) -> None:
        svc = WriteHubService(with_store=False)

        list_resp = json.loads(json.dumps(handle_jsonrpc_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, service=svc)))
        tools = {t["name"]: t for t in list_resp["result"]["tools"]}
        props = tools["wh_narrative"]["inputSchema"]["properties"]

        self.assertEqual(props["chapters"], {"type": "array", "items": {"type": "string"}})

        nonblank_str = {"type": "string", "minLength": 1, "pattern": r"\S"}

        sec_items = props["secrets"]["items"]
        self.assertEqual(props["secrets"]["type"], "array")
        self.assertEqual(props["secrets"]["minItems"], 1)
        self.assertEqual(sec_items["type"], "object")
        self.assertEqual(sec_items["required"], ["terms"])
        self.assertEqual(sec_items["properties"]["terms"]["type"], "array")
        self.assertEqual(sec_items["properties"]["terms"]["minItems"], 1)
        self.assertEqual(sec_items["properties"]["terms"]["items"]["type"], "string")
        self.assertEqual(sec_items["properties"]["terms"]["items"], nonblank_str)
        self.assertEqual(sec_items["properties"]["known_by"], {"type": "array", "items": nonblank_str})
        self.assertNotIn("minItems", sec_items["properties"]["known_by"])
        self.assertEqual(sec_items["properties"]["revealed_in_chapter"], {"type": "integer"})
        for k in ("id", "title", "visibility"):
            self.assertEqual(sec_items["properties"][k]["type"], "string")
        self.assertEqual(sec_items["properties"]["visibility"]["enum"], ["always", "detected", "exclude_when_detected", "never"])

        rc_items = props["rule_changes"]["items"]
        self.assertEqual(props["rule_changes"]["type"], "array")
        self.assertEqual(rc_items["type"], "object")
        self.assertEqual(rc_items["required"], ["superseded_terms"])
        self.assertEqual(rc_items["properties"]["superseded_terms"]["type"], "array")
        self.assertEqual(rc_items["properties"]["superseded_terms"]["minItems"], 1)
        self.assertEqual(rc_items["properties"]["superseded_terms"]["items"]["type"], "string")
        self.assertEqual(rc_items["properties"]["superseded_terms"]["items"], nonblank_str)
        self.assertEqual(rc_items["properties"]["changed_at_chapter"], {"type": "integer"})
        for k in ("reason", "rule_id"):
            self.assertEqual(rc_items["properties"][k]["type"], "string")

        def _call(rid: int, arguments: dict) -> dict:
            req = json.loads(json.dumps({"jsonrpc": "2.0", "id": rid, "method": "tools/call", "params": {"name": "wh_narrative", "arguments": arguments}}))
            return json.loads(json.dumps(handle_jsonrpc_request(req, service=svc)))

        secrets = [{"id": "s_killer", "terms": ["幕后黑手是老周"], "known_by": ["老周"], "revealed_in_chapter": 10, "visibility": "detected"}]
        leak_resp = _call(2, {"action": "pov_firewall", "text": "陈野猜到幕后黑手是老周。", "pov_character": "陈野", "chapter_num": 3, "secrets": secrets})
        leak_payload = leak_resp["result"]["structuredContent"]
        self.assertEqual(json.loads(leak_resp["result"]["content"][0]["text"]), leak_payload)
        self.assertFalse(leak_payload["passed"])
        self.assertEqual(leak_payload["leaks"][0]["code"], "pov-epistemic-leak")

        safe_rev = _call(3, {"action": "pov_firewall", "text": "陈野猜到幕后黑手是老周。", "pov_character": "陈野", "chapter_num": 10, "secrets": secrets})
        self.assertTrue(safe_rev["result"]["structuredContent"]["passed"])
        safe_knower = _call(4, {"action": "pov_firewall", "text": "老周早知道幕后黑手是老周。", "pov_character": "老周", "chapter_num": 3, "secrets": secrets})
        self.assertTrue(safe_knower["result"]["structuredContent"]["passed"])

        rule_changes = [{"rule_id": "r_sect", "changed_at_chapter": 2, "superseded_terms": ["青云宗"], "reason": "宗门改名"}]
        debt_resp = _call(5, {"action": "propagation_debts", "chapters": ["第一章：青云宗收徒。", "第二章：改名为玄岳宗。"], "rule_changes": rule_changes})
        debt_payload = debt_resp["result"]["structuredContent"]
        self.assertEqual(debt_payload["debts_count"], 1)
        self.assertEqual(debt_payload["debts"][0]["chapter_index"], 1)
        self.assertEqual(debt_payload["debts"][0]["matched_superseded_terms"], ["青云宗"])

        no_debt = _call(6, {"action": "propagation_debts", "chapters": ["第一章：山门初开。", "第二章：青云宗改名为玄岳宗。"], "rule_changes": rule_changes})
        self.assertEqual(no_debt["result"]["structuredContent"]["debts_count"], 0)
        self.assertEqual(no_debt["result"]["structuredContent"]["debts"], [])

        invalid_cases = [
            ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "secrets": ["RAW_SECRET_TOKEN"]}, "secrets[0]", "RAW_SECRET_TOKEN"),
            ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "secrets": "RAW_SECRET_TOKEN"}, "secrets", "RAW_SECRET_TOKEN"),
            ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "secrets": [{}]}, "secrets[0]", ""),
            ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "secrets": [{"id": "s1"}]}, "secrets[0].terms", ""),
            ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "secrets": [{"terms": []}]}, "secrets[0].terms", ""),
            ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "secrets": [{"terms": "RAW_TERM_TOKEN"}]}, "secrets[0].terms", "RAW_TERM_TOKEN"),
            ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "secrets": [{"terms": ["ok", "  "]}]}, "secrets[0].terms[1]", ""),
            ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "secrets": [{"terms": [123]}]}, "secrets[0].terms[0]", ""),
            ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "secrets": [{"terms": ["ok"], "known_by": "老周"}]}, "secrets[0].known_by", "老周"),
            ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "secrets": [{"terms": ["ok"], "known_by": ["老周", "  "]}]}, "secrets[0].known_by[1]", ""),
            ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "secrets": [{"terms": ["ok"], "visibility": "RAW_VIS_TOKEN"}]}, "secrets[0].visibility", "RAW_VIS_TOKEN"),
            ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "secrets": [{"terms": ["ok"], "visibility": "DETECTED"}]}, "secrets[0].visibility", "DETECTED"),
            ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "secrets": [{"terms": ["ok"], "visibility": 123}]}, "secrets[0].visibility", "123"),
            ({"action": "pov_firewall", "text": "x", "pov_character": ["RAW_POV_TOKEN"], "secrets": [{"terms": ["ok"]}]}, "pov_character", "RAW_POV_TOKEN"),
            ({"action": "pov_firewall", "text": "x", "pov_character": 123, "secrets": [{"terms": ["ok"]}]}, "pov_character", "123"),
            ({"action": "pov_firewall", "text": "x", "pov_character": None, "secrets": [{"terms": ["ok"]}]}, "pov_character", ""),
            ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "secrets": [{"terms": ["ok"], "revealed_in_chapter": "10"}]}, "secrets[0].revealed_in_chapter", "10"),
            ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "chapter_num": True, "secrets": [{"terms": ["ok"]}]}, "chapter_num", ""),
            ({"action": "propagation_debts", "chapters": ["ch1"], "rule_changes": ["RAW_RULE_TOKEN"]}, "rule_changes[0]", "RAW_RULE_TOKEN"),
            ({"action": "propagation_debts", "chapters": "RAW_CH_TOKEN", "rule_changes": []}, "chapters", "RAW_CH_TOKEN"),
            ({"action": "propagation_debts", "chapters": ["ch1"], "rule_changes": [{}]}, "rule_changes[0]", ""),
            ({"action": "propagation_debts", "chapters": ["ch1"], "rule_changes": [{"superseded_terms": "RAW_TERM_TOKEN"}]}, "rule_changes[0].superseded_terms", "RAW_TERM_TOKEN"),
            ({"action": "propagation_debts", "chapters": ["ch1"], "rule_changes": [{"superseded_terms": ["  "]}]}, "rule_changes[0].superseded_terms[0]", ""),
            ({"action": "propagation_debts", "chapters": ["ch1"], "rule_changes": [{"superseded_terms": ["ok"], "changed_at_chapter": "2"}]}, "rule_changes[0].changed_at_chapter", ""),
        ]
        for idx, (bad_args, expected_path, raw_sentinel) in enumerate(invalid_cases, 10):
            err_resp = _call(idx, bad_args)
            self.assertIn("error", err_resp, f"Expected error for case {idx}")
            self.assertEqual(err_resp["error"]["code"], -32602)
            self.assertIn(expected_path, err_resp["error"]["message"])
            if raw_sentinel:
                self.assertNotIn(raw_sentinel, err_resp["error"]["message"])

    def test_narrative_integer_normalization_and_rejections(self) -> None:
        svc = WriteHubService(with_store=False)

        def _call(rid: int, arguments: dict) -> dict:
            req = json.loads(json.dumps({"jsonrpc": "2.0", "id": rid, "method": "tools/call", "params": {"name": "wh_narrative", "arguments": arguments}}))
            return json.loads(json.dumps(handle_jsonrpc_request(req, service=svc)))

        secrets_float = [{"id": "s_killer", "terms": ["幕后黑手是老周"], "known_by": ["老周"], "revealed_in_chapter": 10.0, "visibility": "detected"}]
        leak_payload = _call(1, {"action": "pov_firewall", "text": "陈野猜到幕后黑手是老周。", "pov_character": "陈野", "chapter_num": 3.0, "secrets": secrets_float})["result"]["structuredContent"]
        self.assertFalse(leak_payload["passed"])
        self.assertIs(type(leak_payload["chapter"]), int)
        self.assertEqual(leak_payload["chapter"], 3)
        self.assertEqual(leak_payload["leaks"][0]["code"], "pov-epistemic-leak")
        self.assertIs(type(leak_payload["leaks"][0]["chapter"]), int)
        self.assertEqual(leak_payload["leaks"][0]["chapter"], 3)
        self.assertIs(type(leak_payload["leaks"][0]["revealed_in_chapter"]), int)
        self.assertEqual(leak_payload["leaks"][0]["revealed_in_chapter"], 10)

        safe_payload = _call(2, {"action": "pov_firewall", "text": "陈野猜到幕后黑手是老周。", "pov_character": "陈野", "chapter_num": 10.0, "secrets": secrets_float})["result"]["structuredContent"]
        self.assertTrue(safe_payload["passed"])
        self.assertIs(type(safe_payload["chapter"]), int)
        self.assertEqual(safe_payload["chapter"], 10)

        rc_float = [{"rule_id": "r_sect", "changed_at_chapter": 2.0, "superseded_terms": ["青云宗"], "reason": "宗门改名"}]
        debt_payload = _call(3, {"action": "propagation_debts", "chapters": ["第一章：青云宗收徒。", "第二章：改名为玄岳宗。"], "rule_changes": rc_float})["result"]["structuredContent"]
        self.assertEqual(debt_payload["debts_count"], 1)
        self.assertEqual(debt_payload["debts"][0]["chapter_index"], 1)
        self.assertIs(type(debt_payload["debts"][0]["changed_at_chapter"]), int)
        self.assertEqual(debt_payload["debts"][0]["changed_at_chapter"], 2)

        bad_ints = (3.5, True, False, "3", float("nan"), float("inf"), float("-inf"))
        rid = 10
        for bad in bad_ints:
            cases = (
                ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "chapter_num": bad, "secrets": [{"terms": ["ok"]}]}, "chapter_num"),
                ({"action": "pov_firewall", "text": "x", "pov_character": "陈野", "secrets": [{"terms": ["ok0"]}, {"terms": ["ok"], "revealed_in_chapter": bad}]}, "secrets[1].revealed_in_chapter"),
                ({"action": "propagation_debts", "chapters": ["ch1"], "rule_changes": [{"superseded_terms": ["ok0"]}, {"superseded_terms": ["ok"], "changed_at_chapter": bad}]}, "rule_changes[1].changed_at_chapter"),
            )
            for args, expected_path in cases:
                with self.subTest(path=expected_path, bad=bad):
                    err_resp = _call(rid, args)
                    rid += 1
                    self.assertIn("error", err_resp)
                    self.assertEqual(err_resp["error"]["code"], -32602)
                    self.assertIn(expected_path, err_resp["error"]["message"])

    def test_cli_narrative_json_arrays_and_invalid_string_lists(self) -> None:
        svc = WriteHubService(with_store=False)
        parser = _build_parser()

        def _run_cli(argv: list[str]) -> tuple[int, dict]:
            args = parser.parse_args(argv)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = _dispatch_cli(args, svc)
            return rc, json.loads(buf.getvalue())

        secrets = [{"id": "s_killer", "terms": ["幕后黑手是老周"], "known_by": ["老周"], "revealed_in_chapter": 10, "visibility": "detected"}]
        rule_changes = [{"rule_id": "r_sect", "changed_at_chapter": 2, "superseded_terms": ["青云宗"], "reason": "宗门改名"}]

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            secrets_file = tmp_dir / "secrets.json"
            secrets_file.write_text(json.dumps(secrets, ensure_ascii=False), encoding="utf-8")
            rules_file = tmp_dir / "rule_changes.json"
            rules_file.write_text(json.dumps(rule_changes, ensure_ascii=False), encoding="utf-8")
            bad_secrets_file = tmp_dir / "bad_secrets.json"
            bad_secrets_file.write_text(json.dumps(["RAW_SECRET_TOKEN"]), encoding="utf-8")
            bad_rules_file = tmp_dir / "bad_rules.json"
            bad_rules_file.write_text(json.dumps(["RAW_RULE_TOKEN"]), encoding="utf-8")

            leak_rc, leak_payload = _run_cli([
                "narrative", "pov_firewall",
                "--text", "陈野猜到幕后黑手是老周。",
                "--pov", "陈野",
                "--chapter", "3",
                "--secrets", str(secrets_file),
            ])
            self.assertEqual(leak_rc, 1)
            self.assertFalse(leak_payload["passed"])
            self.assertEqual(leak_payload["leaks"][0]["code"], "pov-epistemic-leak")

            safe_rev_rc, safe_rev_payload = _run_cli([
                "narrative", "pov_firewall",
                "--text", "陈野猜到幕后黑手是老周。",
                "--pov", "陈野",
                "--chapter", "10",
                "--secrets", str(secrets_file),
            ])
            self.assertEqual(safe_rev_rc, 0)
            self.assertTrue(safe_rev_payload["passed"])
            self.assertEqual(safe_rev_payload["leaks"], [])

            safe_knower_rc, safe_knower_payload = _run_cli([
                "narrative", "pov_firewall",
                "--text", "老周早知道幕后黑手是老周。",
                "--pov", "老周",
                "--chapter", "3",
                "--secrets", str(secrets_file),
            ])
            self.assertEqual(safe_knower_rc, 0)
            self.assertTrue(safe_knower_payload["passed"])
            self.assertEqual(safe_knower_payload["leaks"], [])

            debt_rc, debt_payload = _run_cli([
                "narrative", "propagation_debts",
                "--text", "\n---\n".join(["第一章：青云宗收徒。", "第二章：改名为玄岳宗。"]),
                "--rule-changes", str(rules_file),
            ])
            self.assertEqual(debt_rc, 0)
            self.assertEqual(debt_payload["debts_count"], 1)
            self.assertEqual(debt_payload["debts"][0]["chapter_index"], 1)
            self.assertEqual(debt_payload["debts"][0]["matched_superseded_terms"], ["青云宗"])

            no_debt_rc, no_debt_payload = _run_cli([
                "narrative", "propagation_debts",
                "--text", "\n---\n".join(["第一章：山门初开。", "第二章：青云宗改名为玄岳宗。"]),
                "--rule-changes", str(rules_file),
            ])
            self.assertEqual(no_debt_rc, 0)
            self.assertEqual(no_debt_payload["debts_count"], 0)
            self.assertEqual(no_debt_payload["debts"], [])

            bad_sec_args = parser.parse_args([
                "narrative", "pov_firewall",
                "--text", "x",
                "--pov", "陈野",
                "--chapter", "3",
                "--secrets", str(bad_secrets_file),
            ])
            with self.assertRaises(ValueError) as sec_ctx:
                with contextlib.redirect_stdout(io.StringIO()):
                    _dispatch_cli(bad_sec_args, svc)
            self.assertIn("secrets[0]", str(sec_ctx.exception))
            self.assertNotIn("RAW_SECRET_TOKEN", str(sec_ctx.exception))

            bad_rule_args = parser.parse_args([
                "narrative", "propagation_debts",
                "--text", "ch1",
                "--rule-changes", str(bad_rules_file),
            ])
            with self.assertRaises(ValueError) as rule_ctx:
                with contextlib.redirect_stdout(io.StringIO()):
                    _dispatch_cli(bad_rule_args, svc)
            self.assertIn("rule_changes[0]", str(rule_ctx.exception))
            self.assertNotIn("RAW_RULE_TOKEN", str(rule_ctx.exception))


if __name__ == "__main__":
    unittest.main()
