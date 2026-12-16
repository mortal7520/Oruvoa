"""Focused tests for unified prewrite evidence normalization, role isolation, outline rendering, and surface parity."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any, Callable, Dict, List, Sequence, Tuple
from unittest import mock

from writehub.kernel import contracts
from writehub.kernel.contracts import WritingTask, normalize_evidence_items
from writehub.kernel.profiles import SUPPORTED_LOCALES, profile_family, resolve_profile
from writehub.stages.craft.editorial import build_reader_check
from writehub.stages.intake.prewrite import build_prewrite_plan
from writehub.stages.intake.recon import extract_work_study_craft
from writehub.stages.truth.provenance import filter_evidence_only
from writehub.surfaces.cli import _build_parser, _dispatch_cli
from writehub.surfaces.facade import WriteHubService
from writehub.surfaces.mcp_server import handle_jsonrpc_request


def _run_cli_json(argv: Sequence[str], svc: WriteHubService) -> Dict[str, Any]:
    parser = _build_parser()
    args = parser.parse_args(list(argv))
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = _dispatch_cli(args, svc)
    if rc != 0:
        raise AssertionError(f"CLI exited with {rc}: {buf.getvalue()}")
    return json.loads(buf.getvalue())


def _call_mcp(tool_name: str, arguments: Dict[str, Any], svc: WriteHubService) -> Dict[str, Any]:
    resp = handle_jsonrpc_request(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        },
        service=svc,
    )
    if "error" in resp:
        raise AssertionError(f"MCP error: {resp['error']}")
    return resp["result"]["structuredContent"]


def _expected_evidence_items(texts: Sequence[str]) -> List[Dict[str, Any]]:
    return [
        {
            "id": f"E{idx}",
            "index": idx,
            "source_role": "evidence",
            "verification_status": "pending_verification",
            "text": text,
        }
        for idx, text in enumerate(texts, start=1)
    ]


class TestPrewriteInputs(unittest.TestCase):
    def setUp(self) -> None:
        self.svc = WriteHubService(with_store=False)

    def test_chinese_and_english_equality_across_cli_mcp_studio_and_direct(self) -> None:
        cases = (
            {
                "lang": "zh",
                "topic": "本地写作引擎实测复盘",
                "domain_id": "tech_security_report",
                "evidence": "实测 P99 延迟从 48ms 降到 12ms。\n\n- 测试环境：Linux 6.8\n- 吞吐：12,000 QPS",
                "prompt": "请输出一份客观技术复盘，不要虚构基准数据。",
                "target_words": 1600,
            },
            {
                "lang": "en",
                "topic": "Local Writing Engine Benchmark",
                "domain_id": "business_memo",
                "evidence": "Measured P99 latency dropped from 48ms to 12ms.\n\n- OS: Linux 6.8\n- Throughput: 12,000 QPS",
                "prompt": "Draft an objective executive memo without fabricated baselines.",
                "target_words": 1200,
            },
        )
        for case in cases:
            with self.subTest(lang=case["lang"]):
                topic = case["topic"]
                domain_id = case["domain_id"]
                ev = case["evidence"]
                prompt = case["prompt"]
                target_words = case["target_words"]
                common = {"domain_id": domain_id, "target_words": target_words}

                direct_text = build_prewrite_plan(topic, evidence_text=ev, **common)
                surface_calls: Tuple[Tuple[str, Callable[[], Dict[str, Any]]], ...] = (
                    ("direct_list", lambda: build_prewrite_plan(topic, evidence_snippets=[ev], **common)),
                    ("direct_scalar_snippets", lambda: build_prewrite_plan(topic, evidence_snippets=ev, **common)),
                    ("studio_intake", lambda: self.svc.intake("prewrite", topic=topic, evidence_snippets=[ev], **common)),
                    ("service_editorial", lambda: self.svc.editorial("prewrite", text=topic, evidence_text=ev, **common)),
                    (
                        "cli_editorial",
                        lambda: _run_cli_json(
                            ["editorial", "prewrite", "--text", topic, "--domain", domain_id, "--evidence", ev, "--target-words", str(target_words)],
                            self.svc,
                        ),
                    ),
                    ("mcp_editorial", lambda: _call_mcp("wh_editorial", {"action": "prewrite", "text": topic, "evidence_text": ev, **common}, self.svc)),
                    ("mcp_capture_snippets", lambda: _call_mcp("wh_capture", {"action": "prewrite", "topic": topic, "evidence_snippets": [ev], **common}, self.svc)),
                    ("mcp_capture_text", lambda: _call_mcp("wh_capture", {"action": "prewrite", "topic": topic, "evidence_text": ev, **common}, self.svc)),
                )
                for surface, invoke in surface_calls:
                    with self.subTest(surface=surface):
                        self.assertEqual(invoke(), direct_text)

                self.assertEqual(direct_text["grounded_evidence_count"], 1)
                self.assertEqual(direct_text["evidence_items"], _expected_evidence_items([ev]))
                outline = direct_text["outline_markdown"]
                self.assertIn("Pending Verification", outline)
                self.assertIn("[E1]", outline)
                self.assertEqual(outline.count(ev), 1)
                self.assertNotIn("Grounded note:", outline)
                self.assertNotIn("verbatim", outline.lower())
                self.assertTrue(all("grounded_evidence" not in sec for sec in direct_text["sections"]))

                # Verify assignment_prompt parity and isolation across direct, Studio/service, and both MCP tools
                prompt_kw = {**common, "assignment_prompt": prompt}
                direct_with_prompt = build_prewrite_plan(topic, evidence_text=ev, **prompt_kw)
                prompt_surfaces: Tuple[Tuple[str, Callable[[], Dict[str, Any]]], ...] = (
                    ("studio_prompt", lambda: self.svc.intake("prewrite", topic=topic, evidence_snippets=[ev], **prompt_kw)),
                    ("mcp_editorial_prompt", lambda: _call_mcp("wh_editorial", {"action": "prewrite", "topic": topic, "evidence_text": ev, **prompt_kw}, self.svc)),
                    ("mcp_capture_prompt", lambda: _call_mcp("wh_capture", {"action": "prewrite", "topic": topic, "evidence_snippets": [ev], **prompt_kw}, self.svc)),
                )
                for surface, invoke in prompt_surfaces:
                    with self.subTest(surface=surface):
                        self.assertEqual(invoke(), direct_with_prompt)

                self.assertIn(prompt, direct_with_prompt["outline_markdown"])
                self.assertEqual(direct_with_prompt["grounded_evidence_count"], 1)
                self.assertNotIn(prompt, direct_with_prompt["evidence_items"][0]["text"])

    def test_no_materials_and_blank_inputs(self) -> None:
        topic = "空素材主题"
        domain_id = "editorial_wechat"
        base = build_prewrite_plan(topic, domain_id=domain_id)
        variants: Tuple[Tuple[str, Callable[[], Dict[str, Any]]], ...] = (
            ("direct_whitespace", lambda: build_prewrite_plan(topic, domain_id=domain_id, evidence_text="   \n\t  ", evidence_snippets=["", " \r\n "])),
            ("direct_none", lambda: build_prewrite_plan(topic, domain_id=domain_id, evidence_text=None, evidence_snippets=None)),
            ("studio_intake", lambda: self.svc.intake("prewrite", topic=topic, domain_id=domain_id, evidence_snippets=["  "])),
            ("service_editorial", lambda: self.svc.editorial("prewrite", text=topic, domain_id=domain_id, evidence_text="\n\t")),
            ("cli_editorial", lambda: _run_cli_json(["editorial", "prewrite", "--text", topic, "--domain", domain_id, "--evidence", "   "], self.svc)),
            ("cli_intake", lambda: _run_cli_json(["intake", "prewrite", "--topic", topic, "--domain", domain_id], self.svc)),
            ("mcp_editorial", lambda: _call_mcp("wh_editorial", {"action": "prewrite", "topic": topic, "domain_id": domain_id, "evidence_text": "   "}, self.svc)),
            ("mcp_capture", lambda: _call_mcp("wh_capture", {"action": "prewrite", "topic": topic, "domain_id": domain_id, "evidence_snippets": ["", "\n"]}, self.svc)),
        )
        for surface, invoke in variants:
            with self.subTest(surface=surface):
                self.assertEqual(invoke(), base)

        self.assertEqual(base["grounded_evidence_count"], 0)
        self.assertEqual(base["evidence_items"], [])
        for absent in ("Supplied Evidence", "Pending Verification", "Grounded note"):
            self.assertNotIn(absent, base["outline_markdown"])
        self.assertTrue(all("grounded_evidence" not in sec for sec in base["sections"]))

    def test_structured_mixed_roles_and_exemplar_isolation(self) -> None:
        accepted = [
            {"role": "evidence", "text": "Measured latency is 12ms."},
            {"source_role": "evidence", "content": "中文实测：吞吐 12,000 QPS。\n单核运行。"},
            {"source_role": "EVIDENCE", "role": "evidence", "text": "Both role fields explicitly evidence."},
            {"role": "evidence", "text": "Equal alias\r\nline 2", "content": "Equal alias\nline 2"},
            {"source_role": "evidence", "text": "\nEqual alias reverse\n", "content": "Equal alias reverse\r\n"},
            {"role": "evidence", "text": "  \t\r\n ", "content": "Fallback content only."},
            {"source_role": "evidence", "text": "Fallback text only.", "content": "  \n "},
            {"role": "evidence", "text": None, "content": "Fallback over None."},
            "Plain ordered string evidence.",
        ]
        expected_texts = [
            "Measured latency is 12ms.",
            "中文实测：吞吐 12,000 QPS。\n单核运行。",
            "Both role fields explicitly evidence.",
            "Equal alias\nline 2",
            "Equal alias reverse",
            "Fallback content only.",
            "Fallback text only.",
            "Fallback over None.",
            "Plain ordered string evidence.",
        ]
        non_evidence_roles = (
            "goal",
            "exemplar",
            "reference_work",
            "style_sample",
            "assignment",
            "prompt",
            "feedback",
            "unknown_custom",
        )
        rejected: List[Dict[str, Any]] = [
            {"text": "Missing role must be rejected."},
            {"content": "Missing role content must be rejected."},
            {"role": "", "text": "Empty role rejected."},
            {"role": "   ", "text": "Blank role rejected."},
            {"role": None, "text": "None role rejected."},
            {"role": ["evidence"], "text": "Malformed list role."},
            {"source_role": None, "role": "evidence", "content": "Null source_role rejected."},
            {"source_role": "evidence", "role": None, "text": "Null sibling role rejected."},
            {"source_role": "evidence", "role": "exemplar", "text": "Conflicting roles A."},
            {"source_role": "exemplar", "role": "evidence", "text": "Conflicting roles B."},
            {"source_role": "evidence", "role": "", "text": "Conflicting empty role."},
            {"source_role": "", "role": "evidence", "text": "Conflicting empty source_role."},
            {"role": "evidence", "text": "   \n  "},
            {"role": "evidence"},
            {"role": "evidence", "text": 12345},
            {"role": "evidence", "content": {"nested": "dict"}},
            {"role": "evidence", "text": "Malformed sibling content", "content": 67890},
            {"role": "evidence", "text": 67890, "content": "Malformed sibling text"},
            {"role": "evidence", "text": "12 ms", "content": "48 ms"},
            {"role": "evidence", "text": "48 ms", "content": "12 ms"},
            {"source_role": "evidence", "text": "12 ms", "content": "48 ms"},
            {"role": "evidence", "text": "# ConflictHeading", "content": "    # ConflictHeading"},
            *[
                {role_key: role_val, "text": f"Rejected {role_key}={role_val} sentinel_{role_val}"}
                for role_val in non_evidence_roles
                for role_key in ("role", "source_role")
            ],
        ]
        mixed: List[Any] = [*accepted, *rejected]
        exemplar_leak = "Separate exemplar 888ms must stay isolated."

        plan_direct = build_prewrite_plan("Role Guard", evidence_snippets=mixed)
        parity_surfaces: Tuple[Tuple[str, Callable[[], Dict[str, Any]]], ...] = (
            ("studio_intake", lambda: self.svc.intake("prewrite", topic="Role Guard", evidence_snippets=mixed, exemplars=[exemplar_leak])),
            ("mcp_editorial", lambda: _call_mcp("wh_editorial", {"action": "prewrite", "topic": "Role Guard", "evidence_snippets": mixed, "exemplars": [exemplar_leak]}, self.svc)),
        )
        for surface, invoke in parity_surfaces:
            with self.subTest(surface=surface):
                self.assertEqual(invoke(), plan_direct)

        self.assertEqual(plan_direct["grounded_evidence_count"], len(expected_texts))
        self.assertEqual(plan_direct["evidence_items"], _expected_evidence_items(expected_texts))

        outline = plan_direct["outline_markdown"]
        for txt in expected_texts:
            self.assertEqual(outline.count(txt), 1)
        forbidden_tokens = (
            "Missing role",
            "Empty role",
            "Blank role",
            "None role",
            "Malformed list role",
            "Null source_role",
            "Null sibling role",
            "Conflicting",
            "12345",
            "67890",
            "nested",
            "Malformed sibling content",
            "Malformed sibling text",
            "12 ms",
            "48 ms",
            "ConflictHeading",
            "888ms",
            *(f"sentinel_{role_val}" for role_val in non_evidence_roles),
        )
        for token in forbidden_tokens:
            with self.subTest(forbidden=token):
                self.assertNotIn(token, outline)

        # CLI --exemplar also remains strictly isolated from evidence
        cli_plan = _run_cli_json(
            ["editorial", "prewrite", "--text", "Role Guard", "--evidence", "Measured latency is 12ms.", "--exemplar", "Exemplar 777ms must not enter evidence."],
            self.svc,
        )
        self.assertEqual(cli_plan["grounded_evidence_count"], 1)
        self.assertNotIn("777ms", cli_plan["outline_markdown"])

    def test_both_keys_deduplication_multiline_and_no_caps(self) -> None:
        multi_a = "First line A\nSecond line A"
        multi_a_crlf = "First line A\r\nSecond line A"
        multi_a_padded = "  First line A\r\nSecond line A  "
        multi_a_padded_norm = "  First line A\nSecond line A  "
        multi_b = "第一行 B\n\n第二段 B"
        multi_b_crlf = multi_b.replace("\n", "\r\n")
        distinct_c = "Distinct scalar evidence C"

        # Identical CRLF/LF and outer-blank-line equivalents deduplicate while preserving order
        dedup_plan = build_prewrite_plan(
            "Combine Inputs",
            evidence_snippets=[
                multi_a,
                {"role": "evidence", "text": multi_a},
                multi_b,
                {"source_role": "evidence", "content": f"\n{multi_b_crlf}\n"},
            ],
            evidence_text=multi_a_crlf,
        )
        self.assertEqual(dedup_plan["grounded_evidence_count"], 2)
        self.assertEqual(dedup_plan["evidence_items"], _expected_evidence_items([multi_a, multi_b]))
        for txt in (multi_a, multi_b):
            self.assertEqual(dedup_plan["outline_markdown"].count(txt), 1)

        # Leading/trailing inline whitespace (indentation/hard breaks) remains distinct from unindented text in both orders and paths
        for label, snippets, ev_text, expected in (
            ("padded_after_plain_split", [multi_a], multi_a_padded, [multi_a, multi_a_padded_norm]),
            ("plain_after_padded_split", [multi_a_padded], multi_a, [multi_a_padded_norm, multi_a]),
            ("padded_after_plain_list", [multi_a, multi_a_padded, multi_a_crlf], "", [multi_a, multi_a_padded_norm]),
            ("plain_after_padded_list", [multi_a_padded, multi_a, multi_a_padded_norm], "", [multi_a_padded_norm, multi_a]),
        ):
            with self.subTest(padded_case=label):
                padded_plan = build_prewrite_plan("Whitespace Preservation", evidence_snippets=snippets, evidence_text=ev_text)
                self.assertEqual(padded_plan["evidence_items"], _expected_evidence_items(expected))

        # Heading vs indented/tabbed Markdown code blocks and hard breaks are preserved distinctly while CRLF/outer-blank equivalents dedupe
        heading = "# Baseline"
        code_4sp = "    # Baseline"
        code_tab = "\t# Baseline"
        hard_break_md = "First line  \nSecond line  "
        plain_md = "First line\nSecond line"
        for label, items, expected in (
            ("heading_then_code", [heading, code_4sp, code_tab, f"\n{code_4sp}\r\n"], [heading, code_4sp, code_tab]),
            ("code_then_heading", [code_4sp, heading, f"{heading}\r\n"], [code_4sp, heading]),
            ("tab_then_heading", [code_tab, heading, f"\r\n{code_tab}\r\n"], [code_tab, heading]),
            ("hard_break_then_plain", [hard_break_md, plain_md, hard_break_md.replace("\n", "\r\n")], [hard_break_md, plain_md]),
            ("plain_then_hard_break", [plain_md, hard_break_md, plain_md.replace("\n", "\r\n")], [plain_md, hard_break_md]),
        ):
            with self.subTest(markdown_case=label):
                ws_plan = build_prewrite_plan("Markdown Preservation", evidence_snippets=items)
                self.assertEqual(ws_plan["evidence_items"], _expected_evidence_items(expected))
                self.assertEqual(normalize_evidence_items(items), tuple(expected))
                self.assertEqual(filter_evidence_only(items), "\n\n".join(expected))

        # Heading vs code block split across evidence_snippets and evidence_text in both orders
        self.assertEqual(
            build_prewrite_plan("Split Heading Code", evidence_snippets=[heading], evidence_text=code_4sp)["evidence_items"],
            _expected_evidence_items([heading, code_4sp]),
        )
        self.assertEqual(
            build_prewrite_plan("Split Code Heading", evidence_snippets=[code_4sp], evidence_text=heading)["evidence_items"],
            _expected_evidence_items([code_4sp, heading]),
        )

        # Indented Markdown/code and trailing Markdown hard-break spaces are preserved while CRLF equivalents dedupe
        indented_code = "    def measure():\n        return 12"
        preserved_plan = build_prewrite_plan(
            "Markdown Preservation",
            evidence_snippets=[
                f"\n{indented_code}\n",
                indented_code.replace("\n", "\r\n"),
                hard_break_md,
                hard_break_md.replace("\n", "\r\n"),
            ],
        )
        self.assertEqual(preserved_plan["evidence_items"], _expected_evidence_items([indented_code, hard_break_md]))

        # Distinct entries across both keys are combined in order
        combined_plan = self.svc.intake(
            "prewrite",
            topic="Combine Inputs",
            evidence_snippets=[multi_a, multi_b],
            evidence_text=distinct_c,
        )
        self.assertEqual(combined_plan["grounded_evidence_count"], 3)
        self.assertEqual(combined_plan["evidence_items"], _expected_evidence_items([multi_a, multi_b, distinct_c]))

        # Retain all source items without artificial caps (> 4 outline sections)
        many = [f"Source item {i}\nDetail line {i}" for i in range(1, 11)]
        many_plan = build_prewrite_plan("No Caps", domain_id="technical_doc", evidence_snippets=many)
        self.assertEqual(many_plan["grounded_evidence_count"], 10)
        self.assertEqual(many_plan["evidence_items"], _expected_evidence_items(many))
        for item in many:
            self.assertEqual(many_plan["outline_markdown"].count(item), 1)
        self.assertTrue(all("grounded_evidence" not in sec for sec in many_plan["sections"]))

    def test_direct_helpers_contracts_and_provenance_parity(self) -> None:
        mixed_records = [
            {"role": "evidence", "text": "Keep A"},
            {"role": "exemplar", "text": "Drop exemplar"},
            {"role": "feedback", "text": "Drop feedback"},
            {"text": "Drop unlabeled"},
            {"source_role": "evidence", "role": "goal", "text": "Drop conflict"},
            {"source_role": None, "role": "evidence", "text": "Drop null sibling"},
            {"role": "evidence", "text": "12 ms", "content": "48 ms"},
            {"role": "evidence", "text": "48 ms", "content": "12 ms"},
            {"role": "evidence", "text": "Keep alias\r\nL2", "content": "Keep alias\nL2"},
            {"role": "evidence", "text": "  ", "content": "Keep fallback"},
            {"source_role": "evidence", "content": "Keep B"},
            "Keep A",
            123,
            None,
        ]
        vectors: Tuple[Tuple[str, Any, Tuple[str, ...]], ...] = (
            ("scalar", "Line one\nLine two", ("Line one\nLine two",)),
            ("single_mapping", {"source_role": "evidence", "content": "Mapped single item"}, ("Mapped single item",)),
            ("conflict_mapping", {"role": "evidence", "text": "12 ms", "content": "48 ms"}, ()),
            ("conflict_mapping_reverse", {"role": "evidence", "text": "48 ms", "content": "12 ms"}, ()),
            ("heading_and_code", ["# Baseline", "    # Baseline"], ("# Baseline", "    # Baseline")),
            ("code_and_heading", ["    # Baseline", "# Baseline"], ("    # Baseline", "# Baseline")),
            ("mixed_records", mixed_records, ("Keep A", "Keep alias\nL2", "Keep fallback", "Keep B")),
        )
        for name, raw_input, expected in vectors:
            with self.subTest(case=name):
                self.assertEqual(normalize_evidence_items(raw_input), expected)
                self.assertEqual(filter_evidence_only(raw_input), "\n\n".join(expected))

        task = WritingTask(
            title="Contract Check",
            assignment_prompt="Goal 300%",
            evidence_items=mixed_records,  # type: ignore[arg-type]
            exemplars=("Exemplar 999%",),
        )
        self.assertEqual(task.evidence_items, ("Keep A", "Keep alias\nL2", "Keep fallback", "Keep B"))
        self.assertEqual(task.evidence_text, "Keep A\n\nKeep alias\nL2\n\nKeep fallback\n\nKeep B")
        self.assertEqual(task.exemplars, ("Exemplar 999%",))
        self.assertEqual(task.assignment_prompt, "Goal 300%")

        # build_prewrite_plan normalizes evidence in a single pass
        with mock.patch.object(contracts, "normalize_evidence_items", wraps=normalize_evidence_items) as spy:
            plan = build_prewrite_plan("Single Pass", evidence_snippets=mixed_records, evidence_text="Keep C")
        self.assertEqual(spy.call_count, 1)
        self.assertEqual(plan["evidence_items"], _expected_evidence_items(["Keep A", "Keep alias\nL2", "Keep fallback", "Keep B", "Keep C"]))

    def test_invalid_inputs_never_stringify_and_no_auto_file_read_outside_cli(self) -> None:
        invalid_items: List[Any] = [
            123,
            True,
            False,
            None,
            b"raw-bytes",
            bytearray(b"raw-ba"),
            ["nested-list"],
            {"arbitrary": "record"},
            object(),
        ]
        self.assertEqual(normalize_evidence_items(invalid_items), ())
        self.assertEqual(normalize_evidence_items(123, True, b"bytes", {"no_role": "x"}), ())
        self.assertEqual(filter_evidence_only(invalid_items), "")  # type: ignore[arg-type]

        plan_invalid = build_prewrite_plan("Invalid Guard", evidence_snippets=invalid_items, evidence_text={"bad": "record"})
        self.assertEqual(plan_invalid["grounded_evidence_count"], 0)
        self.assertEqual(plan_invalid["evidence_items"], [])
        for bad_tok in ("123", "True", "raw-bytes", "nested-list", "arbitrary", "bad"):
            self.assertNotIn(bad_tok, plan_invalid["outline_markdown"])

        # Non-CLI surfaces must NEVER auto-read local file paths passed as evidence_text/evidence_snippets
        with tempfile.TemporaryDirectory() as td:
            ev_path = Path(td) / "secret_notes.txt"
            sentinel = "SENTINEL_DISK_EVIDENCE_42"
            ev_path.write_text(sentinel, encoding="utf-8")
            path_str = str(ev_path)

            non_cli_surfaces: Tuple[Tuple[str, Callable[[], Dict[str, Any]]], ...] = (
                ("direct", lambda: build_prewrite_plan("Path Guard", evidence_text=path_str)),
                ("studio_intake", lambda: self.svc.intake("prewrite", topic="Path Guard", evidence_snippets=[path_str])),
                ("service_editorial", lambda: self.svc.editorial("prewrite", topic="Path Guard", evidence_text=path_str)),
                ("mcp_editorial", lambda: _call_mcp("wh_editorial", {"action": "prewrite", "topic": "Path Guard", "evidence_text": path_str}, self.svc)),
            )
            for surface, invoke in non_cli_surfaces:
                with self.subTest(surface=surface):
                    plan = invoke()
                    self.assertEqual(plan["evidence_items"], _expected_evidence_items([path_str]))
                    self.assertNotIn(sentinel, plan["outline_markdown"])

            # Existing CLI --evidence file reading continues to work cleanly
            cli_plan = _run_cli_json(["editorial", "prewrite", "--text", "Path Guard", "--evidence", path_str], self.svc)
            self.assertEqual(cli_plan["grounded_evidence_count"], 1)
            self.assertEqual(cli_plan["evidence_items"], _expected_evidence_items([sentinel]))
            self.assertIn(sentinel, cli_plan["outline_markdown"])

    def test_mcp_schemas_surface_matching_prewrite_fields(self) -> None:
        resp = handle_jsonrpc_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, service=self.svc)
        tools = {t["name"]: t["inputSchema"]["properties"] for t in resp["result"]["tools"]}
        expected_shared = {
            "action": "string",
            "topic": "string",
            "text": "string",
            "domain_id": "string",
            "assignment_prompt": "string",
            "audience": "string",
            "locale": "string",
            "platform": "string",
            "evidence_text": "string",
            "evidence_snippets": "array",
            "exemplars": "array",
            "target_words": "integer",
            "perspectives": "integer",
            "recon_summary": "object",
        }
        for tool_name in ("wh_editorial", "wh_capture"):
            props = tools[tool_name]
            for field_name, field_type in expected_shared.items():
                with self.subTest(tool=tool_name, field=field_name):
                    self.assertIn(field_name, props)
                    self.assertEqual(props[field_name]["type"], field_type)
            self.assertEqual(props["locale"].get("enum"), list(SUPPORTED_LOCALES))

    def test_cli_intake_and_editorial_prewrite_parity_with_brief_context_and_files(self) -> None:
        cases = (
            {
                "topic": "南方县城修表铺",
                "domain_id": "novel_male",
                "evidence": "老周左手虎口有旧疤，修表灯常年偏黄。",
                "prompt": "写一段克制的短篇开场，保留地方口吻。",
                "audience": "文学期刊读者",
                "locale": "zh-CN",
                "platform": "杂志专栏",
            },
            {
                "topic": "Quarterly Storage Migration",
                "domain_id": "newsletter",
                "evidence": "Primary log shows 14 failed retries on node 3.",
                "prompt": "Keep claims tied to logs and include one counterexample.",
                "audience": "Infrastructure engineers",
                "locale": "en-US",
                "platform": "Substack",
            },
        )
        for case in cases:
            with self.subTest(locale=case["locale"], domain=case["domain_id"]):
                kw = {
                    "domain_id": case["domain_id"],
                    "assignment_prompt": case["prompt"],
                    "audience": case["audience"],
                    "locale": case["locale"],
                    "platform": case["platform"],
                }
                direct = build_prewrite_plan(case["topic"], evidence_text=case["evidence"], **kw)
                surfaces: Tuple[Tuple[str, Callable[[], Dict[str, Any]]], ...] = (
                    (
                        "cli_intake",
                        lambda: _run_cli_json(
                            [
                                "intake", "prewrite",
                                "--topic", case["topic"],
                                "--domain", case["domain_id"],
                                "--evidence", case["evidence"],
                                "--prompt", case["prompt"],
                                "--audience", case["audience"],
                                "--locale", case["locale"],
                                "--platform", case["platform"],
                            ],
                            self.svc,
                        ),
                    ),
                    (
                        "cli_editorial_text",
                        lambda: _run_cli_json(
                            [
                                "editorial", "prewrite",
                                "--text", case["topic"],
                                "--domain", case["domain_id"],
                                "--evidence", case["evidence"],
                                "--prompt", case["prompt"],
                                "--audience", case["audience"],
                                "--locale", case["locale"],
                                "--platform", case["platform"],
                            ],
                            self.svc,
                        ),
                    ),
                    (
                        "cli_editorial_topic",
                        lambda: _run_cli_json(
                            [
                                "editorial", "prewrite",
                                "--topic", case["topic"],
                                "--domain", case["domain_id"],
                                "--evidence", case["evidence"],
                                "--prompt", case["prompt"],
                                "--audience", case["audience"],
                                "--locale", case["locale"],
                                "--platform", case["platform"],
                            ],
                            self.svc,
                        ),
                    ),
                    ("facade_intake", lambda: self.svc.intake("prewrite", topic=case["topic"], evidence_text=case["evidence"], **kw)),
                    ("facade_editorial", lambda: self.svc.editorial("prewrite", text=case["topic"], evidence_text=case["evidence"], **kw)),
                    ("mcp_capture", lambda: _call_mcp("wh_capture", {"action": "prewrite", "topic": case["topic"], "evidence_text": case["evidence"], **kw}, self.svc)),
                    ("mcp_editorial", lambda: _call_mcp("wh_editorial", {"action": "prewrite", "text": case["topic"], "evidence_text": case["evidence"], **kw}, self.svc)),
                )
                for name, invoke in surfaces:
                    with self.subTest(surface=name):
                        self.assertEqual(invoke(), direct)
                self.assertEqual(direct["author_context"], {"audience": case["audience"], "platform": case["platform"]})
                self.assertEqual(direct["grounded_evidence_count"], 1)
                self.assertEqual(direct["evidence_items"], _expected_evidence_items([case["evidence"]]))
                self.assertNotIn(case["audience"], direct["evidence_items"][0]["text"])
                self.assertNotIn(case["platform"], direct["evidence_items"][0]["text"])
                self.assertIn("Pending Verification", direct["outline_markdown"])
                self.assertIn("[E1]", direct["outline_markdown"])

        # CLI reads file paths on both --evidence and --prompt with matching _read_or_text,
        # while --audience/--platform and all non-CLI paths never auto-read local files.
        with tempfile.TemporaryDirectory() as td:
            ev_file = Path(td) / "ev.txt"
            pr_file = Path(td) / "pr.txt"
            ctx_file = Path(td) / "ctx.txt"
            ev_file.write_text("Disk evidence 42ms.", encoding="utf-8")
            pr_file.write_text("Disk prompt goal.", encoding="utf-8")
            ctx_file.write_text("SECRET_CTX_NEVER_READ", encoding="utf-8")

            cli_intake = _run_cli_json(
                ["intake", "prewrite", "--topic", "File Parity", "--evidence", str(ev_file), "--prompt", str(pr_file), "--audience", str(ctx_file)],
                self.svc,
            )
            cli_editorial = _run_cli_json(
                ["editorial", "prewrite", "--text", "File Parity", "--evidence", str(ev_file), "--prompt", str(pr_file), "--audience", str(ctx_file)],
                self.svc,
            )
            self.assertEqual(cli_intake, cli_editorial)
            self.assertEqual(cli_intake["evidence_items"], _expected_evidence_items(["Disk evidence 42ms."]))
            self.assertIn("Disk prompt goal.", cli_intake["outline_markdown"])
            self.assertNotIn("SECRET_CTX_NEVER_READ", cli_intake["outline_markdown"])

            non_cli = self.svc.intake(
                "prewrite",
                topic="File Parity",
                evidence_text=str(ev_file),
                assignment_prompt=str(pr_file),
                audience=str(ctx_file),
                platform=str(ctx_file),
            )
            for secret in ("Disk evidence 42ms.", "Disk prompt goal.", "SECRET_CTX_NEVER_READ"):
                self.assertNotIn(secret, non_cli["outline_markdown"])

        # Unsupported locale rejected cleanly by both CLI parser (exit 2) and direct API (ValueError)
        parser = _build_parser()
        for cmd in ("intake", "editorial"):
            with self.subTest(invalid_locale_cmd=cmd):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as cm:
                        parser.parse_args([cmd, "prewrite", "--locale", "fr-FR"])
                self.assertEqual(cm.exception.code, 2)
        with self.assertRaises(ValueError):
            build_prewrite_plan("Bad Locale", locale="fr-FR")

    def test_centralized_profile_routing_localized_modes_and_no_quotas(self) -> None:
        alias_cases = (
            ("fiction_novel", "fiction_novel", "fiction"),
            ("novel", "fiction_novel", "fiction"),
            ("fiction", "fiction_novel", "fiction"),
            ("novel_male", "fiction_novel", "fiction"),
            ("novel_female", "fiction_novel", "fiction"),
            ("screenplay", "screenplay_av", "fiction"),
            ("editorial_wechat", "editorial_wechat", "deep_nonfiction"),
            ("wechat_article", "editorial_wechat", "deep_nonfiction"),
            ("newsletter", "editorial_wechat", "deep_nonfiction"),
            ("ecommerce_ad", "ecommerce_ad", "product_copy"),
            ("ecommerce_listing", "ecommerce_ad", "product_copy"),
            ("launch_marketing", "launch_marketing", "product_copy"),
            ("landing_page", "launch_marketing", "product_copy"),
            ("everyday_bilingual", "everyday_bilingual", "everyday"),
            ("everyday_writing", "everyday_bilingual", "everyday"),
            ("article", "everyday_bilingual", "everyday"),
            ("tech_security_report", "technical_doc", "academic_tech"),
            ("prd_spec", "business_memo", "business_official"),
        )
        for raw, expected_pid, expected_fam in alias_cases:
            with self.subTest(alias=raw):
                self.assertEqual(resolve_profile(raw)["id"], expected_pid)
                self.assertEqual(profile_family(raw), expected_fam)
                ws = extract_work_study_craft(["Concrete sample note 12ms."], domain_id=raw)
                self.assertEqual(ws["craft_family"], expected_fam)

        mode_cases = (
            ("fiction_novel", "zh-CN", "fiction", ("方言", "视角", "细节", "开放"), ("300 字", "翻下一页")),
            ("fiction_novel", "en-US", "fiction", ("silence", "implied change"), ("cliffhanger required", "300")),
            ("editorial_wechat", "zh-CN", "deep_nonfiction", ("一手见闻", "推论", "另一方", "标题"), ("5 分钟",)),
            ("newsletter", "en-US", "deep_nonfiction", ("primary documents", "counterexample", "subject line"), ("5 minutes",)),
            ("ecommerce_ad", "zh-CN", "product_copy", ("价格", "限制", "不适合"), ("5 分钟",)),
            ("launch_marketing", "en-US", "product_copy", ("shipping", "renewal", "exit"), ("5 minutes",)),
            ("everyday_bilingual", "zh-CN", "everyday", ("[RETRIEVE:", "日常"), ("下单", "买家", "5 分钟")),
            ("everyday_bilingual", "en-US", "everyday", ("[RETRIEVE:", "natural"), ("checkout", "shipping", "buyer")),
            ("technical_doc", "en-US", "academic_tech", ("[RETRIEVE:", "baseline"), ()),
        )
        for domain_id, loc, expected_fam, must_have, must_not_have in mode_cases:
            with self.subTest(domain=domain_id, locale=loc):
                plan = build_prewrite_plan("Topic Brief", domain_id=domain_id, locale=loc, target_words=1500)
                self.assertEqual(plan["profile_family"], expected_fam)
                self.assertEqual(plan["locale"], loc)
                self.assertEqual(plan["target_words"], 1500)
                # No mechanical equal word-count splits across sections
                self.assertTrue(all("suggested_words" not in sec for sec in plan["sections"]))
                self.assertEqual(set(plan["stage_notes"].keys()), {"subject", "drafting", "revision"})
                self.assertTrue(all(isinstance(v, str) and v.strip() for v in plan["stage_notes"].values()))

                combined_text = "\n".join([
                    plan["outline_markdown"],
                    *[s["heading"] + " " + s["guidance"] for s in plan["sections"]],
                    *[p["perspective"] + " " + " ".join(p["questions"]) for p in plan["perspectives"]],
                    *plan["stage_notes"].values(),
                ])
                # No literal semicolons in human-facing guidance
                self.assertNotIn(";", combined_text)
                self.assertNotIn("；", combined_text)
                lowered = combined_text.lower()
                for tok in must_have:
                    self.assertIn(tok.lower(), lowered)
                for bad in must_not_have:
                    self.assertNotIn(bad.lower(), lowered)

    def test_reader_check_standalone_prompts_only_vs_audit_executed_scope(self) -> None:
        # Standalone reader_check across direct, facade, CLI, and MCP must NOT claim machine_checked_scope
        kw = {"domain_id": "newsletter", "audience": "Editors", "locale": "en-US", "platform": "Email"}
        direct_rc = build_reader_check(
            "newsletter",
            has_evidence=True,
            has_assignment_prompt=True,
            audience="Editors",
            locale="en-US",
            platform="Email",
        )
        surfaces: Tuple[Tuple[str, Callable[[], Dict[str, Any]]], ...] = (
            ("facade_editorial", lambda: self.svc.editorial("reader_check", evidence_text="Log 12ms", assignment_prompt="Goal", **kw)),
            (
                "cli_editorial",
                lambda: _run_cli_json(
                    [
                        "editorial", "reader_check",
                        "--domain", "newsletter",
                        "--evidence", "Log 12ms",
                        "--prompt", "Goal",
                        "--audience", "Editors",
                        "--locale", "en-US",
                        "--platform", "Email",
                    ],
                    self.svc,
                ),
            ),
            ("mcp_editorial", lambda: _call_mcp("wh_editorial", {"action": "reader_check", "evidence_text": "Log 12ms", "assignment_prompt": "Goal", **kw}, self.svc)),
        )
        for name, invoke in surfaces:
            with self.subTest(surface=name):
                self.assertEqual(invoke(), direct_rc)

        self.assertEqual(direct_rc["mode"], "static_prompts_only")
        self.assertNotIn("machine_checked_scope", direct_rc)
        self.assertEqual(direct_rc["profile_id"], "editorial_wechat")
        self.assertEqual(direct_rc["profile_family"], "deep_nonfiction")
        self.assertEqual(direct_rc["author_context"], {"audience": "Editors", "platform": "Email"})
        self.assertEqual(set(direct_rc["stage_notes"].keys()), {"subject", "drafting", "revision"})
        self.assertIn("not an automated check verdict", direct_rc["boundary_note"].lower())

        rc_text = "\n".join([direct_rc["boundary_note"], *direct_rc["questions_for_author"], *direct_rc["stage_notes"].values()])
        self.assertNotIn(";", rc_text)
        self.assertNotIn("；", rc_text)

        # zh-CN standalone check also omits machine_checked_scope and keeps distinct mode prompts
        zh_rc = build_reader_check("ecommerce_listing", locale="zh-CN", audience="普通消费者", platform="商品详情页")
        self.assertEqual(zh_rc["mode"], "static_prompts_only")
        self.assertNotIn("machine_checked_scope", zh_rc)
        self.assertIn("不适合", "\n".join(zh_rc["questions_for_author"]))
        self.assertNotIn(";", zh_rc["boundary_note"])
        self.assertNotIn("；", zh_rc["boundary_note"])

        # Audit-attached reader_check DOES report machine_checked_scope strictly for executed checks
        aud = self.svc.audit("Measured latency is 12ms.", "tech_security_report", evidence_text="Measured latency is 12ms.", use_oss=False)
        aud_rc = aud["reader_check"]
        self.assertEqual(aud_rc["mode"], "audit_attached_prompts")
        self.assertIn("machine_checked_scope", aud_rc)
        self.assertEqual(len(aud_rc["machine_checked_scope"]), 2)


if __name__ == "__main__":
    unittest.main()
