"""Craft tests: editorial playbooks + negation guard + DF-QuAD, narrative POV firewall, Redline DOCX & EPUB 3."""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import types
import unittest
from unittest import mock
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
    parse_fountain,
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

    def test_fdx_to_fountain_character_cues_and_roundtrip(self) -> None:
        cases = [
            ("chinese", "Character", "陈野", "@陈野", "Character", "陈野"),
            ("mixed_case", "Character", "Dr. Chen", "@Dr. Chen", "Character", "Dr. Chen"),
            ("one_letter", "Character", "M", "@M", "Character", "M"),
            ("upper", "Character", "ALICE", "ALICE", "Character", "ALICE"),
            ("upper_ext", "Character", "BOB (V.O.)", "BOB (V.O.)", "Character", "BOB (V.O.)"),
            ("trailing_dot", "Character", "JOHN JR.", "@JOHN JR.", "Character", "JOHN JR."),
            ("trailing_bang", "Character", "HEY!", "@HEY!", "Character", "HEY!"),
            ("trailing_q", "Character", "WHO?", "@WHO?", "Character", "WHO?"),
            ("lower_ext", "Character", "CHEN (off screen)", "@CHEN (off screen)", "Character", "CHEN (off screen)"),
            ("already_at", "Character", "@陈野", "@陈野", "Character", "陈野"),
            ("already_at_lower_ext", "Character", "@CHEN (off screen)", "@CHEN (off screen)", "Character", "CHEN (off screen)"),
            ("scene_like_char", "Character", "INT. GUARD", "@INT. GUARD", "Character", "INT. GUARD"),
            ("action_zh", "Action", "林默推门而入。", "林默推门而入。", "Action", "林默推门而入。"),
            ("action_mixed", "Action", "Alice checks the lock.", "Alice checks the lock.", "Action", "Alice checks the lock."),
            ("action_upper_dot", "Action", "JOHN JR.", "JOHN JR.", "Action", "JOHN JR."),
            ("action_upper_bang", "Action", "HEY!", "HEY!", "Action", "HEY!"),
            ("action_bare_at", "Action", "@", "@", "Action", "@"),
            ("action_at_en", "Action", "@Mira logs off.", "!@Mira logs off.", "Action", "@Mira logs off."),
            ("action_at_zh", "Action", "@小明走了。", "!@小明走了。", "Action", "@小明走了。"),
            ("action_bang", "Action", "!Look!", "!!Look!", "Action", "!Look!"),
            ("action_double_bang_at", "Action", "!!@literal", "!!!@literal", "Action", "!!@literal"),
            ("action_bang_at", "Action", "!@Focus.", "!!@Focus.", "Action", "!@Focus."),
            ("action_bare_bang", "Action", "!", "!!", "Action", "!"),
            ("action_upper_cue", "Action", "MIRA", "!MIRA", "Action", "MIRA"),
        ]
        for name, ptype, raw_text, expected_line, parsed_type, parsed_text in cases:
            with self.subTest(case=name):
                xml = (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    f'<FinalDraft><Content><Paragraph Type="{ptype}"><Text>{raw_text}</Text></Paragraph>'
                    + ('<Paragraph Type="Dialogue"><Text>收到。</Text></Paragraph>' if ptype == "Character" else "")
                    + "</Content></FinalDraft>"
                )
                fountain = fdx_to_fountain(xml)["fountain_text"]
                lines = fountain.splitlines()
                self.assertEqual(lines[0], expected_line)
                self.assertNotIn("@@", fountain)
                if ptype == "Character":
                    self.assertEqual(lines[1], "收到。")
                elems = parse_fountain(fountain)
                self.assertEqual(elems[0], {"type": parsed_type, "text": parsed_text})
                if ptype == "Character":
                    self.assertEqual(elems[1], {"type": "Dialogue", "text": "收到。"})

        script = (
            "INT. 茶馆 - 夜\n\n"
            "雨点敲打窗棂。\n\n"
            "@陈野\n"
            "(低声)\n"
            "茶凉了。\n\n"
            "@林默\n"
            "人还没到。\n\n"
            "ALICE\n"
            "Check the latch.\n\n"
            "BOB (V.O.)\n"
            "Already locked.\n\n"
            "@Dr. Chen\n"
            "Wait outside.\n\n"
            "@JOHN JR.\n"
            "Right behind you.\n\n"
            "@CHEN (off screen)\n"
            "Hold the door.\n\n"
            "@M\n"
            "Copy.\n\n"
            "Door swings open.\n"
        )
        expected_elems = parse_fountain(script)
        fdx = fountain_to_fdx(script, title="Bilingual")
        back = fdx_to_fountain(fdx["fdx_xml"])
        self.assertEqual(back["fountain_text"], script)
        self.assertEqual(parse_fountain(back["fountain_text"]), expected_elems)

        self.assertEqual(parse_fountain("!\n"), [{"type": "Action", "text": "!"}])
        action_script = (
            "ALICE\n"
            "!Wait!\n\n"
            "!@Mira logs off.\n\n"
            "!@小明走了。\n\n"
            "!!Look!\n\n"
            "!!!@literal\n\n"
            "!!@Focus.\n\n"
            "!MIRA\n"
        )
        action_elems = parse_fountain(action_script)
        self.assertEqual(
            action_elems,
            [
                {"type": "Character", "text": "ALICE"},
                {"type": "Dialogue", "text": "!Wait!"},
                {"type": "Action", "text": "@Mira logs off."},
                {"type": "Action", "text": "@小明走了。"},
                {"type": "Action", "text": "!Look!"},
                {"type": "Action", "text": "!!@literal"},
                {"type": "Action", "text": "!@Focus."},
                {"type": "Action", "text": "MIRA"},
            ],
        )
        action_back = fdx_to_fountain(fountain_to_fdx(action_script, title="Actions")["fdx_xml"])
        self.assertEqual(action_back["fountain_text"], action_script)
        self.assertEqual(parse_fountain(action_back["fountain_text"]), action_elems)

        forced_action_cases = [
            ("scene_en", "!INT. OFFICE - DAY", "INT. OFFICE - DAY"),
            ("scene_ext_space", "!EXT Riverside - Morning", "EXT Riverside - Morning"),
            ("scene_est_dot", "!EST. Lake - Day", "EST. Lake - Day"),
            ("scene_dot", "!.FLASHBACK", ".FLASHBACK"),
            ("scene_zh", "!内景 走廊", "内景 走廊"),
            ("trans_cut", "!CUT TO:", "CUT TO:"),
            ("trans_match_cut", "!MATCH CUT TO:", "MATCH CUT TO:"),
            ("trans_gt", "!> Run", "> Run"),
            ("trans_zh", "!切至：", "切至："),
            ("section_hash", "!# Chapter one", "# Chapter one"),
            ("page_break", "!===", "==="),
            ("lyric_tilde", "!~Sing", "~Sing"),
            ("synopsis_eq", "!=Note", "=Note"),
            ("note_brackets", "![[note]]", "[[note]]"),
            ("boneyard", "!/* notes */", "/* notes */"),
            ("title_meta", "!Title: A story", "Title: A story"),
        ]
        for name, line, expected_text in forced_action_cases:
            with self.subTest(forced_action=name):
                src = f"{line}\n"
                elems = parse_fountain(src)
                self.assertEqual(elems, [{"type": "Action", "text": expected_text}])
                back_text = fdx_to_fountain(fountain_to_fdx(src, title="Forced")["fdx_xml"])["fountain_text"]
                self.assertEqual(back_text, src)
                self.assertEqual(parse_fountain(back_text), elems)

        with self.assertRaises(ValueError):
            fdx_to_fountain('<!DOCTYPE x [<!ENTITY a "b">]><FinalDraft/>')
        with self.assertRaises(ValueError):
            fdx_to_fountain("<FinalDraft><Content></FinalDraft>")

    def test_fdx_to_fountain_multiline_action_escaping(self) -> None:
        def _wrap(body: str) -> str:
            return f'<?xml version="1.0" encoding="UTF-8"?><FinalDraft><Content>{body}</Content></FinalDraft>'

        interior_rows = [
            ("Rain falls.", "Rain falls."),
            ("MIRA", "!MIRA"),
            ("(quietly)", "(quietly)"),
            ("She runs.", "She runs."),
            ("INT. LAB - NIGHT", "!INT. LAB - NIGHT"),
            (".FLASHBACK", "!.FLASHBACK"),
            ("内景 走廊", "!内景 走廊"),
            ("CUT TO:", "!CUT TO:"),
            ("> Run", "!> Run"),
            ("切至：", "!切至："),
            ("@Mira logs off.", "!@Mira logs off."),
            ("@小明走了。", "!@小明走了。"),
            ("@", "@"),
            ("!Look!", "!!Look!"),
            ("!@Focus.", "!!@Focus."),
            ("!", "!!"),
        ]
        interior_body = "&#10;".join(raw.replace(">", "&gt;") for raw, _ in interior_rows)
        fountain = fdx_to_fountain(_wrap(f'<Paragraph Type="Action"><Text>{interior_body}</Text></Paragraph>'))["fountain_text"]
        self.assertEqual(fountain.splitlines(), [exp for _, exp in interior_rows])
        self.assertEqual(
            parse_fountain(fountain),
            [{"type": "Action", "text": raw} for raw, _ in interior_rows],
        )

        multiline_cases = [
            (
                "leading_char_cue",
                '<Paragraph Type="Action"><Text>MIRA&#10;She runs.</Text></Paragraph>',
                ["!MIRA", "She runs."],
                ["MIRA", "She runs."],
            ),
            (
                "preserve_whitespace_and_crlf_cr",
                '<Paragraph Type="Action"><Text>Rain.  &#13;&#10;  She steps back.&#10;  MIRA  &#13;  CUT TO:&#10;  !Bang</Text></Paragraph>',
                ["Rain.  ", "  She steps back.", "!  MIRA  ", "!  CUT TO:", "!  !Bang"],
                ["Rain.", "She steps back.", "  MIRA", "  CUT TO:", "  !Bang"],
            ),
            (
                "blank_interior_line_and_runs",
                '<Paragraph Type="Action"><Text>Rain falls.&#10;   &#10;</Text><Text>MIRA&#10;INT. HALL</Text></Paragraph>',
                ["Rain falls.", "", "!MIRA", "!INT. HALL"],
                ["Rain falls.", "MIRA", "INT. HALL"],
            ),
        ]
        for name, para_xml, exp_lines, exp_texts in multiline_cases:
            with self.subTest(multiline_action=name):
                out_text = fdx_to_fountain(_wrap(para_xml))["fountain_text"]
                self.assertEqual(out_text.splitlines(), exp_lines)
                self.assertEqual(
                    parse_fountain(out_text),
                    [{"type": "Action", "text": t} for t in exp_texts],
                )

        adjacent_fountain = fdx_to_fountain(
            _wrap(
                '<Paragraph Type="Character"><Text>ALICE</Text></Paragraph>'
                '<Paragraph Type="Dialogue"><Text>Hold on.</Text></Paragraph>'
                '<Paragraph Type="Action"><Text>Rain falls.&#10;MIRA&#10;She runs.</Text></Paragraph>'
                '<Paragraph Type="Character"><Text>BOB</Text></Paragraph>'
                '<Paragraph Type="Dialogue"><Text>Go.</Text></Paragraph>'
            )
        )["fountain_text"]
        self.assertEqual(
            parse_fountain(adjacent_fountain),
            [
                {"type": "Character", "text": "ALICE"},
                {"type": "Dialogue", "text": "Hold on."},
                {"type": "Action", "text": "Rain falls."},
                {"type": "Action", "text": "MIRA"},
                {"type": "Action", "text": "She runs."},
                {"type": "Character", "text": "BOB"},
                {"type": "Dialogue", "text": "Go."},
            ],
        )

    def test_fdx_to_fountain_action_first_line_leading_whitespace(self) -> None:
        for src in [
            "!  She steps back.\n",
            "!\tShe steps back.\n",
            "!  MIRA\n",
            "!  CUT TO:\n",
            "!  INT. LAB - NIGHT\n",
            "!  @Mira logs off.\n",
            "!  !Bang\n",
        ]:
            with self.subTest(src=src):
                elems = parse_fountain(src)
                back = fdx_to_fountain(fountain_to_fdx(src, title="Indent")["fdx_xml"])["fountain_text"]
                self.assertEqual(back, src)
                self.assertEqual(parse_fountain(back), elems)

        run_xml = (
            '<?xml version="1.0" encoding="UTF-8"?><FinalDraft><Content>'
            '<Paragraph Type="Action"><Text>  </Text><Text>She steps back.&#10;  Still indented.</Text></Paragraph>'
            "</Content></FinalDraft>"
        )
        run_fountain = fdx_to_fountain(run_xml)["fountain_text"]
        self.assertEqual(run_fountain.splitlines(), ["!  She steps back.", "  Still indented."])
        self.assertEqual(
            parse_fountain(run_fountain),
            [
                {"type": "Action", "text": "  She steps back."},
                {"type": "Action", "text": "Still indented."},
            ],
        )

        trim_xml = (
            '<?xml version="1.0" encoding="UTF-8"?><FinalDraft><Content>'
            '<Paragraph Type="Action"><Text>   &#10;  </Text></Paragraph>'
            '<Paragraph Type="Character"><Text>  ALICE  </Text></Paragraph>'
            '<Paragraph Type="Dialogue"><Text>  Hold on.  </Text></Paragraph>'
            "</Content></FinalDraft>"
        )
        trim_fountain = fdx_to_fountain(trim_xml)["fountain_text"]
        self.assertEqual(trim_fountain, "ALICE\nHold on.\n")
        self.assertEqual(
            parse_fountain(trim_fountain),
            [
                {"type": "Character", "text": "ALICE"},
                {"type": "Dialogue", "text": "Hold on."},
            ],
        )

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

    def test_cli_narrative_canon_file_happy_paths_and_help(self) -> None:
        svc = WriteHubService(with_store=False)
        parser = _build_parser()

        help_buf = io.StringIO()
        with contextlib.redirect_stdout(help_buf):
            with self.assertRaises(SystemExit) as help_exc:
                parser.parse_args(["narrative", "--help"])
        self.assertEqual(help_exc.exception.code, 0)
        help_text = " ".join(help_buf.getvalue().split())
        self.assertIn("--canon-file", help_text)
        self.assertIn("sibling chapters/", help_text)

        class _NoStdin:
            def isatty(self) -> bool:
                return False

            def read(self) -> str:
                raise AssertionError("stdin must be skipped in canon mode")

        def _run_cli(argv: list[str]) -> tuple[int, dict]:
            args = parser.parse_args(argv)
            buf = io.StringIO()
            with mock.patch.object(sys, "stdin", _NoStdin()):
                with contextlib.redirect_stdout(buf):
                    rc = _dispatch_cli(args, svc)
            return rc, json.loads(buf.getvalue())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ch_dir = root / "chapters"
            ch_dir.mkdir()
            (ch_dir / "ch01.txt").write_text("Mira spots the silver key and a brass wick.", encoding="utf-8-sig")
            (ch_dir / "ch02.txt").write_text("Taro hides the silver key beside an iron wick.", encoding="utf-8")
            (ch_dir / "ch03.txt").write_text("Mira opens the vault with the silver key and brass wick.", encoding="utf-8")

            canon = {
                "chapters_dir": str(root / "nonexistent_decoy"),
                "chapter_files": [str(root / "outside_should_never_be_read.txt")],
                "pov_by_chapter": {"1": "Mira", "2": "Taro", "3": "Mira"},
                "knowledge_ledger": [
                    {
                        "fact_id": "fact_vault",
                        "forbidden_premature_leak_patterns": ["silver key"],
                        "known_by": ["Taro"],
                        "reveal_floor_unit": 3,
                    },
                    {
                        "fact_id": "fact_unrevealed",
                        "forbidden_premature_leak_patterns": ["hidden map"],
                        "known_by": [],
                        "reveal_floor_unit": 5,
                    },
                ],
                "props": [
                    {
                        "prop_id": "prop_lamp",
                        "forbidden_materials": ["brass wick"],
                        "changed_at_chapter": 2,
                    }
                ],
            }
            canon_file = root / "canon.json"
            canon_file.write_text(json.dumps(canon, ensure_ascii=False), encoding="utf-8-sig")

            leak_rc, leak_out = _run_cli([
                "narrative", "pov_firewall",
                "--canon-file", str(canon_file),
                "--chapter", "1",
            ])
            self.assertEqual(leak_rc, 1)
            self.assertFalse(leak_out["passed"])
            self.assertEqual(leak_out["pov_character"], "Mira")
            self.assertEqual(leak_out["chapter"], 1)
            self.assertEqual(leak_out["leaks"][0]["secret_id"], "fact_vault")
            self.assertEqual(leak_out["leaks"][0]["leaked_terms"], ["silver key"])
            self.assertIn("literal", leak_out["note"].lower())
            self.assertIn("not semantic proof", leak_out["note"].lower())

            knower_rc, knower_out = _run_cli([
                "narrative", "pov_firewall",
                "--canon-file", str(canon_file),
                "--chapter", "2",
            ])
            self.assertEqual(knower_rc, 0)
            self.assertTrue(knower_out["passed"])
            self.assertEqual(knower_out["pov_character"], "Taro")
            self.assertIn("not semantic proof", knower_out["note"].lower())

            reveal_rc, reveal_out = _run_cli([
                "narrative", "pov_firewall",
                "--canon-file", str(canon_file),
                "--chapter", "3",
            ])
            self.assertEqual(reveal_rc, 0)
            self.assertTrue(reveal_out["passed"])

            debt_rc, debt_out = _run_cli([
                "narrative", "propagation_debts",
                "--canon-file", str(canon_file),
            ])
            self.assertEqual(debt_rc, 0)
            self.assertEqual(debt_out["debts_count"], 1)
            self.assertEqual(debt_out["debts"][0]["chapter_index"], 1)
            self.assertEqual(debt_out["debts"][0]["matched_superseded_terms"], ["brass wick"])
            self.assertEqual(debt_out["debts"][0]["reason"], "prop_lamp")
            self.assertIn("not semantic proof", debt_out["note"].lower())

            # Verify numeric ordering across 10 chapters (ch09 before ch10)
            num_dir = root / "numeric"
            (num_dir / "chapters").mkdir(parents=True)
            for idx in range(1, 11):
                body = f"Chapter {idx} copper pin." if idx in (9, 10) else f"Chapter {idx} clean."
                (num_dir / "chapters" / f"ch{idx:02d}.txt").write_text(body, encoding="utf-8")
            num_canon = num_dir / "canon.json"
            num_canon.write_text(
                json.dumps({"props": [{"prop_id": "prop_pin", "forbidden_materials": ["copper pin"], "changed_at_chapter": 10}]}),
                encoding="utf-8",
            )
            num_rc, num_out = _run_cli(["narrative", "propagation_debts", "--canon-file", str(num_canon)])
            self.assertEqual(num_rc, 0)
            self.assertEqual(num_out["debts_count"], 1)
            self.assertEqual(num_out["debts"][0]["chapter_index"], 9)

    def test_cli_narrative_canon_file_rejections(self) -> None:
        svc = WriteHubService(with_store=False)
        parser = _build_parser()

        def _assert_err(argv: list[str], *expected_substrs: str) -> None:
            args = parser.parse_args(argv)
            with self.assertRaises(ValueError) as ctx:
                with contextlib.redirect_stdout(io.StringIO()):
                    _dispatch_cli(args, svc)
            msg = str(ctx.exception)
            for expected_substr in expected_substrs:
                self.assertIn(expected_substr, msg)

        base_canon = {
            "pov_by_chapter": {"1": "Mira", "2": "Taro"},
            "knowledge_ledger": [
                {
                    "fact_id": "fact_vault",
                    "forbidden_premature_leak_patterns": ["silver key"],
                    "known_by": ["Taro"],
                    "reveal_floor_unit": 2,
                }
            ],
            "props": [
                {
                    "prop_id": "prop_lamp",
                    "forbidden_materials": ["brass wick"],
                    "changed_at_chapter": 2,
                }
            ],
        }

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ok_dir = root / "ok"
            (ok_dir / "chapters").mkdir(parents=True)
            (ok_dir / "chapters" / "ch01.txt").write_text("Chapter one.", encoding="utf-8")
            (ok_dir / "chapters" / "ch02.txt").write_text("Chapter two.", encoding="utf-8")
            ok_canon = ok_dir / "canon.json"
            ok_canon.write_text(json.dumps(base_canon), encoding="utf-8")

            # Other actions, mixed flags, non-positive --chapter
            _assert_err(["narrative", "golden3", "--canon-file", str(ok_canon)], "only supported")
            for extra in (
                ["--text", "inline"],
                ["--file", str(ok_canon)],
                ["--pov", "Mira"],
                ["--secrets", "[]"],
                ["--rule-changes", "[]"],
            ):
                _assert_err(["narrative", "pov_firewall", "--canon-file", str(ok_canon), *extra], "cannot be combined")
            _assert_err(["narrative", "pov_firewall", "--canon-file", str(ok_canon), "--chapter", "0"], "positive integer")
            _assert_err(["narrative", "pov_firewall", "--canon-file", str(ok_canon), "--chapter", "-1"], "positive integer")

            # Malformed known_by rejected for EITHER action (including empty string and plain string)
            for bad_known_by in ("", "Taro", ["Taro", "  "], [123], None):
                bad_canon = json.loads(json.dumps(base_canon))
                bad_canon["knowledge_ledger"][0]["known_by"] = bad_known_by
                bad_file = ok_dir / "bad_known_by.json"
                bad_file.write_text(json.dumps(bad_canon), encoding="utf-8")
                for action in ("pov_firewall", "propagation_debts"):
                    with self.subTest(action=action, bad_known_by=bad_known_by):
                        _assert_err(["narrative", action, "--canon-file", str(bad_file)], "known_by")

            # Missing/wrong fields per requested check
            bad_payloads = [
                ("pov_firewall", {"knowledge_ledger": base_canon["knowledge_ledger"]}, "pov_by_chapter"),
                ("pov_firewall", {**base_canon, "pov_by_chapter": {"0": "Mira"}}, "pov_by_chapter"),
                ("pov_firewall", {**base_canon, "pov_by_chapter": {"2": "Taro"}}, "missing chapter 1"),
                ("pov_firewall", {"pov_by_chapter": base_canon["pov_by_chapter"], "knowledge_ledger": []}, "knowledge_ledger"),
                ("pov_firewall", {**base_canon, "knowledge_ledger": [{"fact_id": "f1", "forbidden_premature_leak_patterns": ["x"], "known_by": [], "reveal_floor_unit": 0}]}, "positive integer"),
                ("pov_firewall", {**base_canon, "knowledge_ledger": [{"fact_id": "f1", "forbidden_premature_leak_patterns": ["x"], "reveal_floor_unit": 2}]}, "known_by"),
                ("propagation_debts", {**base_canon, "knowledge_ledger": [{"fact_id": "f1", "forbidden_premature_leak_patterns": ["x"], "reveal_floor_unit": 2}]}, "known_by"),
                ("propagation_debts", {"pov_by_chapter": base_canon["pov_by_chapter"]}, "props"),
                ("propagation_debts", {"props": [{"prop_id": "p1", "forbidden_materials": ["x"], "changed_at_chapter": 0}]}, "positive integer"),
                ("propagation_debts", {"props": [{"prop_id": "p1", "changed_at_chapter": 2}]}, "forbidden_materials"),
            ]
            for idx, (action, payload, expected) in enumerate(bad_payloads):
                fp = ok_dir / f"bad_payload_{idx}.json"
                fp.write_text(json.dumps(payload), encoding="utf-8")
                with self.subTest(case=idx, action=action):
                    _assert_err(["narrative", action, "--canon-file", str(fp)], expected)

            # Chapter directory checks: gap, non-1 start, duplicate, non-positive, empty, non-regular, symlink
            def _make_case(name: str, files: dict[str, str]) -> Path:
                case_dir = root / name
                (case_dir / "chapters").mkdir(parents=True)
                cf = case_dir / "canon.json"
                cf.write_text(json.dumps(base_canon), encoding="utf-8")
                for fname, content in files.items():
                    (case_dir / "chapters" / fname).write_text(content, encoding="utf-8")
                return cf

            def _bounded_range(*r_args: int) -> range:
                r = range(*r_args)
                if len(r) > 1000:
                    raise AssertionError(f"Unbounded chapter range materialized: {r_args}")
                return r

            chapter_cases = [
                ("gap", {"ch01.txt": "a", "ch03.txt": "c"}, ("contiguous", "first missing: 2")),
                ("no_one", {"ch02.txt": "b"}, ("contiguous", "first missing: 1")),
                ("sparse", {"ch01.txt": "a", "ch999999999.txt": "far"}, ("contiguous", "first missing: 2")),
                ("dup", {"ch01.txt": "a", "ch1.txt": "a2"}, ("Duplicate",)),
                ("zero", {"ch00.txt": "z", "ch01.txt": "a"}, ("positive integer",)),
                ("empty", {"ch01.txt": "   \n"}, ("must not be empty",)),
            ]
            with mock.patch("writehub.surfaces.cli.range", _bounded_range, create=True):
                for name, files, expected in chapter_cases:
                    with self.subTest(chapter_case=name):
                        _assert_err(
                            ["narrative", "propagation_debts", "--canon-file", str(_make_case(name, files))],
                            *expected,
                        )

            dir_canon = _make_case("dir_ch", {"ch01.txt": "a"})
            (dir_canon.parent / "chapters" / "ch02.txt").mkdir()
            _assert_err(["narrative", "propagation_debts", "--canon-file", str(dir_canon)], "regular file")

            sym_canon = _make_case("sym_ch", {"ch01.txt": "a"})
            outside = sym_canon.parent / "outside.txt"
            outside.write_text("outside text", encoding="utf-8")
            sym_ch2 = sym_canon.parent / "chapters" / "ch02.txt"
            try:
                os.symlink(outside, sym_ch2)
                created_symlink = True
            except (OSError, NotImplementedError):
                created_symlink = False
                sym_ch2.write_text("fallback", encoding="utf-8")
            if created_symlink:
                _assert_err(["narrative", "propagation_debts", "--canon-file", str(sym_canon)], "symlink")
            else:
                orig_lstat = Path.lstat

                def _fake_lstat(path_self: Path):
                    if path_self == sym_ch2:
                        return types.SimpleNamespace(st_mode=stat.S_IFLNK | 0o777)
                    return orig_lstat(path_self)

                with mock.patch.object(Path, "lstat", _fake_lstat):
                    _assert_err(["narrative", "propagation_debts", "--canon-file", str(sym_canon)], "symlink")


if __name__ == "__main__":
    unittest.main()
