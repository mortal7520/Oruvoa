"""Isolated acceptance of the Oruvoa author handoff."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from oruvoa import run


class Spine(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.book = Path(tmp.name) / "作品 A.db"
        self.root = self.call("open", title="合成测试", brief="private", domain_id="fiction_novel")["selected"]

    def call(self, op, **kw):
        return run(self.book, dict(op=op, **kw))

    def test_fork_late_reader_and_handoff(self):
        method = dict(practice="Read aloud", exception="Tables")
        def branch(word):
            return self.call("draft", revision=self.root, question="Who speaks?",
                             edit=dict(before="", after=word, decision="Try", method=method))["revision"]
        a, b = branch("One. Two."), branch("Second.")
        sample = self.call("sample", revision=a, quote="One.", question="Why?")
        self.assertEqual(self.call("sample", revision=a, quote="One.", question="Why?"), sample)
        self.assertEqual(sample, dict(ok=True, text="One.", question="Why?"))
        self.call("select", revision=b, generation=1, decision="Prefer B")
        self.call("reply", revision=a, quote="One.", reaction="Private reply", source="model")
        with self.assertRaises(ValueError):
            self.call("select", revision=a, generation=1, decision="Stale")
        current = self.call("handoff")
        self.assertEqual(set(current["tips"]), {a, b})
        self.assertEqual(current["question"], "Who speaks?")
        self.assertEqual(current["feedback"], [])
        self.assertEqual(current["readings"], [a])
        with self.assertRaises(ValueError):
            self.call("deliver", revision=a, generation=2)
        self.assertEqual(self.call("deliver", revision=b, generation=2),
                         dict(ok=True, release="local_draft_only", revision=b, title="合成测试", text="Second."))
        self.assertEqual(self.call("method", revision=b), dict(ok=True, method=method))
        # A private branch can make the round trip through a legacy book.
        legacy = self.call("export", revision=a)["private_work"]
        self.book = self.book.with_name("copy.db")
        self.call("open", work=legacy)
        self.assertEqual(self.call("export", revision=a)["private_work"], legacy)
        self.assertEqual(len(legacy["trials"]), 1)
        self.assertEqual(legacy["feedback"][0]["reaction"], "Private reply")
        legacy["feedback"][0]["extra"] = "unexpected"
        with self.assertRaises(ValueError):
            run(self.book.with_name("other.db"), dict(op="open", work=legacy))
        self.call("select", revision=self.root, generation=1, decision="Start again")
        self.assertEqual(self.call("handoff")["current"]["text"], "")

    def test_method_projection(self):
        for bad in ({"ok": False}, {"ok": True}, {"ok": True, "status": "module_detached"}):
            with patch("oruvoa.WriteHubService.editorial", return_value=bad):
                with self.assertRaises(ValueError):
                    self.call("method", revision=self.root)

    def test_no_overwrite_and_no_evidence_erasure(self):
        with self.assertRaises(ValueError):
            self.call("open", title="overwrite", brief="overwrite")
        a = self.call("draft", revision=self.root,
                      edit=dict(before="", after="The report has 17 pages.", decision="test",
                                evidence="The report has 3 pages."))["revision"]
        self.call("select", revision=a, generation=1, decision="Check")
        self.assertFalse(self.call("deliver", revision=a, generation=2)["ok"])
        self.assertFalse(self.call("sample", revision=a, quote="The report", question="Why?")["ok"])
        with self.assertRaises(ValueError):
            self.call("draft", revision=a, edit=dict(decision="drop", evidence=" "))
        with self.assertRaises(ValueError):
            self.call("draft", revision=a, edit=dict(decision="drop", evidence=None))
        self.assertEqual(self.call("handoff")["trials"], [])
        b = self.call("draft", revision=a, edit=dict(before="17", after="3", decision="fix"))["revision"]
        self.call("select", revision=b, generation=2, decision="Correct")
        self.assertTrue(self.call("deliver", revision=b, generation=3)["ok"])
        self.assertIn("17", self.call("handoff", revision=a)["current"]["text"])
