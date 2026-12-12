"""Engine layer tests: fail-honest OSS registry, Harper/Vale/Typst/Marp/Wenyan/Afterwriting, Draftbox, KB & GPU/AV."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from writehub.kernel.store import WriteHubStore
from writehub.stages.intake.capture import capture_to_kb, clean_voice_dictation, parse_highlights
from writehub.stages.publish.draftbox import build_cf_html, export_feishu_tsv, prepare_draftbox
from writehub.stages.knowledge.kb import build_closed_bundle, check_docs_drift, expand_human_anchors, expand_partials, ingest_note, lint_kb, query_kb, reindex_kb
from writehub.connectors.lint_oss import run_autocorrect_fix, run_autocorrect_lint, run_english_oss_lint, run_harper_lint, run_rumdl_fix, run_rumdl_lint, run_typos_fix, run_typos_lint, run_vale_lint
from writehub.connectors.local_gpu import build_av_timeline, score_gpu_perplexity
from writehub.stages.craft.evolve_rewrite import pareto_rank_candidates
from writehub.connectors.publish_oss import compile_afterwriting, compile_marp, compile_typst, render_wenyan
from writehub.connectors.registry import find_binary, probe_engines


class TestEnginesLayer(unittest.TestCase):
    def test_offline_fail_honest_when_oss_disabled(self) -> None:
        prev = os.environ.get("WRITEHUB_DISABLE_OSS_BINS")
        os.environ["WRITEHUB_DISABLE_OSS_BINS"] = "1"
        try:
            pr = probe_engines()
            self.assertEqual(pr["ready_count"], 0)
            self.assertEqual(run_harper_lint("This is a test.")["status"], "unavailable")
            self.assertEqual(run_vale_lint("This is a test.")["status"], "unavailable")
            self.assertEqual(compile_typst("# Hello\n\nBody.")["status"], "unavailable")
            self.assertEqual(compile_marp("# Slide 1\n---\n# Slide 2")["status"], "unavailable")
            self.assertEqual(render_wenyan("# Title\n\nBody.")["engine"], "minimal-html")
            self.assertEqual(compile_afterwriting("INT. ROOM - DAY\n\nAction.")["status"], "unavailable")
            self.assertEqual(score_gpu_perplexity("Test sentence.")["status"], "unavailable")
            self.assertEqual(score_gpu_perplexity("Test", server_url="http://169.254.169.254/latest")["status"], "error")
            # Regression: dot-prefixed parent directory (like ~/.writehub/local/kb) must NOT skip notes
            with tempfile.TemporaryDirectory() as tmp:
                dot_kb = Path(tmp) / ".writehub" / "local" / "kb"
                ingest_note(dot_kb, title="Dot Test", content="Latency is 12ms.")
                self.assertEqual(len(query_kb(dot_kb, "Latency")["hits"]), 1)
                self.assertGreaterEqual(lint_kb(dot_kb)["notes_count"], 1)
        finally:
            if prev is None:
                os.environ.pop("WRITEHUB_DISABLE_OSS_BINS", None)
            else:
                os.environ["WRITEHUB_DISABLE_OSS_BINS"] = prev

    def test_live_installed_oss_engines_when_available(self) -> None:
        if os.environ.get("WRITEHUB_DISABLE_OSS_BINS") == "1":
            self.skipTest("OSS binaries disabled via WRITEHUB_DISABLE_OSS_BINS=1")
        executed = 0
        if find_binary("harper-cli"):
            executed += 1
            hr = run_harper_lint("We recieve bad grammer in prodution.")
            self.assertTrue(hr["ok"])
            self.assertGreater(hr["findings_count"], 0)
        if find_binary("vale"):
            executed += 1
            vr = run_vale_lint("In order to leverage synergy, we delve into very unique solutions.", profile_id="launch_marketing")
            self.assertTrue(vr["ok"] and vr["available"])
        if find_binary("autocorrect"):
            executed += 1
            ac = run_autocorrect_fix("我们用Rust写了WriteHub,性能提升10倍.")
            self.assertTrue(ac["ok"] and "Rust 写了" in ac["text"])
            self.assertGreaterEqual(run_autocorrect_lint("我们用Rust写了WriteHub.")["findings_count"], 1)
        if find_binary("rumdl"):
            executed += 1
            rl = run_rumdl_lint("# Title\n\n##  Extra Space")
            self.assertTrue(rl["ok"] and rl["findings_count"] >= 1)
            self.assertTrue(run_rumdl_fix("# Title\n\n##  Extra Space")["ok"])
        if find_binary("typos"):
            executed += 1
            tl = run_typos_lint("We recieve teh report.")
            self.assertTrue(tl["ok"] and tl["findings_count"] >= 2)
            tf = run_typos_fix("We recieve teh report.")
            self.assertTrue(tf["ok"] and "receive" in tf["text"])
        if find_binary("typst"):
            executed += 1
            tr = compile_typst("# 中文测试\n\n实测延迟 $12$ ms，满足 $\\partial x$ 与 $A \\cap B$。", template="zh_report")
            self.assertTrue(tr["ok"] and tr["compiled"] and tr["byte_length"] > 500)
        if find_binary("marp"):
            executed += 1
            mr = compile_marp("# Deck\n<!-- Speaker note here -->\n---\n## Slide 2", fmt="html", theme="gaia")
            self.assertTrue(mr["ok"] and mr["byte_length"] > 500)
            mn = compile_marp("# Deck\n<!-- Speaker note here -->", fmt="notes")
            self.assertTrue(mn["ok"] and "Speaker note here" in mn["html"])
        if find_binary("wenyan"):
            executed += 1
            wr = render_wenyan("# 微信测试\n\n正文段落。", theme="lapis", title="微信测试")
            self.assertTrue(wr["ok"] and wr["engine"] == "wenyan-cli")
        if find_binary("afterwriting"):
            executed += 1
            ar = compile_afterwriting("INT. OFFICE - NIGHT\n\nALICE\nReady.\n", title_page=False, page_numbers=True)
            self.assertTrue(ar["ok"] and ar["byte_length"] > 1000)
        if executed == 0:
            self.skipTest("No optional OSS binaries installed on PATH")

    def test_draftbox_and_capture_kb_lifecycle(self) -> None:
        cf = build_cf_html("<p>Hello</p>")
        self.assertIn(b"Version:0.9", cf)
        self.assertIn("A\tB", export_feishu_tsv("| A | B |\n|---|---|\n| 1 | 2 |"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dbx = prepare_draftbox("Launch Post", "# Launch\n\nShipped v7.", target="cf_pages_bundle", out_dir=root / "pages")
            self.assertTrue(dbx["human_review_required"] and dbx["auto_publish_forbidden"])
            self.assertTrue((root / "pages" / "llms.txt").is_file())
            self.assertEqual(clean_voice_dictation("嗯，那个，就是说今天上线了")["cleaned_text"], "今天上线了")
            self.assertEqual(len(parse_highlights("> 12:30 Key insight from interview")), 1)

            st = WriteHubStore(root / "wh.db")
            kb = root / "kb"
            cap = capture_to_kb("Latency dropped to 12ms with Typst.", kb, title="Perf Note", store=st)
            self.assertTrue(cap["ok"])
            ingest_note(kb, title="Other", content="Latency is 99ms and links [[missing-note]].", store=st)
            self.assertGreaterEqual(reindex_kb(kb, st)["indexed"], 2)
            q = query_kb(kb, "Typst", store=st)
            self.assertGreaterEqual(len(q["hits"]), 1)
            lkb = lint_kb(kb)
            self.assertTrue(any(i["code"] == "kb-broken-wikilink" for i in lkb["issues"]))
            (kb / "partials").mkdir(exist_ok=True)
            (kb / "partials" / "p.md").write_text("Shared block.", encoding="utf-8")
            self.assertIn("Shared block.", expand_partials("Intro {{include:partials/p.md}}", kb)["text"])
            anc = expand_human_anchors("- Typst latency\n- Unrelated unicorn fact", kb, store=st)
            self.assertEqual(anc["anchors_count"], 2)
            self.assertGreaterEqual(anc["unbacked_count"], 1)
            bnd = build_closed_bundle(kb, [cap["rel_path"]])
            self.assertEqual(bnd["sources_count"], 1)
            (root / "doc.md").write_text("See `missing/file.py` for details.\n", encoding="utf-8")
            dr = check_docs_drift(root)
            self.assertTrue(any(i["code"] == "docs-stale-path" for i in dr["issues"]))

    def test_pareto_fcp_gating_and_av_timeline(self) -> None:
        ev = "Measured 12ms latency and 99% uptime."
        cands = [
            {"label": "bad_fact", "text": "Measured 999ms latency.", "scores": {"fact_preservation": 40.0, "rule_cleanliness": 100.0, "voice_fidelity": 100.0}},
            {"label": "good_fact", "text": "Measured 12ms latency and 99% uptime.", "scores": {"fact_preservation": 100.0, "rule_cleanliness": 95.0, "voice_fidelity": 90.0}},
        ]
        pr = pareto_rank_candidates(cands, evidence_text=ev)
        self.assertEqual(pr["recommended_label"], "good_fact")
        av = build_av_timeline("# Intro\n\nWriteHub v7 runs cleanly.\n\n## Demo\n\nZero toys.", title="Demo")
        self.assertEqual(av["segments_count"], 2)
        self.assertIn("-->", av["srt"])


if __name__ == "__main__":
    unittest.main()
