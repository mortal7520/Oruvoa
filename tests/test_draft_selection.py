"""Data-driven regression tests for evidence-safe draft selection (compare, Pareto & GEPA)."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from writehub.connectors.local_gpu import call_local_llm
from writehub.kernel.manifest import temporary_disabled_modules
from writehub.stages.craft.editorial import compare_drafts_style_controlled, evaluate_draft_evidence
from writehub.stages.craft.evolve_rewrite import pareto_rank_candidates, run_gepa_evolution
from writehub.stages.truth.fact_verify import verify_claims
from writehub.surfaces.cli import main as cli_main
from writehub.surfaces.facade import WriteHubService
from writehub.surfaces.mcp_server import handle_jsonrpc_request


class TestDraftSelectionEvidenceSafety(unittest.TestCase):
    def setUp(self) -> None:
        self.svc = WriteHubService(with_store=False)

    def test_service_compare_and_pareto_evidence_vectors(self) -> None:
        vectors = (
            ("en_repro_contradicted_vs_abstained", "Orders fell 30% in April.", "Orders rose 30% in April.", "Orders fell in April.", "tie", None, "contradicted", "abstained_only"),
            ("en_swapped_contradicted_vs_abstained", "Orders rose 30% in April.", "Orders fell 30% in April.", "Orders rose in April.", "tie", None, "contradicted", "abstained_only"),
            ("zh_repro_contradicted_vs_abstained", "订单下降了30%。", "订单增长了30%。", "订单下降了。", "tie", None, "contradicted", "abstained_only"),
            ("zh_swapped_contradicted_vs_abstained", "订单增长了30%。", "订单下降了30%。", "订单增长了。", "tie", None, "contradicted", "abstained_only"),
            ("en_supported_vs_opposite", "Orders fell 30% in April.", "Orders rose 30% in April.", "Orders fell 30% in April.", "B", "B", "contradicted", "supported"),
            ("en_swapped_supported_vs_opposite", "Orders rose 30% in April.", "Orders rose 30% in April.", "Orders fell 30% in April.", "A", "A", "supported", "contradicted"),
            ("zh_supported_vs_opposite", "订单下降了30%。", "订单增长了30%。", "订单下降了30%。", "B", "B", "contradicted", "supported"),
            ("zh_swapped_supported_vs_opposite", "订单增长了30%。", "订单增长了30%。", "订单下降了30%。", "A", "A", "supported", "contradicted"),
            ("unit_conflict", "Latency was 100 seconds.", "Latency was 100 ms.", "Latency was 100 seconds.", "B", "B", "contradicted", "supported"),
            ("unit_unverified", "Latency was 100 seconds.", "We ran 100 steps.", "Latency was 100 seconds.", "B", "B", "unverified", "supported"),
            ("dropped_caveat_en", "Latency was 12ms only on Linux.", "Latency was 12ms.", "Latency was 12ms only on Linux.", "B", "B", "caveat_dropped", "supported"),
            ("dropped_caveat_zh", "网络延迟为 50ms，仅限 Linux 环境。", "网络延迟为 50ms。", "网络延迟为 50ms，仅限 Linux 环境。", "B", "B", "caveat_dropped", "supported"),
            ("partially_supported_ineligible", "Latency was 12ms.", "Latency was 12ms with 500 users.", "Latency was 12ms.", "B", "B", "partially_supported", "supported"),
            ("empty_draft_never_wins", "Orders fell 30% in April.", "   \n  ", "Orders fell 30% in April.", "B", "B", "empty_draft", "supported"),
            ("all_failed_both_contradicted", "Orders fell 30% in April.", "Orders rose 30% in April.", "Orders fell 50% in April.", "tie", None, "contradicted", "contradicted"),
            ("both_supported_no_arbitrary_winner", "Orders fell 30% in April.", "Orders fell 30% in April.", "April orders fell 30%.", "tie", None, "supported", "supported"),
        )
        for name, ev, draft_a, draft_b, want_cmp, want_par, status_a, status_b in vectors:
            with self.subTest(case=name):
                cmp_res = self.svc.editorial("compare", draft_a=draft_a, draft_b=draft_b, evidence_text=ev)
                self.assertEqual(cmp_res["winner"], want_cmp)
                self.assertTrue(cmp_res["semantic_judge_required"])
                self.assertEqual(cmp_res["draft_a"]["evidence_status"], status_a)
                self.assertEqual(cmp_res["draft_b"]["evidence_status"], status_b)
                self.assertIn("SUPPORTED", cmp_res["draft_a"]["verdict_counts"])
                self.assertIn("CONTRADICTED", cmp_res["draft_b"]["verdict_counts"])

                par_res = self.svc.gpu(
                    "pareto",
                    candidates=[{"label": "A", "text": draft_a}, {"label": "B", "text": draft_b}],
                    evidence_text=ev,
                )
                self.assertEqual(par_res["recommended_label"], want_par)
                if want_par is None:
                    self.assertIsNone(par_res["recommended_index"])
                else:
                    self.assertEqual(par_res["recommended_index"], 0 if want_par == "A" else 1)
                self.assertEqual(par_res["candidates"][0]["scores"], {})
                self.assertEqual(par_res["candidates"][1]["scores"], {})
                if status_a == "caveat_dropped":
                    self.assertTrue(cmp_res["draft_a"]["caveat_warnings"])
                    self.assertTrue(par_res["candidates"][0]["caveat_warnings"])
                if status_a == "contradicted":
                    c0 = cmp_res["draft_a"]["claims"][0]
                    self.assertGreaterEqual(c0["evidence_line"], 1)
                    self.assertTrue(bool(c0["evidence_quote"]))
                if name == "all_failed_both_contradicted":
                    self.assertTrue(par_res["all_candidates_failed_gate"])
                    self.assertEqual(par_res["pareto_frontier_indices"], [])

    def test_explicit_scores_safety_and_genuine_pareto(self) -> None:
        ev = "Orders fell 30% in April."
        # Caller scores cannot override failed evidence.
        override_try = self.svc.gpu(
            "pareto",
            candidates=[
                {"label": "wrong_high_score", "text": "Orders rose 30% in April.", "scores": {"fact_preservation": 100.0, "clarity": 100.0}},
                {"label": "right_low_score", "text": "Orders fell 30% in April.", "scores": {"fact_preservation": 5.0, "clarity": 5.0}},
            ],
            evidence_text=ev,
        )
        self.assertEqual(override_try["recommended_label"], "right_low_score")
        self.assertFalse(override_try["candidates"][0]["gate_passed"])

        # All-failed candidates never get picked even with 100.0 caller scores.
        all_bad = self.svc.gpu(
            "pareto",
            candidates=[
                {"label": "bad1", "text": "Orders rose 30% in April.", "scores": {"fact_preservation": 100.0}},
                {"label": "bad2", "text": "Orders fell 50% in April.", "scores": {"fact_preservation": 100.0}},
            ],
            evidence_text=ev,
        )
        self.assertTrue(all_bad["all_candidates_failed_gate"])
        self.assertIsNone(all_bad["recommended_index"])
        self.assertIsNone(all_bad["recommended_label"])
        self.assertEqual(all_bad["pareto_frontier_indices"], [])

        # Genuine supplied axes select a unique Pareto-dominant verified draft and abstain on trade-offs.
        dom = self.svc.gpu(
            "pareto",
            candidates=[
                {"label": "A", "text": "Orders fell 30% in April.", "scores": {"clarity": 90.0, "brevity": 85.0}},
                {"label": "B", "text": "April orders fell 30%.", "scores": {"clarity": 70.0, "brevity": 60.0}},
            ],
            evidence_text=ev,
        )
        self.assertTrue(dom["pareto_applied"])
        self.assertEqual(dom["pareto_axes"], ["brevity", "clarity"])
        self.assertEqual(dom["recommended_label"], "A")

        tradeoff = self.svc.gpu(
            "pareto",
            candidates=[
                {"label": "A", "text": "Orders fell 30% in April.", "scores": {"clarity": 90.0, "brevity": 60.0}},
                {"label": "B", "text": "April orders fell 30%.", "scores": {"clarity": 60.0, "brevity": 90.0}},
            ],
            evidence_text=ev,
        )
        self.assertTrue(tradeoff["pareto_applied"])
        self.assertIsNone(tradeoff["recommended_index"])
        self.assertIsNone(tradeoff["recommended_label"])
        self.assertEqual(tradeoff["pareto_frontier_indices"], [0, 1])

    def test_detached_truth_and_no_evidence_style_only(self) -> None:
        ev = "Orders fell 30% in April."
        with temporary_disabled_modules(("stages.truth",)):
            cmp_det = self.svc.editorial("compare", draft_a="Orders fell 30% in April.", draft_b="Orders rose 30% in April.", evidence_text=ev)
            self.assertEqual(cmp_det["winner"], "tie")
            self.assertTrue(cmp_det["semantic_judge_required"])
            self.assertFalse(cmp_det["draft_a"]["evidence_verified"])
            self.assertEqual(cmp_det["draft_a"]["evidence_status"], "truth_detached")

            par_det = self.svc.gpu(
                "pareto",
                candidates=[{"label": "A", "text": "Orders fell 30% in April."}, {"label": "B", "text": "Orders rose 30% in April."}],
                evidence_text=ev,
            )
            self.assertIsNone(par_det["recommended_index"])
            self.assertIsNone(par_det["recommended_label"])
            self.assertFalse(par_det["candidates"][0]["evidence_verified"])
            self.assertEqual(par_det["candidates"][0]["evidence_status"], "truth_detached")

        # No-evidence style-only: never declare verified or pick a winner from slop/markdown/length or caller scores.
        clean = "Latency improved after caching."
        slop = "We delve into a tapestry of innovation. Ultimately, the future is a testament to the power of unity."
        cmp_none = self.svc.editorial("compare", draft_a=clean, draft_b=slop, evidence_text="")
        self.assertEqual(cmp_none["winner"], "tie")
        self.assertTrue(cmp_none["semantic_judge_required"])
        self.assertFalse(cmp_none["draft_a"]["evidence_verified"])
        self.assertEqual(cmp_none["draft_a"]["evidence_status"], "missing_evidence")

        par_none = self.svc.gpu(
            "pareto",
            candidates=[
                {"label": "clean", "text": clean, "scores": {"clarity": 99.0}},
                {"label": "slop", "text": slop, "scores": {"clarity": 10.0}},
            ],
            evidence_text="",
            source_text="Source mentions 99ms latency.",
        )
        self.assertIsNone(par_none["recommended_index"])
        self.assertIsNone(par_none["recommended_label"])
        self.assertFalse(par_none["candidates"][0]["evidence_verified"])
        self.assertEqual(par_none["candidates"][0]["evidence_status"], "missing_evidence")

    def test_protected_invariants_frontmatter_code_math(self) -> None:
        src = "---\ntitle: April\nversion: 2\n---\nOrders fell 30% in April.\n\n$E = mc^2$\n\n```python\nx = 999\n```\n"
        ev = "Orders fell 30% in April."
        broken = "Orders fell 30% in April."

        cmp_inv = self.svc.editorial("compare", draft_a=broken, draft_b=src, evidence_text=ev, source_text=src)
        self.assertEqual(cmp_inv["winner"], "B")
        self.assertFalse(cmp_inv["draft_a"]["invariants_preserved"])
        self.assertTrue(cmp_inv["draft_b"]["invariants_preserved"])
        self.assertTrue(cmp_inv["draft_b"]["evidence_verified"])

        par_inv = self.svc.gpu(
            "pareto",
            candidates=[
                {"label": "broken", "text": broken, "scores": {"clarity": 100.0}},
                {"label": "intact", "text": src, "scores": {"clarity": 10.0}},
            ],
            evidence_text=ev,
            source_text=src,
        )
        self.assertEqual(par_inv["recommended_label"], "intact")
        self.assertFalse(par_inv["candidates"][0]["invariants_preserved"])
        self.assertTrue(par_inv["candidates"][1]["invariants_preserved"])

        all_broken = self.svc.gpu(
            "pareto",
            candidates=[{"label": "b1", "text": broken}, {"label": "b2", "text": "April orders fell 30%."}],
            evidence_text=ev,
            source_text=src,
        )
        self.assertTrue(all_broken["all_candidates_failed_gate"])
        self.assertIsNone(all_broken["recommended_index"])
        self.assertEqual(all_broken["pareto_frontier_indices"], [])

    def test_direct_helpers_and_gepa_conservative_behavior(self) -> None:
        # Direct compare without verifier abstains on prose evidence (never rewards matching numbers in prose).
        cmp_prose = compare_drafts_style_controlled(
            "Orders rose 30% in April.",
            "Orders fell in April.",
            evidence_text="Orders fell 30% in April.",
        )
        self.assertEqual(cmp_prose["winner"], "tie")
        self.assertTrue(cmp_prose["semantic_judge_required"])

        # Narrow bare-numeric diagnostic remains labeled non-semantic for bare numeric evidence only.
        cmp_bare = compare_drafts_style_controlled(
            "Measured 12ms latency.",
            "We delve into a tapestry of innovation.",
            evidence_text="12ms",
        )
        self.assertEqual(cmp_bare["winner"], "A")
        self.assertEqual(cmp_bare["methodology"], "bare_numeric_coverage_diagnostic")
        self.assertTrue(cmp_bare["semantic_judge_required"])
        self.assertFalse(cmp_bare["semantic_endorsement"])

        # Direct pareto without verifier abstains on conflicting prose; exact full evidence text is flagged exact match.
        par_prose = pareto_rank_candidates(
            [{"label": "A", "text": "Orders rose 30% in April."}, {"label": "B", "text": "Orders fell in April."}],
            evidence_text="Orders fell 30% in April.",
        )
        self.assertIsNone(par_prose["recommended_index"])
        self.assertIsNone(par_prose["recommended_label"])

        par_exact = pareto_rank_candidates(
            [{"label": "A", "text": "Orders rose 30% in April."}, {"label": "B", "text": "Orders fell 30% in April."}],
            evidence_text="Orders fell 30% in April.",
        )
        self.assertIsNone(par_exact["recommended_index"])
        self.assertIsNone(par_exact["recommended_label"])
        self.assertEqual(par_exact["selection_status"], "abstained_unverified")
        self.assertTrue(par_exact["candidates"][1]["exact_evidence_match"])
        self.assertFalse(par_exact["candidates"][1]["evidence_verified"])

        # Service GEPA preserves original as recovery text without recommending when uncertain and rejects contradicted original honestly.
        gepa_unc = self.svc.gpu("gepa", text="Orders fell in April.", evidence_text="Orders fell 30% in April.", use_local_llm=False)
        self.assertTrue(gepa_unc["ok"])
        self.assertEqual(gepa_unc["status"], "preserved_original_uncertain")
        self.assertEqual(gepa_unc["best_text"], "Orders fell in April.")
        self.assertIsNone(gepa_unc["recommended_label"])

        gepa_bad = self.svc.gpu("gepa", text="Orders rose 30% in April.", evidence_text="Orders fell 30% in April.", use_local_llm=False)
        self.assertFalse(gepa_bad["ok"])
        self.assertIsNone(gepa_bad["recommended_label"])
        self.assertEqual(gepa_bad["best_text"], "Orders rose 30% in April.")

    def test_nonexact_semantic_drift_and_exact_positive_vectors(self) -> None:
        long_prefix = (
            "In the northern logistics hub during Q2 2026, automated fulfillment pipelines processed "
            "regional shipments across twelve warehouses with steady throughput and orders fell 30% in April at "
        )
        nonexact_cases = (
            ("swapped_subject_en", "East depot orders fell 30% in April.", "West depot orders fell 30% in April.", "No information.", True),
            ("swapped_subject_zh", "东站订单下降了30%。", "西站订单下降了30%。", "暂无信息。", True),
            ("changed_month_en", "Orders fell 30% in April.", "Orders fell 30% in May.", "No information.", True),
            ("dropped_condition_en", "Only for students, tickets cost $25.", "Tickets cost $25.", "No information.", True),
            ("dropped_tax_qualifier_en", "Delivery costs $9 before tax.", "Delivery costs $9.", "No information.", True),
            ("omitted_paragraph_en", "Orders fell 30% in April.\n\nRefunds doubled in May.", "Orders fell 30% in April.", "No information.", False),
            ("long_clause_tail_swap", long_prefix + "East depot.", long_prefix + "West depot.", "No information.", True),
        )
        for name, ev, nonexact, other, expect_clause_review in nonexact_cases:
            for pos, (da, db, bad_idx) in enumerate(((nonexact, other, 0), (other, nonexact, 1))):
                with self.subTest(case=name, pos=pos):
                    cmp_res = self.svc.editorial("compare", draft_a=da, draft_b=db, evidence_text=ev)
                    self.assertEqual(cmp_res["winner"], "tie")
                    self.assertFalse(cmp_res["draft_a"]["evidence_verified"])
                    self.assertFalse(cmp_res["draft_b"]["evidence_verified"])

                    sc_a = {"clarity": 100.0, "brevity": 100.0} if bad_idx == 0 else {"clarity": 1.0, "brevity": 1.0}
                    sc_b = {"clarity": 1.0, "brevity": 1.0} if bad_idx == 0 else {"clarity": 100.0, "brevity": 100.0}
                    par_res = self.svc.gpu(
                        "pareto",
                        candidates=[{"label": "A", "text": da, "scores": sc_a}, {"label": "B", "text": db, "scores": sc_b}],
                        evidence_text=ev,
                    )
                    self.assertIsNone(par_res["recommended_index"])
                    self.assertIsNone(par_res["recommended_label"])
                    bad_cand = par_res["candidates"][bad_idx]
                    self.assertFalse(bad_cand["evidence_verified"])
                    self.assertFalse(bad_cand["exact_evidence_match"])
                    if expect_clause_review:
                        self.assertTrue(bad_cand["claims"][0]["needs_semantic_review"])
                        self.assertIn("deterministic", bad_cand["claims"][0]["reason"].lower())

        # Exact intact evidence wins in both positions (ignoring CRLF / surrounding whitespace),
        # while a non-exact competitor with higher caller scores still cannot be auto-recommended.
        exact_cases = (
            ("exact_en_positive", "East depot orders fell 30% in April.", "  East depot orders fell 30% in April.\r\n", "No information.", "West depot orders fell 30% in April."),
            ("exact_zh_positive", "东站订单下降了30%。", " 东站订单下降了30%。\r\n", "暂无信息。", "西站订单下降了30%。"),
        )
        for name, ev, exact, abstained, nonexact in exact_cases:
            for pos, (da, db, want) in enumerate(((exact, abstained, "A"), (abstained, exact, "B"))):
                with self.subTest(case=name, pos=pos):
                    cmp_pos = self.svc.editorial("compare", draft_a=da, draft_b=db, evidence_text=ev)
                    self.assertEqual(cmp_pos["winner"], want)
                    self.assertTrue(cmp_pos["draft_a" if want == "A" else "draft_b"]["evidence_verified"])
                    par_pos = self.svc.gpu(
                        "pareto",
                        candidates=[{"label": "A", "text": da}, {"label": "B", "text": db}],
                        evidence_text=ev,
                    )
                    self.assertEqual(par_pos["recommended_label"], want)
                    self.assertEqual(par_pos["recommended_index"], 0 if want == "A" else 1)

            for pos, (c0, c1) in enumerate((
                ({"label": "exact", "text": exact, "scores": {"clarity": 10.0, "brevity": 10.0}}, {"label": "nonexact", "text": nonexact, "scores": {"clarity": 100.0, "brevity": 100.0}}),
                ({"label": "nonexact", "text": nonexact, "scores": {"clarity": 100.0, "brevity": 100.0}}, {"label": "exact", "text": exact, "scores": {"clarity": 10.0, "brevity": 10.0}}),
            )):
                with self.subTest(case=f"{name}_strong_nonexact_scores", pos=pos):
                    par_dom = self.svc.gpu("pareto", candidates=[c0, c1], evidence_text=ev)
                    self.assertIsNone(par_dom["recommended_index"])
                    self.assertIsNone(par_dom["recommended_label"])
                    cmp_tie = self.svc.editorial("compare", draft_a=c0["text"], draft_b=c1["text"], evidence_text=ev)
                    self.assertEqual(cmp_tie["winner"], "tie")

    def test_verify_advisory_inconsistency_abstained_and_score_sanitization(self) -> None:
        # Legitimate unit conversion and ratio math still pass verify_claims with advisory review flag.
        rep_unit = verify_claims("Latency stayed at 1s.", "Latency stayed at 1000ms.")
        self.assertTrue(rep_unit["passed"])
        self.assertTrue(rep_unit["needs_semantic_review"])
        self.assertEqual(rep_unit["claims"][0]["verdict"], "SUPPORTED")
        self.assertTrue(rep_unit["claims"][0]["needs_semantic_review"])

        rep_math = verify_claims("Caching gave an 8x speedup.", "Caching cut latency from 120ms to 15ms.")
        self.assertTrue(rep_math["passed"])
        self.assertTrue(rep_math["needs_semantic_review"])
        self.assertEqual(rep_math["claims"][0]["verdict"], "SUPPORTED")

        # supported + abstained is never fully verified or auto-endorsed.
        ev = "Orders fell 30% in April."
        mixed = "Orders fell 30% in April. Everyone felt great about it."
        cmp_mix = self.svc.editorial("compare", draft_a=mixed, draft_b="No information.", evidence_text=ev)
        self.assertEqual(cmp_mix["winner"], "tie")
        self.assertFalse(cmp_mix["draft_a"]["evidence_verified"])
        self.assertEqual(cmp_mix["draft_a"]["evidence_status"], "supported_with_abstained")

        # Inconsistent verifier counts/claims/passed fail closed.
        bad_reps = (
            {"ok": True, "passed": True, "counts": {"SUPPORTED": 1}, "claims": []},
            {"ok": True, "passed": True, "counts": {"SUPPORTED": 1}, "claims": [{"verdict": "CONTRADICTED", "line": 1, "reason": "bad"}]},
            {"ok": True, "passed": False, "counts": {"SUPPORTED": 1}, "claims": [{"verdict": "SUPPORTED", "line": 1}]},
        )
        for rep in bad_reps:
            diag = evaluate_draft_evidence(ev, evidence_text=ev, verify_fn=lambda _d, _e, r=rep: r)
            self.assertFalse(diag["verified"])
            self.assertFalse(diag["eligible"])
            self.assertEqual(diag["status"], "verifier_inconsistent")

        # Nonfinite and oversized scores are filtered safely without OverflowError.
        par_safe = self.svc.gpu(
            "pareto",
            candidates=[
                {"label": "A", "text": ev, "scores": {"clarity": float("nan"), "huge": 10**400, "brevity": 90.0}},
                {"label": "B", "text": "April orders fell 30%.", "scores": {"clarity": float("inf"), "huge": -10**400, "brevity": 70.0}},
            ],
            evidence_text=ev,
        )
        self.assertTrue(par_safe["pareto_applied"])
        self.assertEqual(par_safe["pareto_axes"], ["brevity"])
        self.assertEqual(par_safe["recommended_label"], "A")
        self.assertEqual(par_safe["candidates"][0]["scores"], {"brevity": 90.0})
        self.assertEqual(par_safe["candidates"][1]["scores"], {"brevity": 70.0})

    def test_inline_code_prefix_never_masked_without_validated_source(self) -> None:
        ev = "Orders fell 30% in April."
        prefixed = "`False:` Orders fell 30% in April."
        neg_prefixed = "`not` Orders fell 30% in April."

        # Direct no-callback evaluation requires unmasked exact text by default.
        direct_diag = evaluate_draft_evidence(prefixed, evidence_text=ev)
        self.assertFalse(direct_diag["exact_evidence_match"])
        self.assertFalse(direct_diag["exact_unmasked_match"])
        self.assertFalse(direct_diag["verified"])
        self.assertFalse(direct_diag["eligible"])

        # Service compare & pareto without source_text must never mask newly introduced inline code.
        cmp_pref = self.svc.editorial("compare", draft_a=prefixed, draft_b="No information.", evidence_text=ev)
        self.assertEqual(cmp_pref["winner"], "tie")
        self.assertFalse(cmp_pref["draft_a"]["evidence_verified"])
        self.assertFalse(cmp_pref["draft_a"]["evidence"]["exact_evidence_match"])

        par_pref = self.svc.gpu(
            "pareto",
            candidates=[{"label": "prefixed", "text": prefixed}, {"label": "other", "text": "No information."}],
            evidence_text=ev,
        )
        self.assertIsNone(par_pref["recommended_index"])
        self.assertIsNone(par_pref["recommended_label"])
        self.assertFalse(par_pref["candidates"][0]["evidence_verified"])
        self.assertFalse(par_pref["candidates"][0]["exact_evidence_match"])

        # Never mask newly introduced contradicting protected spans to establish support.
        cmp_neg = self.svc.editorial("compare", draft_a=neg_prefixed, draft_b=ev, evidence_text=ev)
        self.assertEqual(cmp_neg["winner"], "B")
        self.assertEqual(cmp_neg["draft_a"]["evidence_status"], "contradicted")

        # Opposite source_text with protected spans: any changed source revision requires human review;
        # opposite source itself fails evidence, broken draft fails invariants, newly injected code fails both.
        opp_src = "---\ntitle: April\nversion: 2\n---\nOrders rose 30% in April.\n\n$E = mc^2$\n\n```python\nx = 999\n```\n"
        fixed_src = opp_src.replace("Orders rose 30% in April.", ev)
        injected_src = opp_src.replace("Orders rose 30% in April.", prefixed)

        cmp_opp = self.svc.editorial("compare", draft_a=opp_src, draft_b=fixed_src, evidence_text=ev, source_text=opp_src)
        self.assertEqual(cmp_opp["winner"], "tie")
        self.assertEqual(cmp_opp["draft_a"]["evidence_status"], "contradicted")
        self.assertTrue(cmp_opp["draft_b"]["invariants_preserved"])
        self.assertTrue(cmp_opp["draft_b"]["evidence"]["exact_evidence_match"])
        self.assertEqual(cmp_opp["draft_b"]["evidence_status"], "source_revision_requires_review")
        self.assertFalse(cmp_opp["draft_b"]["evidence_verified"])
        self.assertFalse(cmp_opp["draft_b"]["eligible"])

        par_opp = self.svc.gpu(
            "pareto",
            candidates=[
                {"label": "opp_src", "text": opp_src},
                {"label": "broken", "text": ev},
                {"label": "injected", "text": injected_src},
                {"label": "fixed", "text": fixed_src},
            ],
            evidence_text=ev,
            source_text=opp_src,
        )
        self.assertIsNone(par_opp["recommended_index"])
        self.assertIsNone(par_opp["recommended_label"])
        self.assertEqual(par_opp["selection_status"], "abstained_semantic_review_required")
        self.assertEqual(par_opp["pareto_frontier_indices"], [3])
        self.assertEqual(par_opp["candidates"][0]["evidence_status"], "contradicted")
        self.assertFalse(par_opp["candidates"][1]["invariants_preserved"])
        self.assertFalse(par_opp["candidates"][2]["invariants_preserved"])
        self.assertFalse(par_opp["candidates"][2]["evidence_verified"])
        self.assertTrue(par_opp["candidates"][3]["invariants_preserved"])
        self.assertTrue(par_opp["candidates"][3]["exact_evidence_match"])
        self.assertEqual(par_opp["candidates"][3]["evidence_status"], "source_revision_requires_review")
        self.assertFalse(par_opp["candidates"][3]["evidence_verified"])

    def test_gepa_hard_failed_original_never_endorsed_with_ambiguous_rewrite(self) -> None:
        ev = "East depot orders fell 30% in April."
        orig = "East depot orders rose 30% in April."
        ambig = "West depot orders fell 30% in April."

        with mock.patch("writehub.stages.craft.evolve_rewrite.call_local_llm", return_value={"ok": True, "content": ambig}):
            res = self.svc.gpu("gepa", text=orig, evidence_text=ev, rounds=1, use_local_llm=True)
        self.assertFalse(res["ok"])
        self.assertIsNone(res["recommended_label"])
        self.assertEqual(res["best_text"], orig)
        self.assertFalse(res["pareto"]["all_candidates_failed_gate"])
        self.assertTrue(res["pareto"]["candidates"][0]["hard_failed"])
        self.assertFalse(res["pareto"]["candidates"][1]["hard_failed"])

        # Honest non-failed original is still preserved as recovery text without service recommendation when rewrite is uncertain.
        non_failed_orig = "East depot orders fell in April."
        with mock.patch("writehub.stages.craft.evolve_rewrite.call_local_llm", return_value={"ok": True, "content": ambig}):
            pres = self.svc.gpu("gepa", text=non_failed_orig, evidence_text=ev, rounds=1, use_local_llm=True)
        self.assertTrue(pres["ok"])
        self.assertEqual(pres["status"], "preserved_original_uncertain")
        self.assertIsNone(pres["recommended_label"])
        self.assertEqual(pres["best_text"], non_failed_orig)

    def test_direct_pareto_no_verifier_abstains_except_legacy_scored_numeric_diagnostic(self) -> None:
        # Unverified non-numeric prose (e.g. 'No information.') must abstain even if exact and scored.
        par_no_info = pareto_rank_candidates(
            [
                {"label": "A", "text": "No information.", "scores": {"fact_preservation": 100.0, "clarity": 95.0}},
                {"label": "B", "text": "Orders fell 30%.", "scores": {"fact_preservation": 10.0, "clarity": 50.0}},
            ],
            evidence_text="No information.",
        )
        self.assertIsNone(par_no_info["recommended_index"])
        self.assertIsNone(par_no_info["recommended_label"])
        self.assertEqual(par_no_info["selection_status"], "abstained_unverified")

        # Scored without fact_preservation or single scored candidate must abstain.
        ev_num = "Measured 12ms latency and 99% uptime."
        par_no_fp = pareto_rank_candidates(
            [
                {"label": "bad", "text": "Measured 999ms latency.", "scores": {"clarity": 10.0}},
                {"label": "good", "text": ev_num, "scores": {"clarity": 95.0}},
            ],
            evidence_text=ev_num,
        )
        self.assertIsNone(par_no_fp["recommended_label"])

        par_single = pareto_rank_candidates(
            [{"label": "only", "text": ev_num, "scores": {"fact_preservation": 100.0}}],
            evidence_text=ev_num,
        )
        self.assertIsNone(par_single["recommended_label"])

        # Legacy scored numeric diagnostic retains recommendation but stays clearly labeled unverified.
        par_legacy = pareto_rank_candidates(
            [
                {"label": "bad_fact", "text": "Measured 999ms latency.", "scores": {"fact_preservation": 40.0, "rule_cleanliness": 100.0}},
                {"label": "good_fact", "text": ev_num, "scores": {"fact_preservation": 100.0, "rule_cleanliness": 95.0}},
            ],
            evidence_text=ev_num,
        )
        self.assertEqual(par_legacy["recommended_label"], "good_fact")
        self.assertEqual(par_legacy["selection_status"], "unverified_scored_numeric_diagnostic")
        self.assertFalse(par_legacy["candidates"][1]["evidence_verified"])
        self.assertIn("unverified", par_legacy["candidates"][1]["evidence_status"])

        # Service path always uses verifier and never recommends unverified 'No information.'.
        svc_no_info = self.svc.gpu(
            "pareto",
            candidates=[
                {"label": "A", "text": "No information.", "scores": {"fact_preservation": 100.0}},
                {"label": "B", "text": "Orders fell 30%.", "scores": {"fact_preservation": 10.0}},
            ],
            evidence_text="No information.",
        )
        self.assertIsNone(svc_no_info["recommended_label"])
        self.assertFalse(svc_no_info["candidates"][0]["evidence_verified"])

    def test_cli_and_mcp_source_text_forwarding(self) -> None:
        ev = "Orders fell 30% in April."
        opp_src = "---\ntitle: April\nversion: 2\n---\nOrders rose 30% in April.\n\n$E = mc^2$\n\n```python\nx = 999\n```\n"
        fixed_src = opp_src.replace("Orders rose 30% in April.", ev)
        prefixed = "`False:` Orders fell 30% in April."

        def _run_cli(argv: list[str]) -> tuple[int, dict]:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_main(argv)
            return rc, json.loads(buf.getvalue())

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src_f = root / "source.md"
            fixed_f = root / "fixed.md"
            broken_f = root / "broken.md"
            cands_f = root / "cands.json"
            src_f.write_text(opp_src, encoding="utf-8")
            fixed_f.write_text(fixed_src, encoding="utf-8")
            broken_f.write_text(ev, encoding="utf-8")
            cands_f.write_text(
                json.dumps([{"label": "broken", "text": ev}, {"label": "fixed", "text": fixed_src}]),
                encoding="utf-8",
            )

            # CLI editorial compare forwards --source-text (changed source requires review, no auto-endorsement).
            rc_cmp, out_cmp = _run_cli([
                "editorial", "compare",
                "--file", str(broken_f),
                "--draft-b", str(fixed_f),
                "--evidence", ev,
                "--source-text", str(src_f),
            ])
            self.assertEqual(rc_cmp, 0)
            self.assertEqual(out_cmp["winner"], "tie")
            self.assertFalse(out_cmp["draft_a"]["invariants_preserved"])
            self.assertTrue(out_cmp["draft_b"]["invariants_preserved"])
            self.assertTrue(out_cmp["draft_b"]["evidence"]["exact_evidence_match"])
            self.assertEqual(out_cmp["draft_b"]["evidence_status"], "source_revision_requires_review")
            self.assertFalse(out_cmp["draft_b"]["evidence_verified"])
            self.assertFalse(out_cmp["draft_b"]["eligible"])

            # CLI gpu pareto forwards explicit --source-text (changed source requires review).
            rc_par, out_par = _run_cli([
                "gpu", "pareto",
                "--candidates", str(cands_f),
                "--evidence", ev,
                "--source-text", str(src_f),
            ])
            self.assertEqual(rc_par, 0)
            self.assertIsNone(out_par["recommended_index"])
            self.assertIsNone(out_par["recommended_label"])
            self.assertEqual(out_par["selection_status"], "abstained_semantic_review_required")
            self.assertFalse(out_par["candidates"][0]["invariants_preserved"])
            self.assertTrue(out_par["candidates"][1]["invariants_preserved"])
            self.assertTrue(out_par["candidates"][1]["exact_evidence_match"])
            self.assertEqual(out_par["candidates"][1]["evidence_status"], "source_revision_requires_review")
            self.assertFalse(out_par["candidates"][1]["evidence_verified"])

            # CLI gpu pareto with --candidates + --file or --text uses supplied text as source_text by default.
            rc_def, out_def = _run_cli([
                "gpu", "pareto",
                "--candidates", str(cands_f),
                "--file", str(src_f),
                "--evidence", ev,
            ])
            self.assertEqual(rc_def, 0)
            self.assertIsNone(out_def["recommended_index"])
            self.assertIsNone(out_def["recommended_label"])
            self.assertFalse(out_def["candidates"][0]["invariants_preserved"])
            self.assertTrue(out_def["candidates"][1]["invariants_preserved"])
            self.assertTrue(out_def["candidates"][1]["exact_evidence_match"])
            self.assertEqual(out_def["candidates"][1]["evidence_status"], "source_revision_requires_review")
            self.assertFalse(out_def["candidates"][1]["evidence_verified"])

            rc_txt, out_txt = _run_cli([
                "gpu", "pareto",
                "--candidates", json.dumps([{"label": "prefixed", "text": prefixed}, {"label": "exact", "text": ev}]),
                "--text", "Orders rose 30% in April.",
                "--evidence", ev,
            ])
            self.assertEqual(rc_txt, 0)
            self.assertIsNone(out_txt["recommended_index"])
            self.assertIsNone(out_txt["recommended_label"])
            self.assertFalse(out_txt["candidates"][0]["invariants_preserved"])
            self.assertTrue(out_txt["candidates"][1]["invariants_preserved"])
            self.assertTrue(out_txt["candidates"][1]["exact_evidence_match"])
            self.assertEqual(out_txt["candidates"][1]["evidence_status"], "source_revision_requires_review")
            self.assertFalse(out_txt["candidates"][1]["evidence_verified"])

            # CLI positive checks: unmodified source matching evidence auto-verifies across compare and pareto.
            rc_cmp_ok, out_cmp_ok = _run_cli([
                "editorial", "compare",
                "--file", str(broken_f),
                "--draft-b", str(fixed_f),
                "--evidence", ev,
                "--source-text", str(fixed_f),
            ])
            self.assertEqual(rc_cmp_ok, 0)
            self.assertEqual(out_cmp_ok["winner"], "B")
            self.assertFalse(out_cmp_ok["draft_a"]["invariants_preserved"])
            self.assertTrue(out_cmp_ok["draft_b"]["invariants_preserved"])
            self.assertTrue(out_cmp_ok["draft_b"]["evidence_verified"])
            self.assertEqual(out_cmp_ok["draft_b"]["evidence_status"], "supported")

            rc_par_ok, out_par_ok = _run_cli([
                "gpu", "pareto",
                "--candidates", str(cands_f),
                "--evidence", ev,
                "--source-text", str(fixed_f),
            ])
            self.assertEqual(rc_par_ok, 0)
            self.assertEqual(out_par_ok["recommended_label"], "fixed")
            self.assertTrue(out_par_ok["candidates"][1]["evidence_verified"])

            rc_def_ok, out_def_ok = _run_cli([
                "gpu", "pareto",
                "--candidates", str(cands_f),
                "--file", str(fixed_f),
                "--evidence", ev,
            ])
            self.assertEqual(rc_def_ok, 0)
            self.assertEqual(out_def_ok["recommended_label"], "fixed")
            self.assertTrue(out_def_ok["candidates"][1]["evidence_verified"])

            rc_txt_ok, out_txt_ok = _run_cli([
                "gpu", "pareto",
                "--candidates", json.dumps([{"label": "prefixed", "text": prefixed}, {"label": "exact", "text": ev}]),
                "--text", ev,
                "--evidence", ev,
            ])
            self.assertEqual(rc_txt_ok, 0)
            self.assertEqual(out_txt_ok["recommended_label"], "exact")
            self.assertFalse(out_txt_ok["candidates"][0]["invariants_preserved"])
            self.assertTrue(out_txt_ok["candidates"][1]["evidence_verified"])

            # CLI gpu pareto fallback with concatenated drafts never infers source_text from drafts.
            concat_f = root / "concat.md"
            concat_f.write_text(f"{prefixed}\n---\nNo information.\n", encoding="utf-8")
            rc_cat, out_cat = _run_cli(["gpu", "pareto", "--file", str(concat_f), "--evidence", ev])
            self.assertEqual(rc_cat, 0)
            self.assertIsNone(out_cat["recommended_label"])
            self.assertFalse(out_cat["candidates"][0]["evidence_verified"])

            # MCP schemas declare source_text as string and forward inline text without reading files.
            tools = {
                t["name"]: t["inputSchema"]["properties"]
                for t in handle_jsonrpc_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]
            }
            self.assertEqual(tools["wh_editorial"]["source_text"], {"type": "string"})
            self.assertEqual(tools["wh_gpu"]["source_text"], {"type": "string"})

            mcp_cmp = handle_jsonrpc_request({
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "wh_editorial",
                    "arguments": {"action": "compare", "draft_a": ev, "draft_b": fixed_src, "evidence_text": ev, "source_text": opp_src},
                },
            }, service=self.svc)["result"]["structuredContent"]
            self.assertEqual(mcp_cmp["winner"], "tie")
            self.assertFalse(mcp_cmp["draft_a"]["invariants_preserved"])
            self.assertTrue(mcp_cmp["draft_b"]["invariants_preserved"])
            self.assertTrue(mcp_cmp["draft_b"]["evidence"]["exact_evidence_match"])
            self.assertEqual(mcp_cmp["draft_b"]["evidence_status"], "source_revision_requires_review")
            self.assertFalse(mcp_cmp["draft_b"]["evidence_verified"])

            mcp_par = handle_jsonrpc_request({
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "wh_gpu",
                    "arguments": {
                        "action": "pareto",
                        "candidates": [{"label": "broken", "text": ev}, {"label": "fixed", "text": fixed_src}],
                        "evidence_text": ev,
                        "source_text": opp_src,
                    },
                },
            }, service=self.svc)["result"]["structuredContent"]
            self.assertIsNone(mcp_par["recommended_index"])
            self.assertIsNone(mcp_par["recommended_label"])
            self.assertFalse(mcp_par["candidates"][0]["invariants_preserved"])
            self.assertTrue(mcp_par["candidates"][1]["invariants_preserved"])
            self.assertTrue(mcp_par["candidates"][1]["exact_evidence_match"])
            self.assertEqual(mcp_par["candidates"][1]["evidence_status"], "source_revision_requires_review")
            self.assertFalse(mcp_par["candidates"][1]["evidence_verified"])

            # MCP positive checks: unmodified source (including CRLF normalization) auto-verifies.
            mcp_cmp_ok = handle_jsonrpc_request({
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "wh_editorial",
                    "arguments": {
                        "action": "compare",
                        "draft_a": ev,
                        "draft_b": fixed_src.replace("\n", "\r\n"),
                        "evidence_text": ev,
                        "source_text": fixed_src,
                    },
                },
            }, service=self.svc)["result"]["structuredContent"]
            self.assertEqual(mcp_cmp_ok["winner"], "B")
            self.assertTrue(mcp_cmp_ok["draft_b"]["invariants_preserved"])
            self.assertTrue(mcp_cmp_ok["draft_b"]["evidence_verified"])

            mcp_par_ok = handle_jsonrpc_request({
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "wh_gpu",
                    "arguments": {
                        "action": "pareto",
                        "candidates": [{"label": "broken", "text": ev}, {"label": "fixed", "text": fixed_src}],
                        "evidence_text": ev,
                        "source_text": fixed_src,
                    },
                },
            }, service=self.svc)["result"]["structuredContent"]
            self.assertEqual(mcp_par_ok["recommended_label"], "fixed")
            self.assertTrue(mcp_par_ok["candidates"][1]["evidence_verified"])

            # Passing a local file path as MCP source_text must never read disk content.
            mcp_no_read = handle_jsonrpc_request({
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "wh_editorial",
                    "arguments": {"action": "compare", "draft_a": ev, "draft_b": fixed_src, "evidence_text": ev, "source_text": str(src_f)},
                },
            }, service=self.svc)["result"]["structuredContent"]
            self.assertTrue(mcp_no_read["draft_a"]["invariants_preserved"])
            self.assertFalse(mcp_no_read["draft_b"]["invariants_preserved"])

    def test_span_relative_placement_and_inline_code_qualifier_never_masked(self) -> None:
        ev = "Orders fell 30% in April."
        src_inline_code = "Orders rose 30% in April.\n\n`False:`"
        src_blocks = "---\ntitle: April\nversion: 2\n---\nOrders rose 30% in April.\n\n$E = mc^2$\n\n```python\nx = 999\n```\n"
        fixed_blocks = src_blocks.replace("Orders rose 30% in April.", ev)
        reordered_blocks = "---\ntitle: April\nversion: 2\n---\n$E = mc^2$\n\nOrders fell 30% in April.\n\n```python\nx = 999\n```\n"

        rejected_cases = (
            ("inline_code_moved_before_same_line", src_inline_code, "`False:` Orders fell 30% in April.", False),
            ("inline_code_moved_before_own_line", src_inline_code, "`False:`\n\nOrders fell 30% in April.", False),
            ("inline_code_merged_after_same_line", src_inline_code, "Orders fell 30% in April. `False:`", False),
            ("inline_code_unmoved_never_masked", src_inline_code, "Orders fell 30% in April.\n\n`False:`", True),
            ("standalone_math_moved_before_prose", src_blocks, reordered_blocks, False),
        )
        for name, src, cand, want_inv_ok in rejected_cases:
            with self.subTest(case=name):
                cmp_res = self.svc.editorial("compare", draft_a=cand, draft_b="No information.", evidence_text=ev, source_text=src)
                self.assertEqual(cmp_res["winner"], "tie")
                self.assertEqual(cmp_res["draft_a"]["invariants_preserved"], want_inv_ok)
                self.assertFalse(cmp_res["draft_a"]["evidence_verified"])
                self.assertFalse(cmp_res["draft_a"]["eligible"])

                par_res = self.svc.gpu(
                    "pareto",
                    candidates=[{"label": "cand", "text": cand}, {"label": "other", "text": "No information."}],
                    evidence_text=ev,
                    source_text=src,
                )
                self.assertIsNone(par_res["recommended_index"])
                self.assertIsNone(par_res["recommended_label"])
                self.assertEqual(par_res["candidates"][0]["invariants_preserved"], want_inv_ok)
                self.assertFalse(par_res["candidates"][0]["evidence_verified"])

        # Changed source with trailing standalone math and fenced code requires human review.
        cmp_rev = self.svc.editorial("compare", draft_a=src_blocks, draft_b=fixed_blocks, evidence_text=ev, source_text=src_blocks)
        self.assertEqual(cmp_rev["winner"], "tie")
        self.assertEqual(cmp_rev["draft_a"]["evidence_status"], "contradicted")
        self.assertTrue(cmp_rev["draft_b"]["invariants_preserved"])
        self.assertTrue(cmp_rev["draft_b"]["evidence"]["exact_evidence_match"])
        self.assertEqual(cmp_rev["draft_b"]["evidence_status"], "source_revision_requires_review")
        self.assertFalse(cmp_rev["draft_b"]["evidence_verified"])

        # Unmodified source with trailing standalone math and fenced code still auto-verifies.
        cmp_pos = self.svc.editorial("compare", draft_a=src_blocks, draft_b=fixed_blocks, evidence_text=ev, source_text=fixed_blocks)
        self.assertEqual(cmp_pos["winner"], "B")
        self.assertEqual(cmp_pos["draft_a"]["evidence_status"], "contradicted")
        self.assertTrue(cmp_pos["draft_b"]["invariants_preserved"])
        self.assertTrue(cmp_pos["draft_b"]["evidence_verified"])

    def test_gepa_abstention_service_never_recommends_unverified_original(self) -> None:
        uncertain_cases = (
            ("negated_needs_review", "Orders did not fall 30% in April.", "Orders fell 30% in April."),
            ("scope_changed", "West depot orders fell 30% in April.", "East depot orders fell 30% in April."),
            ("abstained_unverified", "Orders fell in April.", "Orders fell 30% in April."),
        )
        for name, orig, ev in uncertain_cases:
            with self.subTest(case=name):
                res = self.svc.gpu("gepa", text=orig, evidence_text=ev, use_local_llm=False)
                self.assertTrue(res["ok"])
                self.assertEqual(res["status"], "preserved_original_uncertain")
                self.assertIsNone(res["recommended_label"])
                self.assertEqual(res["best_text"], orig)
                if name == "negated_needs_review":
                    self.assertTrue(res["pareto"]["candidates"][0]["claims"][0]["needs_semantic_review"])

        # Verified original still receives an explicit service selection.
        ver = self.svc.gpu("gepa", text="Orders fell 30% in April.", evidence_text="Orders fell 30% in April.", use_local_llm=False)
        self.assertTrue(ver["ok"])
        self.assertEqual(ver["status"], "selected")
        self.assertEqual(ver["recommended_label"], "orig")
        self.assertEqual(ver["best_text"], "Orders fell 30% in April.")

        # Direct no-callback legacy preservation retains 'orig' label.
        legacy_draft = "实测延迟为12ms，满足 $E = mc^2$。"
        with mock.patch("writehub.stages.craft.evolve_rewrite.call_local_llm", return_value={"ok": True, "content": "实测延迟为99ms。"}):
            legacy = run_gepa_evolution(legacy_draft, evidence_text="实测延迟为12ms。", use_local_llm=True, rounds=1)
        self.assertTrue(legacy["ok"])
        self.assertEqual(legacy["best_text"], legacy_draft)
        self.assertEqual(legacy["recommended_label"], "orig")

    def test_compare_gates_blocking_domain_lint(self) -> None:
        # Exact evidence match with blocking medical_clinical lint must not win or appear eligible.
        blocked = "We offer 100% cure guaranteed."
        for pos, (da, db, bad_key) in enumerate(((blocked, "No information.", "draft_a"), ("No information.", blocked, "draft_b"))):
            with self.subTest(case="medical_blocking_never_wins", pos=pos):
                cmp_res = self.svc.editorial(
                    "compare",
                    draft_a=da,
                    draft_b=db,
                    evidence_text=blocked,
                    domain_id="medical_clinical",
                )
                self.assertEqual(cmp_res["winner"], "tie")
                self.assertFalse(cmp_res[bad_key]["eligible"])
                self.assertGreaterEqual(cmp_res[bad_key]["blocking_count"], 1)
                self.assertTrue(any(r.startswith("lint_blocking:") for r in cmp_res[bad_key]["disqualifying_reasons"]))

        par_res = self.svc.gpu(
            "pareto",
            candidates=[{"label": "A", "text": blocked}, {"label": "B", "text": "No information."}],
            evidence_text=blocked,
            domain_id="medical_clinical",
        )
        self.assertIsNone(par_res["recommended_label"])
        self.assertGreaterEqual(par_res["candidates"][0]["blocking_count"], 1)

        # Clean verified draft wins over lint-blocked evidence-eligible competitor in both positions.
        clean_ev = "Administer 0.5 mg daily."
        blocked_qd = "Administer 0.5 mg daily, qd."
        for pos, (da, db, want) in enumerate(((blocked_qd, clean_ev, "B"), (clean_ev, blocked_qd, "A"))):
            with self.subTest(case="clean_beats_lint_blocked", pos=pos):
                cmp_win = self.svc.editorial(
                    "compare",
                    draft_a=da,
                    draft_b=db,
                    evidence_text=clean_ev,
                    domain_id="medical_clinical",
                )
                self.assertEqual(cmp_win["winner"], want)
                bad_key = "draft_a" if want == "B" else "draft_b"
                self.assertFalse(cmp_win[bad_key]["eligible"])
                self.assertGreaterEqual(cmp_win[bad_key]["blocking_count"], 1)

    def test_pareto_detects_non_triangle_pairwise_cycle_and_abstains(self) -> None:
        ev = "Orders fell 30% in April."
        axes_orders = ("EABCD", "EBCDA", "ECDAB", "EDABC")
        candidates = [
            {
                "label": lbl,
                "text": ev,
                "scores": {f"axis_{i}": float(len(order) - order.index(lbl)) for i, order in enumerate(axes_orders, 1)},
            }
            for lbl in ("A", "B", "C", "D", "E")
        ]
        res = self.svc.gpu("pareto", candidates=candidates, evidence_text=ev)
        self.assertTrue(res["pareto_applied"])
        self.assertTrue(res["pairwise_cycle_detected"])
        self.assertEqual(res["selection_status"], "abstained_pairwise_cycle")
        self.assertIsNone(res["recommended_index"])
        self.assertIsNone(res["recommended_label"])
        self.assertEqual(res["pareto_frontier_indices"], [4])
        self.assertTrue(all(c["evidence_verified"] and c["gate_passed"] for c in res["candidates"]))

    def test_markdown_indentation_qualifier_deletion_and_moved_html_pre_regressions(self) -> None:
        ev = "Orders fell 30% in April."
        qual_src = "Orders fell 30% in April, but only in the pilot."
        html_src = "Intro note.\n\nOrders fell 30% in April.\n\n<pre>False:</pre>\n\nClosing note."
        html_moved = "Intro note.\n\n<pre>False:</pre>\n\nOrders fell 30% in April.\n\nClosing note."

        # Ordinary single-line prose with 1-3 leading ASCII spaces still matches exact evidence.
        for name, padded in (
            ("one_space_prose", " Orders fell 30% in April."),
            ("three_space_prose", "\n   Orders fell 30% in April.\r\n"),
        ):
            with self.subTest(case=name):
                cmp_ok = self.svc.editorial("compare", draft_a=padded, draft_b="No information.", evidence_text=ev)
                self.assertEqual(cmp_ok["winner"], "A")
                self.assertTrue(cmp_ok["draft_a"]["evidence_verified"])
                self.assertTrue(cmp_ok["draft_a"]["evidence"]["exact_evidence_match"])

                par_ok = self.svc.gpu(
                    "pareto",
                    candidates=[{"label": "A", "text": padded}, {"label": "B", "text": "No information."}],
                    evidence_text=ev,
                )
                self.assertEqual(par_ok["recommended_label"], "A")
                self.assertEqual(par_ok["recommended_index"], 0)

        # 4-space code indentation, tabs, trailing whitespace, qualifier deletion, and moved HTML <pre>
        # must never be auto-recommended in compare or Pareto.
        no_rec_cases = (
            ("four_space_code_no_source", "", "    Orders fell 30% in April.", "No information.", True, False),
            ("four_space_code_with_source", ev, "    Orders fell 30% in April.", "No information.", False, False),
            ("tab_indented_prose", "", "\tOrders fell 30% in April.", "No information.", True, False),
            ("trailing_whitespace_break", "", "Orders fell 30% in April.  ", "No information.", True, False),
            ("qualifier_deletion_vs_abstained", qual_src, ev, "No information.", True, True),
            ("qualifier_deletion_vs_original", qual_src, ev, qual_src, True, True),
            ("moved_html_pre_between_interior_paragraphs", html_src, html_moved, "No information.", False, False),
        )
        for name, src, cand, other, want_inv_ok, want_exact in no_rec_cases:
            with self.subTest(case=name):
                cmp_res = self.svc.editorial("compare", draft_a=cand, draft_b=other, evidence_text=ev, source_text=src)
                self.assertEqual(cmp_res["winner"], "tie")
                self.assertEqual(cmp_res["draft_a"]["invariants_preserved"], want_inv_ok)
                self.assertEqual(cmp_res["draft_a"]["evidence"]["exact_evidence_match"], want_exact)
                self.assertFalse(cmp_res["draft_a"]["evidence_verified"])
                self.assertFalse(cmp_res["draft_a"]["eligible"])
                if name == "moved_html_pre_between_interior_paragraphs":
                    self.assertIn("protected_span_placement_modified", cmp_res["draft_a"]["invariant_issues"])

                par_res = self.svc.gpu(
                    "pareto",
                    candidates=[{"label": "cand", "text": cand}, {"label": "other", "text": other}],
                    evidence_text=ev,
                    source_text=src,
                )
                self.assertIsNone(par_res["recommended_index"])
                self.assertIsNone(par_res["recommended_label"])
                self.assertEqual(par_res["candidates"][0]["invariants_preserved"], want_inv_ok)
                self.assertEqual(par_res["candidates"][0]["exact_evidence_match"], want_exact)
                self.assertFalse(par_res["candidates"][0]["evidence_verified"])

        # GEPA with mock LLM must preserve original draft when rewrite deletes a caveat/qualifier.
        with mock.patch("writehub.stages.craft.evolve_rewrite.call_local_llm", return_value={"ok": True, "content": ev}):
            gepa_res = self.svc.gpu("gepa", text=qual_src, evidence_text=ev, rounds=1, use_local_llm=True)
        self.assertTrue(gepa_res["ok"])
        self.assertEqual(gepa_res["status"], "preserved_original_uncertain")
        self.assertIsNone(gepa_res["recommended_label"])
        self.assertEqual(gepa_res["best_text"], qual_src)
        self.assertFalse(gepa_res["pareto"]["candidates"][1]["evidence_verified"])

    def test_condition_reversal_and_indented_code_stripping_regressions(self) -> None:
        # Condition/polarity reversal from explicit source must never auto-endorse across compare, Pareto, or GEPA.
        src = "Latency was 12ms without caching."
        cand = "Latency was 12ms with caching."

        cmp_res = self.svc.editorial("compare", draft_a=src, draft_b=cand, evidence_text=cand, source_text=src)
        self.assertEqual(cmp_res["winner"], "tie")
        self.assertEqual(cmp_res["draft_a"]["evidence_status"], "contradicted")
        self.assertTrue(cmp_res["draft_b"]["invariants_preserved"])
        self.assertTrue(cmp_res["draft_b"]["evidence"]["exact_evidence_match"])
        self.assertEqual(cmp_res["draft_b"]["evidence_status"], "source_revision_requires_review")
        self.assertFalse(cmp_res["draft_b"]["evidence_verified"])
        self.assertFalse(cmp_res["draft_b"]["eligible"])

        par_res = self.svc.gpu(
            "pareto",
            candidates=[{"label": "orig", "text": src}, {"label": "flipped", "text": cand}],
            evidence_text=cand,
            source_text=src,
        )
        self.assertIsNone(par_res["recommended_index"])
        self.assertIsNone(par_res["recommended_label"])
        self.assertEqual(par_res["selection_status"], "abstained_semantic_review_required")
        self.assertEqual(par_res["pareto_frontier_indices"], [1])
        self.assertEqual(par_res["candidates"][0]["evidence_status"], "contradicted")
        self.assertTrue(par_res["candidates"][1]["invariants_preserved"])
        self.assertTrue(par_res["candidates"][1]["exact_evidence_match"])
        self.assertEqual(par_res["candidates"][1]["evidence_status"], "source_revision_requires_review")
        self.assertFalse(par_res["candidates"][1]["evidence_verified"])

        with mock.patch("writehub.stages.craft.evolve_rewrite.call_local_llm", return_value={"ok": True, "content": cand}):
            gepa_res = self.svc.gpu("gepa", text=src, evidence_text=cand, rounds=1, use_local_llm=True)
        self.assertFalse(gepa_res["ok"])
        self.assertEqual(gepa_res["status"], "original_failed_no_verified_candidate")
        self.assertIsNone(gepa_res["recommended_label"])
        self.assertEqual(gepa_res["best_text"], src)
        self.assertEqual(len(gepa_res["pareto"]["candidates"]), 2)
        self.assertEqual(gepa_res["pareto"]["candidates"][0]["evidence_status"], "contradicted")
        self.assertEqual(gepa_res["pareto"]["candidates"][1]["text"], cand)
        self.assertTrue(gepa_res["pareto"]["candidates"][1]["invariants_preserved"])
        self.assertTrue(gepa_res["pareto"]["candidates"][1]["exact_evidence_match"])
        self.assertEqual(gepa_res["pareto"]["candidates"][1]["evidence_status"], "source_revision_requires_review")
        self.assertFalse(gepa_res["pareto"]["candidates"][1]["evidence_verified"])

        # Four-space Markdown code must stay indented and ineligible in CLI concatenated pareto and GEPA.
        ev_orders = "Orders fell 30% in April."
        indented = "    Orders fell 30% in April."

        def _run_cli(argv: list[str]) -> tuple[int, dict]:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = cli_main(argv)
            return rc, json.loads(buf.getvalue())

        with tempfile.TemporaryDirectory() as td:
            concat_f = Path(td) / "indented_concat.md"
            concat_f.write_text(f"{indented}\n---\n   \n---\nNo information.\n", encoding="utf-8")

            rc_no_src, out_no_src = _run_cli(["gpu", "pareto", "--file", str(concat_f), "--evidence", ev_orders])
            self.assertEqual(rc_no_src, 0)
            self.assertEqual(len(out_no_src["candidates"]), 2)
            self.assertIsNone(out_no_src["recommended_index"])
            self.assertIsNone(out_no_src["recommended_label"])
            self.assertEqual(out_no_src["candidates"][0]["text"], indented)
            self.assertFalse(out_no_src["candidates"][0]["exact_evidence_match"])
            self.assertFalse(out_no_src["candidates"][0]["evidence_verified"])

            rc_src, out_src = _run_cli([
                "gpu", "pareto",
                "--file", str(concat_f),
                "--evidence", ev_orders,
                "--source-text", ev_orders,
            ])
            self.assertEqual(rc_src, 0)
            self.assertEqual(len(out_src["candidates"]), 2)
            self.assertIsNone(out_src["recommended_index"])
            self.assertIsNone(out_src["recommended_label"])
            self.assertEqual(out_src["candidates"][0]["text"], indented)
            self.assertFalse(out_src["candidates"][0]["invariants_preserved"])
            self.assertFalse(out_src["candidates"][0]["gate_passed"])
            self.assertFalse(out_src["candidates"][0]["exact_evidence_match"])
            self.assertFalse(out_src["candidates"][0]["evidence_verified"])

        with mock.patch("writehub.stages.craft.evolve_rewrite.call_local_llm", return_value={"ok": True, "content": indented}):
            gepa_ind = self.svc.gpu("gepa", text="Orders fell in April.", evidence_text=ev_orders, rounds=1, use_local_llm=True)
        self.assertTrue(gepa_ind["ok"])
        self.assertEqual(gepa_ind["status"], "preserved_original_uncertain")
        self.assertIsNone(gepa_ind["recommended_label"])
        self.assertEqual(gepa_ind["best_text"], "Orders fell in April.")
        self.assertEqual(gepa_ind["pareto"]["candidates"][1]["text"], indented)
        self.assertFalse(gepa_ind["pareto"]["candidates"][1]["invariants_preserved"])
        self.assertFalse(gepa_ind["pareto"]["candidates"][1]["gate_passed"])
        self.assertFalse(gepa_ind["pareto"]["candidates"][1]["exact_evidence_match"])
        self.assertFalse(gepa_ind["pareto"]["candidates"][1]["evidence_verified"])

        with mock.patch("writehub.stages.craft.evolve_rewrite.call_local_llm", return_value={"ok": True, "content": "   \n  "}):
            gepa_ws = self.svc.gpu("gepa", text="Orders fell in April.", evidence_text=ev_orders, rounds=1, use_local_llm=True)
        self.assertEqual(gepa_ws["rounds_completed"], 0)
        self.assertEqual(len(gepa_ws["pareto"]["candidates"]), 1)

    def test_gepa_real_connector_whitespace_and_blank_original_regressions(self) -> None:
        ev = "Orders fell 30% in April."
        indented = "    Orders fell 30% in April.  \n"
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch("writehub.connectors.local_gpu.is_module_enabled", return_value=True))
            stack.enter_context(mock.patch("writehub.connectors.local_gpu.get_slot_provider", return_value="llama_server"))
            stack.enter_context(
                mock.patch("writehub.connectors.local_gpu.load_local_resources", return_value={"llama_server_url": "http://127.0.0.1:8080"})
            )
            stack.enter_context(mock.patch.dict("os.environ", {"WRITEHUB_LLAMA_SERVER_URL": ""}, clear=False))
            post_mock = stack.enter_context(
                mock.patch(
                    "writehub.connectors.local_gpu._post_loopback_json",
                    return_value={"model": "local", "choices": [{"message": {"content": indented}}]},
                )
            )

            # Default call_local_llm keeps trimmed output; preserve_whitespace retains exact nonblank text.
            trimmed_resp = call_local_llm("trim check")
            self.assertTrue(trimmed_resp["ok"])
            self.assertEqual(trimmed_resp["content"], ev)
            kept_resp = call_local_llm("keep check", preserve_whitespace=True)
            self.assertTrue(kept_resp["ok"])
            self.assertEqual(kept_resp["content"], indented)

            # Real connector GEPA with matching plain source/evidence keeps exact indentation and rejects candidate.
            post_mock.reset_mock()
            gepa_res = self.svc.gpu("gepa", text=ev, evidence_text=ev, rounds=1, use_local_llm=True)
            self.assertEqual(post_mock.call_count, 1)
            self.assertEqual(post_mock.call_args.args[0], "http://127.0.0.1:8080/v1/chat/completions")
            self.assertTrue(gepa_res["ok"])
            self.assertEqual(gepa_res["status"], "selected")
            self.assertEqual(gepa_res["recommended_label"], "orig")
            self.assertEqual(gepa_res["best_text"], ev)
            cand = gepa_res["pareto"]["candidates"][1]
            self.assertEqual(cand["text"], indented)
            self.assertFalse(cand["exact_evidence_match"])
            self.assertFalse(cand["invariants_preserved"])
            self.assertFalse(cand["gate_passed"])
            self.assertFalse(cand["evidence_verified"])

            # Whitespace-only HTTP reply remains empty/unsuccessful even when preserve_whitespace=True.
            post_mock.return_value = {"model": "local", "choices": [{"message": {"content": "   \n\t  "}}]}
            ws_resp = call_local_llm("ws check", preserve_whitespace=True)
            self.assertFalse(ws_resp["ok"])
            self.assertEqual(ws_resp["status"], "empty")
            self.assertEqual(ws_resp["content"], "")

            # Blank originals (including empty string) skip LLM calls and preserve exact original text.
            post_mock.reset_mock()
            post_mock.return_value = {"model": "local", "choices": [{"message": {"content": ev}}]}
            for blank in ("", "   \n  "):
                with self.subTest(blank=repr(blank)):
                    res = self.svc.gpu("gepa", text=blank, evidence_text=ev, rounds=2, use_local_llm=True)
                    self.assertFalse(res["ok"])
                    self.assertEqual(res["status"], "all_candidates_failed_gate")
                    self.assertEqual(res["mode"], "rank_only_no_llm")
                    self.assertEqual(res["rounds_completed"], 0)
                    self.assertIsNone(res["recommended_label"])
                    self.assertEqual(res["best_text"], blank)
                    self.assertEqual(len(res["pareto"]["candidates"]), 1)
            self.assertEqual(post_mock.call_count, 0)


if __name__ == "__main__":
    unittest.main()
