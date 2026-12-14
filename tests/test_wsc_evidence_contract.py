"""Offline regression for the versioned WebSearchCrawl -> WriteHub evidence bridge."""

import hashlib
import json
import unittest
from unittest.mock import patch

from writehub.connectors import ecosystem
from writehub.stages.intake import recon


REQUEST_URL = "https://example.com/document"
SOURCE_URL = "https://example.com/document/version-2"
MARKDOWN = "  中文原文\r\n\r\nMeasured: 14 ms.\n"


def _page(markdown=MARKDOWN):
    sha = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
    return {
        "url": SOURCE_URL, "status": 200, "engine": "http", "error": "",
        "markdown": markdown, "body_sha": sha[:16],
        "evidence": {
            "schema_version": 1, "url": SOURCE_URL, "status": 200, "engine": "http",
            "body_sha": sha[:16], "markdown_sha256": sha,
        },
    }


class TestWebSearchCrawlEvidence(unittest.TestCase):
    def _call(self, *responses, bins=("wsc",)):
        with (
            patch.object(ecosystem, "is_module_enabled", return_value=True),
            patch.object(ecosystem, "get_slot_provider", return_value="wsc"),
            patch.object(ecosystem, "_validate_public_http_url", return_value=REQUEST_URL),
            patch.object(ecosystem, "find_binary", side_effect=lambda name: name if name in bins else None),
            patch.object(ecosystem, "run_subprocess", side_effect=responses) as run,
        ):
            result = ecosystem.fetch_url_wsc(REQUEST_URL)
            return result, [c.args[0] for c in run.call_args_list]

    def test_exact_utf8_and_url_roles_are_preserved(self):
        page = _page()
        result, calls = self._call({"status": "ok", "stdout": json.dumps(page)})
        self.assertEqual(calls, [["wsc", "read", REQUEST_URL, "--json"]])
        self.assertEqual(result["url"], REQUEST_URL)
        self.assertEqual(result["text"], MARKDOWN)
        self.assertEqual(result["evidence_status"], "digest_verified")
        self.assertEqual(result["evidence"], page["evidence"])

    def test_changed_markdown_never_gets_a_verified_receipt(self):
        page = _page()
        page["markdown"] = MARKDOWN.rstrip()
        result, _ = self._call({"status": "ok", "stdout": json.dumps(page)})
        self.assertEqual(result["evidence_status"], "digest_mismatch")
        self.assertNotIn("evidence", result)

    def test_unsupported_or_inconsistent_receipts_do_not_verify(self):
        for change in [{"schema_version": 2}, {"url": REQUEST_URL}, {"body_sha": "different"}]:
            with self.subTest(change=change):
                page = _page()
                page["evidence"].update(change)
                result, _ = self._call({"status": "ok", "stdout": json.dumps(page)})
                self.assertEqual(result["evidence_status"], "invalid")
                self.assertNotIn("evidence", result)

    def test_older_json_and_explicit_markdown_only_fallback(self):
        page = _page()
        page.pop("evidence")
        older, calls = self._call({"status": "ok", "stdout": json.dumps(page)})
        self.assertTrue(older["ok"])
        self.assertEqual(older["evidence_status"], "unavailable")
        self.assertEqual(len(calls), 1)
        result, calls = self._call(
            {"status": "error", "stderr": "unrecognized arguments: --json"},
            {"status": "ok", "stdout": MARKDOWN},
        )
        self.assertEqual(calls[-1], ["wsc", "read", REQUEST_URL])
        self.assertEqual(result["text"], MARKDOWN.strip())
        self.assertEqual(result["evidence_status"], "unavailable")

    def test_live_recon_keeps_receipts_for_exemplars_without_promoting_them(self):
        payload = _page()
        result, _ = self._call({"status": "ok", "stdout": json.dumps(payload)})
        hits = {"status": "ok", "results": [{"url": REQUEST_URL}]}
        with (
            patch.object(recon, "search_web_wsc", return_value=hits),
            patch.object(recon, "fetch_url_wsc", return_value=result),
        ):
            study = recon.run_task_recon("Latency report", allow_live=True)
        self.assertEqual(study["source_role"], "exemplar")
        self.assertEqual(study["work_study"]["source_role"], "exemplar")
        self.assertEqual(study["live_captures"], [{
            "source_role": "exemplar", "requested_url": REQUEST_URL,
            "evidence_status": "digest_verified", "evidence": payload["evidence"],
        }])
        self.assertNotIn("evidence_text", study)


if __name__ == "__main__":
    unittest.main()
