"""An action cannot borrow an adjacent quantity. Keep the author's source available."""
import unittest
from unittest.mock import patch

from writehub.stages.truth.fact_verify import verify_claims
from writehub.surfaces.facade import WriteHubService


class TestFactBinding(unittest.TestCase):
    def test_original_action_is_not_its_neighbour(self):
        evidence = "联合验收放行了 2 组说明错误的样本，拦截了 0 组"
        service = WriteHubService(with_store=False)
        for name, verdict in [("放行", "SUPPORTED"), ("拦截", "CONTRADICTED"), ("封存", "UNVERIFIED")]:
            text = "联合验收" + name + "了 2 组说明错误的样本"
            report = service.fact("verify", text=text, evidence_text=evidence)
            self.assertEqual(report["claims"][0]["verdict"], verdict)
            self.assertEqual(report["claims"][0]["evidence_quote"], evidence)
            self.assertEqual(report["ok"], verdict == "SUPPORTED")
            for strict in (False, True):
                audit = service.audit(text, "editorial_wechat", locale="zh-CN", evidence_text=evidence,
                                      strict_review=strict, use_oss=False)
                self.assertEqual(audit["ok"], audit["passed"])
                self.assertEqual(audit["passed"], report["ok"])

    def test_reordering_and_substitution(self):
        for source in ("美术馆借出11幅油画，收回4幅。", "美术馆收回4幅油画，借出11幅。"):
            for action, count in [("借出", 4), ("收回", 11)]:
                text = f"美术馆{action}{count}幅油画。"
                self.assertEqual(verify_claims(text, source)["counts"]["CONTRADICTED"], 1)
            self.assertTrue(verify_claims(source, source)["passed"])
            for text in ("美术馆售出11幅油画。", "画廊借出11幅油画。", "美术馆借出11幅素描。"):
                self.assertEqual(verify_claims(text, source)["counts"]["UNVERIFIED"], 1)

    def test_inferred_subject_is_not_confirmed(self):
        for text in ("编辑保留了1段。", "张三卖了2个苹果。", "张三丰卖了2个苹果。"):
            source = "编辑删去3段，保留了1段。" if "编辑" in text else "张三丰买了3个苹果，卖了2个。"
            report = verify_claims(text, source)
            self.assertEqual(report["counts"]["PARTIALLY_SUPPORTED"], 1)
            self.assertTrue(report["needs_semantic_review"])

    def test_no_model_upgrade_of_missing_action(self):
        with patch("writehub.connectors.local_gpu.call_local_llm") as model:
            report = verify_claims("编辑改写了3段。", "编辑删去3段，保留了1段。", use_local_llm=True)
            self.assertEqual(report["counts"]["UNVERIFIED"], 1)
            model.assert_not_called()
