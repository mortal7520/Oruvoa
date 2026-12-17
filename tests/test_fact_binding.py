"""An action cannot borrow an adjacent quantity. Keep the author's source available."""
import unittest
from unittest.mock import patch

from writehub.stages.truth.fact_verify import verify_claims
from writehub.surfaces.facade import WriteHubService


class TestFactBinding(unittest.TestCase):
    def test_original_action_is_not_its_neighbour(self):
        evidence = "联合验收放行了 2 组说明错误的样本，拦截了 0 组"
        service = WriteHubService(with_store=False)
        # The actor of the second action is implicit. A mismatch blocks
        # distribution even when the subject cannot be established.
        for name, verdict in [("放行", "SUPPORTED"), ("拦截", "UNVERIFIED"), ("封存", "UNVERIFIED")]:
            text = "联合验收" + name + "了 2 组说明错误的样本"
            report = service.fact("verify", text=text, evidence_text=evidence)
            self.assertEqual(report["claims"][0]["verdict"], verdict)
            self.assertEqual(report["claims"][0]["evidence_quote"], evidence)
            self.assertEqual(report["ok"], verdict == "SUPPORTED")
            if name == "拦截":
                self.assertTrue(report["needs_semantic_review"])
                self.assertIn("different count", report["claims"][0]["reason"])
                explicit = evidence.replace("，", "，联合验收")
                self.assertEqual(verify_claims(text, explicit)["counts"]["CONTRADICTED"], 1)
            for strict in (False, True):
                audit = service.audit(text, "editorial_wechat", locale="zh-CN", evidence_text=evidence,
                                      strict_review=strict, use_oss=False)
                self.assertEqual(audit["ok"], audit["passed"])
                self.assertEqual(audit["passed"], report["ok"])

    def test_reordering_and_substitution(self):
        for source in ("美术馆借出11幅油画，收回4幅。", "美术馆收回4幅油画，借出11幅。"):
            for action, count in [("借出", 4), ("收回", 11)]:
                text = f"美术馆{action}{count}幅油画。"
                report = verify_claims(text, source)
                self.assertFalse(report["passed"])
                implicit = not source.startswith("美术馆" + action)
                self.assertEqual(report["counts"]["UNVERIFIED" if implicit else "CONTRADICTED"], 1)
                self.assertEqual(report["needs_semantic_review"], implicit)
            self.assertTrue(verify_claims(source, source)["passed"])
            for text in ("美术馆售出11幅油画。", "画廊借出11幅油画。", "美术馆借出11幅素描。"):
                self.assertEqual(verify_claims(text, source)["counts"]["UNVERIFIED"], 1)

    def test_inferred_subject_is_not_confirmed(self):
        for text in ("编辑保留了1段。", "张三卖了2个苹果。", "张三丰卖了2个苹果。"):
            source = "编辑删去3段，保留了1段。" if "编辑" in text else "张三丰买了3个苹果，卖了2个。"
            report = verify_claims(text, source)
            self.assertEqual(report["counts"]["PARTIALLY_SUPPORTED"], 1)
            self.assertTrue(report["needs_semantic_review"])

    def test_unbound_numeric_clause_cannot_borrow_a_neighbour(self):
        evidence = "美术馆借出11幅油画，收回4幅。"
        for text, source in [
            ("美术馆借出4幅油画并收回11幅。", evidence),
            ("美术馆借出4幅油画、收回11幅。", evidence),
            ("2 组说明错误的样本被联合验收拦截了", "联合验收放行了 2 组说明错误的样本，拦截了 0 组"),
            ("书库调出9箱书并入库3箱。", "书库调出3箱书，入库9箱。"),
        ]:
            with self.subTest(text=text):
                result = verify_claims(text, source)
                self.assertFalse(result["passed"])
                self.assertEqual(result["counts"]["UNVERIFIED"], 1)
        for text in ("核对后，美术馆借出11幅油画。", evidence):
            self.assertTrue(verify_claims(text, evidence)["passed"])

    def test_verbatim_dates_and_measures_do_not_hide_the_action(self):
        for lead, tail in [("2025年，", ""), ("3月15日，", ""), ("", "，占比36%")]:
            source = f"{lead}美术馆借出11幅油画，收回4幅{tail}。"
            for n, verdict in [(11, "SUPPORTED"), (4, "CONTRADICTED")]:
                text = f"{lead}美术馆借出{n}幅油画{tail}。"
                with self.subTest(text=text):
                    self.assertEqual(verify_claims(text, source)["counts"][verdict], 1)

    def test_an_unresolved_clause_cannot_hide_a_conflict(self):
        for evidence, left, right in [
            ("2025年，美术馆借出11幅油画，收回4幅。", "在2025年", "美术馆借出4幅油画"),
            ("美术馆没有借出11幅油画，收回4幅。", "美术馆没有借出4幅油画", "收回11幅"),
            ("书库调入8箱书，发出3箱。", "或许有2项", "书库调入3箱书"),
        ]:
            for text in (left + "，" + right, right + "，" + left):
                with self.subTest(text=text):
                    self.assertEqual(verify_claims(text, evidence)["counts"]["CONTRADICTED"], 1)
        report = verify_claims("在2025年，美术馆收回4幅油画。", "2025年，美术馆借出11幅油画，收回4幅。")
        self.assertEqual(report["counts"]["UNVERIFIED"], 1)

    def test_different_denied_counts_are_not_mutually_exclusive(self):
        for neg in ("没有", "未"):
            text = f"美术馆{neg}借出4幅油画。"
            source = f"美术馆{neg}借出11幅油画，收回4幅。"
            result = verify_claims(text, source)
            self.assertEqual(result["counts"]["UNVERIFIED"], 1)
            self.assertTrue(result["needs_semantic_review"])
            self.assertTrue(verify_claims(source, source)["passed"])

    def test_requested_pair_needs_one_source_row_in_either_order(self):
        rows = ["The 1 m switched cable is 959149.", "The 2 m switched cable is 959150."]
        for evidence in (" ".join(rows), " ".join(reversed(rows))):
            for length, number in [(1, "959149"), (2, "959150")]:
                for text in (f"Could you quote the {length} m switched cable (part {number})?",
                             f"The {length} m switched cable is {number}."):
                    with self.subTest(text=text, evidence=evidence):
                        self.assertTrue(verify_claims(text, evidence)["passed"])
                        wrong = text.replace(number, "959150" if length == 1 else "959149")
                        self.assertFalse(verify_claims(wrong, evidence)["passed"])

    def test_exact_codes_and_measured_values(self):
        source = "The 60 s timer uses 08123."
        self.assertTrue(verify_claims("The 1 minute timer uses 08123.", source)["passed"])
        for code in ("08124", "8123"):
            self.assertFalse(verify_claims(f"The 1 minute timer uses {code}.", source)["passed"])
        self.assertTrue(verify_claims("The team met 24 readers in 2024.",
                                     "During 2024 the team met 24 readers.")["passed"])

    def test_each_field_is_bound_once(self):
        with patch("writehub.connectors.local_gpu.call_local_llm") as model:
            for text in ("Use 18 sleeves for kit 17.", "Use 17 sleeves for kit 17."):
                result = verify_claims(text, "Use 17 sleeves for kit 18.", use_local_llm=True)
                self.assertFalse(result["passed"])
            model.assert_not_called()
        self.assertTrue(verify_claims("The team counted 1,230 steps in 4 minutes.",
                                     "The team counted 1230 steps in 4 minutes.")["passed"])

    def test_no_model_upgrade_of_missing_action(self):
        with patch("writehub.connectors.local_gpu.call_local_llm") as model:
            report = verify_claims("编辑改写了3段。", "编辑删去3段，保留了1段。", use_local_llm=True)
            self.assertEqual(report["counts"]["UNVERIFIED"], 1)
            model.assert_not_called()

    def test_qualifier_and_denial_mismatches_survive_pairing(self):
        source = "2025年，美术馆借出11幅油画，收回4幅，占比36%。"
        for text in ("2024年，美术馆借出11幅油画。", "美术馆借出11幅油画，占比50%。", "美术馆没有借出11幅油画。"):
            with self.subTest(text=text):
                self.assertEqual(verify_claims(text, source)["counts"]["CONTRADICTED"], 1)
        for text in ("2025年，美术馆借出11幅油画。", "美术馆借出11幅油画，占比36%。"):
            self.assertTrue(verify_claims(text, source)["passed"])

    def test_implicit_actor_mismatch_always_requires_attribution_review(self):
        for text, source in [("张三卖了3个苹果。", "张三丰买了3个苹果，卖了2个。"),
                             ("中国拦截了10笔交易。", "中国银行放行了10笔交易，拦截了2笔。")]:
            report = verify_claims(text, source)
            self.assertFalse(report["passed"])
            self.assertTrue(report["claims"][0]["needs_semantic_review"])
            self.assertEqual(report["counts"]["UNVERIFIED"], 1)

    def test_unresolved_attribution_or_scope_is_not_disproof(self):
        for claim, source in [
            ("2024年，编辑改写了3段。", "2025年，编辑删去3段，保留了1段。"),
            ("编辑删去3段，占比超过20%。", "编辑删去3段，保留了1段，占比超过36%。"),
            ("美术馆并非没有借出11幅油画。", "美术馆借出11幅油画，收回4幅。"),
            ("2024年，美术馆没有借出11幅油画。", "2025年，美术馆借出11幅油画，收回4幅。"),
            ("2024年，张三卖了3个苹果。", "2025年，张三丰买了3个苹果，卖了2个。"),
        ]:
            with self.subTest(claim=claim):
                report = verify_claims(claim, source)
                self.assertFalse(report["passed"])
                self.assertEqual(report["counts"]["CONTRADICTED"], 0)
                self.assertTrue(report["needs_semantic_review"])

    def test_ordered_fields_and_unrelated_pairs_are_not_enumerations(self):
        for claim, source in [
            ("Wins and losses are 18 and 17.", "Wins and losses are 17 and 18."),
            ("Team 18 defeated Team 17 with ratios 1.5 and 2.5.",
             "Team 17 defeated Team 18 with ratios 1.5 and 2.5."),
            ("Kits 18 and 17 arrived first and last respectively.",
             "Kits 17 and 18 arrived first and last respectively."),
            ("Servers 18 and 17 act as primary and standby.",
             "Servers 17 and 18 act as primary and standby."),
        ]:
            self.assertFalse(verify_claims(claim, source)["passed"])
            self.assertTrue(verify_claims(source, source)["passed"])

    def test_compare_counts_only_inside_the_recorded_period(self):
        source = "2025年，美术馆借出11幅油画，收回4幅。"
        for period in ("2024年", "第2季度", "2025年上半年", "2024上半年",
                       "2024-05-01", "2025Q2", "第2期", "2025年"):
            for clauses in [(period, "美术馆借出4幅油画"), ("美术馆借出4幅油画", period)]:
                result = verify_claims("，".join(clauses), source)
                self.assertFalse(result["passed"])
                self.assertEqual(result["counts"]["CONTRADICTED"], int(period == "2025年"))
                self.assertEqual(result["needs_semantic_review"], period != "2025年")

    def test_another_measure_is_not_a_change_of_period(self):
        source = "2025年，归还率36%，美术馆借出11幅油画，收回4幅。"
        for rate in ("归还率50%", "归还率超过30%", "归还率36%"):
            for period in ("2025年", "2024年", "2025年上半年"):
                for pair in [(rate, "美术馆借出4幅油画"), ("美术馆借出4幅油画", rate)]:
                    result = verify_claims("，".join((period, *pair)), source)
                    self.assertFalse(result["passed"])
                    self.assertEqual(result["counts"]["CONTRADICTED"], int(period == "2025年"))

    def test_integer_display_and_unordered_pair(self):
        for text, source in [("The team met 24 readers in 2024.", "During 2024 the team met 24.0 readers."),
                             ("Kits 18 and 17 passed inspection.", "Kits 17 and 18 passed inspection.")]:
            for a, b in ((text, source), (source, text)):
                self.assertTrue(verify_claims(a, b)["passed"])
