import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from oruvoa import run


class Commission(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.book = Path(tmp.name) / "private book.db"
        self.rev = self.go("open", title="演练", brief="PRIVATE:一封信", text="开门。\n\n天亮了。",
                           domain_id="fiction_novel")["selected"]

    def go(self, op, **kw):
        return run(self.book, dict(op=op, **kw))

    def test_focus_and_transfer(self):
        args = dict(reader="你", turn="门外", test="先看到谁", fallback="删去")
        with self.assertRaises(ValueError):
            self.go("pitch", revision=self.rev, anchors=[dict(field="brief", quote="陌生")], **args)
        self.go("pitch", revision=self.rev, anchors=[dict(field="brief", quote="一封信")], **args)
        v = self.go("draft", revision=self.rev, edit=dict(before="开门。", after="甲"*50000+"灯灯亮了。",
                    decision="试写", method=dict(practice="改变视角", exception="告示")))["revision"]
        self.go("select", generation=1, revision=v, decision="正文")
        a = self.go("focus", find="灯", size=10)
        self.assertEqual((a["angle"]["turn"], a["window"]["hit"], a["window"]["next_hit"]), ("门外",50000,50001))
        self.assertLess(len(json.dumps(a)), 1100)
        self.assertEqual(self.go("learning")["before"], self.rev)
        with self.assertRaises(ValueError):
            self.go("focus", size=False)
        with self.assertRaises(ValueError):
            self.go("learning", revision=self.rev)

    def proof(self, **fields):
        z = self.book.with_suffix(".zip")
        p = subprocess.run([sys.executable, "-B", "-m", "oruvoa", "--book", str(self.book), "--edition", str(z)],
                           input=json.dumps(dict(op="proof", **fields)).encode(), capture_output=True, timeout=30)
        self.assertEqual(p.returncode, int(not json.loads(p.stdout)["ok"]))
        return z, json.loads(p.stdout)

    def test_private_proof(self):
        v = self.go("draft", revision=self.rev, edit=dict(before="开门。", after="关门。", decision="PRIVATE"))["revision"]
        args = dict(revision=v, generation=2, trial=dict(quote="关门。", question="听到了什么？"))
        z, failed = self.proof(**args)
        self.assertFalse(z.exists())
        self.go("select", revision=v, generation=1, decision="PRIVATE")
        z, done = self.proof(**args)
        self.assertTrue(done["ok"], done)
        with zipfile.ZipFile(z) as f:
            self.assertEqual(f.read("reader/draft.txt").decode(), "关门。\n\n天亮了。")
            self.assertEqual(f.read("trial/sample.txt").decode(), "关门。\n\n听到了什么？")
            self.assertIn("private/changes.docx", f.namelist())
            self.assertNotIn("PRIVATE", f.read("reader/draft.txt").decode())
        self.assertFalse(self.proof(**args)[1]["ok"])
        self.assertEqual(len(self.go("handoff")["trials"]), 1)

    def test_stop(self):
        self.go("pause", revision=self.rev, origin="test", note="hold")
        z, result = self.proof(revision=self.rev, generation=1)
        self.assertFalse(z.exists())
        self.assertFalse(result["ok"])

    def test_sources(self):
        for material in ["There are 10 pages.", "The author is anonymous."]:
            v = self.go("draft", revision=self.rev, edit=dict(before="开门。\n\n天亮了。", after="There are 17 pages.",
                        evidence=material, decision="test", domain_id="business_memo"))["revision"]
            n = self.go("desk")["generation"]
            self.go("select", revision=v, generation=n, decision="test")
            z, result = self.proof(revision=v, generation=n+1)
            self.assertFalse(result["ok"])
            self.assertFalse(z.exists())

    def test_trace_is_not_a_release(self):
        with self.assertRaises(ValueError):
            self.go("trace")
        v = self.go("draft", revision=self.rev, edit=dict(before="开门。\n\n天亮了。",
                    after="The report has 17 pages.\nThe note has 2 pages.",
                    evidence="The report has 10 pages. The note has 2 pages.", decision="source"))["revision"]
        self.go("citation", revision=v, quote="17 pages", source_quote="10 pages", origin="private")
        first = self.go("trace", revision=v, count=1)
        self.assertEqual(first["rows"][0]["same_line_citations"][0]["source_quote"], "10 pages")
        self.assertEqual(first["rows"][0]["check"]["verdict"], "CONTRADICTED")
        self.assertFalse(first["publication_authorized"])
        self.assertFalse(first["ok"])
        last = self.go("trace", revision=v, start=first["next_start"])
        self.assertFalse(last["rows"][0]["same_line_citations"])
        self.go("select", revision=v, generation=1, decision="test")
        self.assertFalse(self.go("proof", revision=v, generation=2)["ok"])

