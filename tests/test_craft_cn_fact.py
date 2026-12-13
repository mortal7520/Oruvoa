"""Craft tests: Chinese lint/polish idempotency, 5-state fact engine, data-bound prose & BibTeX verification."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from writehub.stages.truth.cite_check import verify_bibliography
from writehub.stages.craft.cn_lint import audit_aigc_fp_risk, build_origin_proof_bundle, lint_cn_and_vertical
from writehub.stages.craft.cn_polish import learn_from_diff, polish_text
from writehub.stages.truth.fact_verify import audit_summary_disagreement, check_bound_prose_drift, compile_data_bound_prose, verify_claims


class TestCraftCnAndFact(unittest.TestCase):
    def test_cn_lint_negation_and_line_accuracy(self) -> None:
        doc = "---\ntitle: Demo\n---\n\nAvoid .5 mg dosing.\n口服 .5 mg 制剂。\n"
        rep = lint_cn_and_vertical(doc, "medical_clinical")
        self.assertEqual(rep["blocking_count"], 1)
        self.assertEqual(rep["findings"][0]["line"], 6)
        # Regression: printf placeholder regex must NOT mask '100% cure guaranteed'
        med = lint_cn_and_vertical("We offer 100% cure guaranteed.", "medical_clinical")
        self.assertEqual(med["blocking_count"], 1)
        # Regression: negation with intervening verb must exempt '禁止使用全网最低价'
        neg_ad = lint_cn_and_vertical("合规要求：禁止使用全网最低价宣传。", "ecommerce_listing")
        self.assertEqual(neg_ad["blocking_count"], 0)
        # Regression: nested list must NOT be blinded by indented_code
        nested = lint_cn_and_vertical("- 项目\n    - 子项：全网最低价", "ecommerce_listing")
        self.assertEqual(nested["blocking_count"], 1)
        # Regression: double opener must polish idempotently in 1 pass
        d1 = polish_text("值得注意的是，值得注意的是，延时降至 12ms。", mode="balanced")
        d2 = polish_text(d1["polished_text"], mode="balanced")
        self.assertEqual(d1["polished_text"], d2["polished_text"])

    def test_polish_idempotency_and_pua_invariants(self) -> None:
        src = "值得注意的是，欢迎%s查看 $x_i$ 与 `a = \"\\ue000 keep\"` 以及 https://example.org/a?b=1。\n\nPure English paragraph stays untouched."
        r1 = polish_text(src, domain_id="bilingual_localization", mode="full")
        r2 = polish_text(r1["polished_text"], domain_id="bilingual_localization", mode="full")
        self.assertTrue(r1["invariants_verified"])
        self.assertEqual(r1["polished_text"], r2["polished_text"])
        self.assertIn("`a = \"\\ue000 keep\"`", r1["polished_text"])
        self.assertIn("Pure English paragraph stays untouched.", r1["polished_text"])
        ld = learn_from_diff("总而言之我们完成了发布。", "我们按时完成了发布。")
        self.assertEqual(ld["rules_learned"], 1)

    def test_aigc_fp_and_origin_proof_zip(self) -> None:
        robot = "首先，系统进行了优化。其次，方案实现了提升。再次，流程得到了改进。最后，综上所述，总体而言一切顺利。"
        ar = audit_aigc_fp_risk(robot)
        self.assertGreaterEqual(ar["signals_triggered"], 1)
        with tempfile.TemporaryDirectory() as tmp:
            zp = Path(tmp) / "origin.zip"
            res = build_origin_proof_bundle("d1", "Final draft.", snapshots=[{"timestamp": "2026-01-01", "text": "v1"}], out_zip=zp)
            self.assertTrue(res["ok"] and zp.is_file())

    def test_five_state_verifier_and_data_bindings(self) -> None:
        ev = "Latency dropped from 120ms to 15ms only on Linux. Q3 revenue change was -20%."
        ok_rep = verify_claims("Latency dropped from 120ms to 15ms, an 8x speedup.", ev)
        self.assertTrue(ok_rep["passed"])
        self.assertGreaterEqual(len(ok_rep["caveat_warnings"]), 1)

        bad_rep = verify_claims("Q3 revenue change was +20%.", ev)
        self.assertFalse(bad_rep["passed"])
        self.assertEqual(bad_rep["counts"]["CONTRADICTED"], 1)

        abs_rep = verify_claims("I think this might be nice?", ev)
        self.assertEqual(abs_rep["counts"]["ABSTAINED"], 1)

        dis = audit_summary_disagreement(ev, ["Latency dropped 8x only on Linux.", "Latency did not drop at all."])
        self.assertFalse(dis["passed"])
        self.assertTrue(dis["decision_flip"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "m.csv").write_text("team,score\nalpha,92\nbeta,88\n", encoding="utf-8")
            (root / "cfg.json").write_text('{"ver": "7.0"}', encoding="utf-8")
            (root / "k.env").write_text("PORT=5292\n", encoding="utf-8")
            comp = compile_data_bound_prose(
                "Mean {{csv:m.csv#col=score,agg=mean}}, v{{json:cfg.json#ver}}, port {{kv:k.env#PORT}}.",
                base_dir=root,
            )
            self.assertEqual(comp["rendered_text"], "Mean 90, v7.0, port 5292.")
            self.assertTrue(check_bound_prose_drift(comp["rendered_text"], comp["bindings"], base_dir=root)["passed"])
            (root / "k.env").write_text("PORT=9999\n", encoding="utf-8")
            self.assertFalse(check_bound_prose_drift(comp["rendered_text"], comp["bindings"], base_dir=root)["passed"])

    def test_bibtex_fail_honest_on_empty_and_bad_entries(self) -> None:
        self.assertFalse(verify_bibliography("not bibtex at all")["passed"])
        idx = [{"doi": "10.1000/ok", "title": "Real Paper", "year": 2024, "retracted": False}]
        good = verify_bibliography("@article{k1, title={Real Paper}, year={2024}, doi={10.1000/ok}}", custom_index=idx)
        self.assertTrue(good["passed"])
        hijack = verify_bibliography("@article{k2, title={Fake Title}, year={2024}, doi={10.1000/ok}}", custom_index=idx)
        self.assertFalse(hijack["passed"])
        self.assertEqual(hijack["entries"][0]["verdict"], "hijacked_doi")

    def test_polarity_wei_requirement_and_audit_evidence_status(self) -> None:
        from writehub.surfaces.facade import WriteHubService

        # Chinese literal 未 insertion/removal on stop-token predicate + controls
        zh_neg = verify_claims("客户独立恢复旧版的结果为未通过", "客户独立恢复旧版的结果为通过")
        self.assertFalse(zh_neg["passed"])
        self.assertEqual(zh_neg["counts"]["CONTRADICTED"], 1)
        zh_pos = verify_claims("客户独立恢复旧版的结果为通过", "客户独立恢复旧版的结果为未通过")
        self.assertFalse(zh_pos["passed"])
        self.assertEqual(zh_pos["counts"]["CONTRADICTED"], 1)
        zh_same = verify_claims("客户独立恢复旧版的结果为未通过", "客户独立恢复旧版的结果为未通过")
        self.assertTrue(zh_same["passed"])
        self.assertEqual(zh_same["counts"]["SUPPORTED"], 1)
        zh_future = verify_claims("未来系统支持离线模式", "系统支持离线模式")
        self.assertTrue(zh_future["passed"])
        self.assertEqual(zh_future["counts"]["CONTRADICTED"], 0)

        # English requirement vs missing resource (non-contradictory) + real conflict control
        req_missing = verify_claims("Publication still requires approval.", "Publication has no approval.")
        self.assertEqual(req_missing["counts"]["CONTRADICTED"], 0)
        self.assertEqual(req_missing["claims"][0]["verdict"], "UNVERIFIED")
        req_conflict = verify_claims("Publication does not require approval.", "Publication still requires approval.")
        self.assertFalse(req_conflict["passed"])
        self.assertEqual(req_conflict["counts"]["CONTRADICTED"], 1)

        # Audit evidence_status distinguishes abstained-only/zero vs mixed vs checked while keeping passed
        svc = WriteHubService(with_store=False)
        ev = "Latency dropped from 120ms to 15ms."
        abs_only = svc.audit("I think this might be nice?", evidence_text=ev)
        self.assertTrue(abs_only["passed"])
        self.assertEqual(abs_only["evidence_status"], "no_claims_checked")
        zero_eval = svc.audit("# Notes\n", evidence_text=ev)
        self.assertTrue(zero_eval["passed"])
        self.assertEqual(zero_eval["evidence_status"], "no_claims_checked")
        mixed = svc.audit("Latency dropped from 120ms to 15ms. I think this might be nice?", evidence_text=ev)
        self.assertTrue(mixed["passed"])
        self.assertEqual(mixed["evidence_status"], "partially_checked")
        all_checked = svc.audit("Latency dropped from 120ms to 15ms.", evidence_text=ev)
        self.assertTrue(all_checked["passed"])
        self.assertEqual(all_checked["evidence_status"], "checked")

    def test_wei_trailing_explanation_and_requires_no_contradiction(self) -> None:
        zh_trail = verify_claims("检测通过。", "检测未通过，需复核。")
        self.assertFalse(zh_trail["passed"])
        self.assertEqual(zh_trail["counts"]["CONTRADICTED"], 1)

        req_no = verify_claims("Publication requires no approval.", "Publication still requires approval.")
        self.assertFalse(req_no["passed"])
        self.assertEqual(req_no["counts"]["CONTRADICTED"], 1)

    def test_detached_comma_features_and_bare_id_regressions(self) -> None:
        zh_ev = "基础直连档 99 元，不含中文搜图。相册档 299 元，含中文以文搜图。按人名查找未约定。"
        bad_splice = verify_claims("基础直连档 99 元，包含按人名查找和中文以文搜图。", zh_ev)
        self.assertFalse(bad_splice["passed"])
        self.assertEqual(bad_splice["counts"]["UNVERIFIED"], 1)
        self.assertEqual(bad_splice["counts"]["CONTRADICTED"], 0)

        bad_unsplit = verify_claims("基础直连档 99 元，含按人名查找。", zh_ev)
        self.assertFalse(bad_unsplit["passed"])
        self.assertEqual(bad_unsplit["counts"]["UNVERIFIED"], 1)

        zh_ev_split = "基础直连档 99 元，不含中文以文搜图功能。相册档 299 元，包含中文以文搜图功能。"
        bad_verbatim_splice = verify_claims("基础直连档 99 元，包含中文以文搜图功能。", zh_ev_split)
        self.assertFalse(bad_verbatim_splice["passed"])
        self.assertEqual(bad_verbatim_splice["counts"]["UNVERIFIED"], 1)

        ok_exact = verify_claims("基础直连档 99 元，不含中文搜图。相册档 299 元，含中文以文搜图。", zh_ev)
        self.assertTrue(ok_exact["passed"])
        self.assertEqual(ok_exact["counts"]["SUPPORTED"], 2)

        ok_same_rec = verify_claims("基础直连档 99 元。", zh_ev)
        self.assertTrue(ok_same_rec["passed"])
        self.assertEqual(ok_same_rec["counts"]["SUPPORTED"], 1)

        ok_split_extract = verify_claims("相册档 299 元，包含中文以文搜图功能。", zh_ev_split)
        self.assertTrue(ok_split_extract["passed"])
        self.assertEqual(ok_split_extract["counts"]["SUPPORTED"], 2)

        zh_same_price = "基础直连档 99 元，不含中文以文搜图功能。活动直连档 99 元，包含中文以文搜图功能。"
        bad_same_price = verify_claims("基础直连档 99 元，包含中文以文搜图功能。", zh_same_price)
        self.assertFalse(bad_same_price["passed"])
        self.assertEqual(bad_same_price["counts"]["UNVERIFIED"], 1)
        ok_same_price = verify_claims("活动直连档 99 元，包含中文以文搜图功能。", zh_same_price)
        self.assertTrue(ok_same_price["passed"])
        self.assertEqual(ok_same_price["counts"]["SUPPORTED"], 2)

        tie_rep = verify_claims("相册档 299 元。", "相册档 299 元，含中文以文搜图。相册档 299 元。")
        self.assertTrue(tie_rep["passed"])
        self.assertEqual(tie_rep["claims"][0]["evidence_card_id"], "E02")
        self.assertFalse(tie_rep["claims"][0]["needs_semantic_review"])

        en_ev = "A02 has a color conflict. Creating A03 is not authorized. Hold A02 and A03 for review."
        bad_id = verify_claims("A02 may change from red to blue. Create A03 now.", en_ev)
        self.assertFalse(bad_id["passed"])
        self.assertEqual(bad_id["counts"]["UNVERIFIED"], 2)
        self.assertEqual(bad_id["counts"]["SUPPORTED"], 0)

        ok_id = verify_claims(en_ev, en_ev)
        self.assertTrue(ok_id["passed"])
        self.assertEqual(ok_id["counts"]["SUPPORTED"], 3)

        contra_id = verify_claims("Creating A03 is authorized.", en_ev)
        self.assertFalse(contra_id["passed"])
        self.assertEqual(contra_id["counts"]["CONTRADICTED"], 1)

        unit_rep = verify_claims("Task finished in 2 minutes.", "Task finished in 120 seconds.")
        self.assertTrue(unit_rep["passed"])
        self.assertEqual(unit_rep["counts"]["SUPPORTED"], 1)

    def test_same_number_attribution_and_audit_semantic_review_status(self) -> None:
        from writehub.surfaces.facade import WriteHubService

        unsupported_cases = (
            (
                "The test proved a sustained speed of 52.4 MBPS.",
                "A frame shows the label 52.4 MBPS. There is no test record or agreed unit for that label.",
                "E01",
            ),
            (
                "完成片实测时长 75 秒。",
                "脚本计划时长 75 秒。尚无完成片。",
                "E02",
            ),
            (
                "Exactly 46 people attended the event.",
                "Room capacity is 46 people. No attendance sheet was supplied.",
                "E01",
            ),
        )
        for claim, ev, card_id in unsupported_cases:
            with self.subTest(kind="unsupported", claim=claim):
                rep = verify_claims(claim, ev)
                self.assertFalse(rep["passed"])
                self.assertEqual(rep["counts"]["UNVERIFIED"], 1)
                self.assertEqual(rep["counts"]["CONTRADICTED"], 0)
                self.assertEqual(rep["claims"][0]["evidence_card_id"], card_id)

        supported_cases = (
            (
                "A frame shows the label 52.4 MBPS.",
                "A frame shows the label 52.4 MBPS. There is no test record or agreed unit for that label.",
                False,
            ),
            ("脚本计划时长 75 秒。", "脚本计划时长 75 秒。尚无完成片。", False),
            (
                "Room capacity is 46 people.",
                "Room capacity is 46 people. No attendance sheet was supplied.",
                False,
            ),
            (
                "The test proved a sustained speed of 52.4 MBPS.",
                "The test recorded a sustained speed of 52.4 MBPS.",
                True,
            ),
            ("完成片实测时长 75 秒。", "最终完成片实测时长 75 秒。", True),
            (
                "Exactly 46 people attended the event.",
                "Attendance sheet confirmed 46 people attended the event.",
                True,
            ),
            ("系统延迟从 120ms 降至 15ms。", "优化前系统延迟 120ms。优化后系统延迟 15ms。", True),
            ("P99 latency is 1.2s.", "P99 latency is 1200ms.", True),
            ("Latency achieved an 8x speedup.", "Baseline latency was 120ms. Optimized latency was 15ms.", True),
        )
        for claim, ev, needs_review in supported_cases:
            with self.subTest(kind="supported", claim=claim):
                rep = verify_claims(claim, ev)
                self.assertTrue(rep["passed"])
                self.assertEqual(rep["counts"]["SUPPORTED"], 1)
                self.assertEqual(rep["needs_semantic_review"], needs_review)

        svc = WriteHubService(with_store=False)
        ev_meas = "The test recorded a sustained speed of 52.4 MBPS."
        exact_audit = svc.audit(ev_meas, evidence_text=ev_meas)
        self.assertTrue(exact_audit["passed"])
        self.assertEqual(exact_audit["evidence_status"], "checked")

        review_audit = svc.audit("The test proved a sustained speed of 52.4 MBPS.", evidence_text=ev_meas)
        self.assertTrue(review_audit["passed"])
        self.assertTrue(review_audit["fact_verify"]["needs_semantic_review"])
        self.assertEqual(review_audit["evidence_status"], "needs_semantic_review")

        mixed_audit = svc.audit(
            "The test proved a sustained speed of 52.4 MBPS. I think this might be nice?",
            evidence_text=ev_meas,
        )
        self.assertTrue(mixed_audit["passed"])
        self.assertEqual(mixed_audit["evidence_status"], "partially_checked")

        abstain_audit = svc.audit("I think this might be nice?", evidence_text=ev_meas)
        self.assertTrue(abstain_audit["passed"])
        self.assertEqual(abstain_audit["evidence_status"], "no_claims_checked")

        failed_audit = svc.audit(
            "Exactly 46 people attended the event.",
            evidence_text="Room capacity is 46 people. No attendance sheet was supplied.",
        )
        self.assertFalse(failed_audit["passed"])
        self.assertEqual(failed_audit["evidence_status"], "checked")

    def test_neg_scope_converted_zh_head_and_multi_num_unit_overlap(self) -> None:
        c1 = verify_claims("基础套餐不含运费，支持退款。", "基础套餐不含运费，不支持退款。")
        self.assertFalse(c1["passed"])
        self.assertEqual(c1["counts"]["CONTRADICTED"], 1)

        c2 = verify_claims("3 名代表来到现场。", "3 名代表未来到现场。")
        self.assertFalse(c2["passed"])
        self.assertEqual(c2["counts"]["CONTRADICTED"], 1)

        ok_conv = verify_claims("系统耗时 2 分钟，检测通过。", "系统耗时 120 秒，检测通过。")
        self.assertTrue(ok_conv["passed"])
        self.assertEqual(ok_conv["counts"]["SUPPORTED"], 1)

        bad_near = verify_claims("系统耗时 2 分钟，检测通过。", "系统耗时 121 秒，检测通过。")
        self.assertFalse(bad_near["passed"])
        self.assertEqual(bad_near["counts"]["UNVERIFIED"], 1)

        bad_name = verify_claims("系统A耗时 2 分钟，检测通过。", "系统B耗时 120 秒，检测通过。")
        self.assertFalse(bad_name["passed"])
        self.assertEqual(bad_name["counts"]["UNVERIFIED"], 1)

        bad_multi = verify_claims("We hired 34 engineers.", "Budget covers 34 engineers and 6 managers.")
        self.assertFalse(bad_multi["passed"])
        self.assertEqual(bad_multi["counts"]["UNVERIFIED"], 1)
        self.assertEqual(bad_multi["counts"]["CONTRADICTED"], 0)

    def test_multi_num_unit_overlap_orders_and_extract(self) -> None:
        for ev in (
            "Budget covers 34 engineers and 6 managers.",
            "Budget covers 6 engineers and 34 managers.",
        ):
            with self.subTest(ev=ev):
                rep = verify_claims("We hired 34 engineers.", ev)
                self.assertFalse(rep["passed"])
                self.assertEqual(rep["counts"]["UNVERIFIED"], 1)
                self.assertEqual(rep["counts"]["CONTRADICTED"], 0)

        ok_extract = verify_claims("Budget covers 6 engineers.", "Budget covers 6 engineers and 34 managers.")
        self.assertTrue(ok_extract["passed"])
        self.assertEqual(ok_extract["counts"]["SUPPORTED"], 1)

    def test_zh_leading_modifier_before_independent_numeric_clauses(self) -> None:
        ev = "逐帧检查完整副本读到 316 帧。故意截短的副本读到 180 帧。"
        draft = "逐帧检查后，完整副本读到 316 帧，故意截短的副本读到 180 帧。"
        ok = verify_claims(draft, ev)
        self.assertTrue(ok["passed"])
        self.assertEqual(ok["counts"]["SUPPORTED"], 2)
        self.assertEqual(ok["counts"]["CONTRADICTED"], 0)
        self.assertEqual([c["evidence_card_id"] for c in ok["claims"]], ["E01", "E02"])
        self.assertEqual(ok["claims"][0]["claim"], "逐帧检查后，完整副本读到 316 帧")
        self.assertEqual(ok["claims"][1]["claim"], "故意截短的副本读到 180 帧")

        swapped = verify_claims("逐帧检查后，完整副本读到 180 帧，故意截短的副本读到 316 帧。", ev)
        self.assertFalse(swapped["passed"])
        self.assertEqual(swapped["counts"]["CONTRADICTED"], 2)
        self.assertEqual([c["evidence_card_id"] for c in swapped["claims"]], ["E01", "E02"])

        missing_second = verify_claims(draft, "逐帧检查完整副本读到 316 帧。")
        self.assertFalse(missing_second["passed"])
        self.assertEqual(missing_second["counts"]["SUPPORTED"], 1)
        self.assertEqual(missing_second["counts"]["CONTRADICTED"], 1)

        missing_all = verify_claims(draft, "")
        self.assertFalse(missing_all["passed"])
        self.assertEqual(missing_all["counts"]["UNVERIFIED"], 2)

        compact = verify_claims("实测后，完整版316帧，截短版180帧。", "完整版316帧。截短版180帧。")
        self.assertTrue(compact["passed"])
        self.assertEqual(compact["counts"]["SUPPORTED"], 2)
        self.assertEqual([c["evidence_card_id"] for c in compact["claims"]], ["E01", "E02"])

    def test_zh_enum_close_swapped_vs_correct_quantities(self) -> None:
        ev = "第一列车实到 241 人。第二列车实到 243 人。"
        swapped = verify_claims("售检票结束后，第一列车实到 243 人，第二列车实到 241 人。", ev)
        self.assertFalse(swapped["passed"])
        self.assertEqual(swapped["counts"]["CONTRADICTED"], 2)
        self.assertEqual([c["evidence_card_id"] for c in swapped["claims"]], ["E01", "E02"])

        ok = verify_claims("售检票结束后，第一列车实到 241 人，第二列车实到 243 人。", ev)
        self.assertTrue(ok["passed"])
        self.assertEqual(ok["counts"]["SUPPORTED"], 2)
        self.assertEqual(ok["counts"]["CONTRADICTED"], 0)
        self.assertEqual([c["evidence_card_id"] for c in ok["claims"]], ["E01", "E02"])

        unrelated_third = verify_claims(
            "售检票结束后，第一列车实到 242 人，第二列车实到 243 人。",
            f"{ev}第三列车实到 242 人。",
        )
        self.assertTrue(unrelated_third["passed"])
        self.assertEqual(unrelated_third["counts"]["SUPPORTED"], 2)
        self.assertEqual([c["evidence_card_id"] for c in unrelated_third["claims"]], ["E01", "E02"])

    def test_zh_prefaced_factual_prefix_and_missing_same_value_item(self) -> None:
        ev = "检测未通过。完整副本读到 316 帧。故意截短的副本读到 180 帧。"
        bad_pass = verify_claims("检测通过，完整副本读到 316 帧，故意截短的副本读到 180 帧。", ev)
        self.assertFalse(bad_pass["passed"])
        self.assertEqual(bad_pass["counts"]["CONTRADICTED"], 1)
        self.assertEqual(bad_pass["counts"]["SUPPORTED"], 0)

        bad_goal = verify_claims(
            "当日达成目标，完整副本读到 316 帧，故意截短的副本读到 180 帧。",
            "当日未达成目标。完整副本读到 316 帧。故意截短的副本读到 180 帧。",
        )
        self.assertFalse(bad_goal["passed"])
        self.assertEqual(bad_goal["counts"]["CONTRADICTED"], 1)
        self.assertEqual(bad_goal["counts"]["SUPPORTED"], 0)

        bus_draft = "按车次统计，早班车共载客 41 人，晚班车共载客 41 人。"
        only_early = verify_claims(bus_draft, "早班车共载客 41 人。")
        self.assertFalse(only_early["passed"])
        self.assertEqual(only_early["counts"]["SUPPORTED"], 1)
        self.assertEqual(only_early["counts"]["UNVERIFIED"], 1)
        self.assertEqual(only_early["counts"]["CONTRADICTED"], 0)

        both_buses = verify_claims(bus_draft, "早班车共载客 41 人。晚班车共载客 41 人。")
        self.assertTrue(both_buses["passed"])
        self.assertEqual(both_buses["counts"]["SUPPORTED"], 2)
        self.assertEqual(both_buses["counts"]["UNVERIFIED"], 0)
        self.assertEqual([c["evidence_card_id"] for c in both_buses["claims"]], ["E01", "E02"])

    def test_zh_prefaced_numbered_subject_exact_boundary(self) -> None:
        ev_eleven = "二号列车实到 316 人。十一号列车实到 180 人。"
        for draft in (
            "按车次统计，二号列车实到 316 人，一号列车实到 180 人。",
            "按车次统计，一号列车实到 180 人，二号列车实到 316 人。",
        ):
            with self.subTest(kind="false_substring", draft=draft):
                rep = verify_claims(draft, ev_eleven)
                self.assertFalse(rep["passed"])
                self.assertEqual(rep["counts"]["SUPPORTED"], 1)
                self.assertEqual(rep["counts"]["UNVERIFIED"], 1)
                self.assertEqual(rep["counts"]["CONTRADICTED"], 0)

        ok_one = verify_claims(
            "按车次统计，二号列车实到 316 人，一号列车实到 180 人。",
            "二号列车实到 316 人。一号列车实到 180 人。",
        )
        self.assertTrue(ok_one["passed"])
        self.assertEqual(ok_one["counts"]["SUPPORTED"], 2)
        self.assertEqual(ok_one["counts"]["UNVERIFIED"], 0)
        self.assertEqual([c["evidence_card_id"] for c in ok_one["claims"]], ["E01", "E02"])

        ok_eleven = verify_claims(
            "按车次统计，二号列车实到 316 人，十一号列车实到 180 人。",
            ev_eleven,
        )
        self.assertTrue(ok_eleven["passed"])
        self.assertEqual(ok_eleven["counts"]["SUPPORTED"], 2)
        self.assertEqual(ok_eleven["counts"]["UNVERIFIED"], 0)
        self.assertEqual([c["evidence_card_id"] for c in ok_eleven["claims"]], ["E01", "E02"])

    def test_zh_prefaced_structural_lead_and_suffix_wording(self) -> None:
        bad_result = verify_claims(
            "检测合格，完整副本读到 316 帧，故意截短的副本读到 180 帧。",
            "检测不合格。完整副本读到 316 帧。故意截短的副本读到 180 帧。",
        )
        self.assertFalse(bad_result["passed"])
        self.assertEqual(bad_result["counts"]["CONTRADICTED"], 1)
        self.assertEqual(bad_result["counts"]["SUPPORTED"], 0)

        train_draft = "按车次统计，共有 316 人乘坐一号列车，共有 180 人乘坐二号列车。"
        bad_after = verify_claims(train_draft, "共有 316 人乘坐十一号列车。共有 180 人乘坐二号列车。")
        self.assertFalse(bad_after["passed"])
        self.assertEqual(bad_after["counts"]["SUPPORTED"], 1)
        self.assertEqual(bad_after["counts"]["UNVERIFIED"], 1)
        self.assertEqual(bad_after["counts"]["CONTRADICTED"], 0)

        ok_after = verify_claims(train_draft, "共有 316 人乘坐一号列车。共有 180 人乘坐二号列车。")
        self.assertTrue(ok_after["passed"])
        self.assertEqual(ok_after["counts"]["SUPPORTED"], 2)
        self.assertEqual(ok_after["counts"]["UNVERIFIED"], 0)
        self.assertEqual([c["evidence_card_id"] for c in ok_after["claims"]], ["E01", "E02"])

        bad_unit = verify_claims(
            "清点后，甲仓入库 316 箱，乙仓入库 180 箱。",
            "甲仓入库 316 包。乙仓入库 180 包。",
        )
        self.assertFalse(bad_unit["passed"])
        self.assertEqual(bad_unit["counts"]["UNVERIFIED"], 2)
        self.assertEqual(bad_unit["counts"]["SUPPORTED"], 0)
        self.assertEqual(bad_unit["counts"]["CONTRADICTED"], 0)

    def test_zh_prefaced_negated_lead_presupposition(self) -> None:
        for draft, ev in (
            (
                "检测合格后，完整副本读到 316 帧，故意截短的副本读到 180 帧。",
                "检测不合格。完整副本读到 316 帧。故意截短的副本读到 180 帧。",
            ),
            (
                "按期达标，完整副本读到 316 帧，故意截短的副本读到 180 帧。",
                "未按期达标。完整副本读到 316 帧。故意截短的副本读到 180 帧。",
            ),
            (
                "按期达标，完整副本读到 316 帧，故意截短的副本读到 180 帧。",
                "按期没达标。完整副本读到 316 帧。故意截短的副本读到 180 帧。",
            ),
            (
                "按期能达标，完整副本读到 316 帧，故意截短的副本读到 180 帧。",
                "按期不能达标。完整副本读到 316 帧。故意截短的副本读到 180 帧。",
            ),
        ):
            with self.subTest(draft=draft):
                rep = verify_claims(draft, ev)
                self.assertFalse(rep["passed"])
                self.assertEqual(rep["counts"]["UNVERIFIED"], 1)
                self.assertEqual(rep["counts"]["SUPPORTED"], 1)
                self.assertEqual(rep["counts"]["CONTRADICTED"], 0)

        ok_unrelated = verify_claims(
            "检测合格后，完整副本读到 316 帧，故意截短的副本读到 180 帧。",
            "检测合格后未发现异常。完整副本读到 316 帧。故意截短的副本读到 180 帧。",
        )
        self.assertTrue(ok_unrelated["passed"])
        self.assertEqual(ok_unrelated["counts"]["SUPPORTED"], 2)
        self.assertEqual(ok_unrelated["counts"]["UNVERIFIED"], 0)
        self.assertEqual(ok_unrelated["counts"]["CONTRADICTED"], 0)


if __name__ == "__main__":
    unittest.main()
