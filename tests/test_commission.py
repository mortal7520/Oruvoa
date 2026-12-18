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

    def _branches(self):
        original = self.go("focus", revision=self.rev)["window"]["excerpt"]

        def child(parent, tag, source, before="TAG"):
            edit = dict(before=before, after="TAG", decision=tag, evidence=source)
            return self.go("draft", revision=parent, edit=edit)["revision"]

        a = child(self.rev, "a", "SRC old", original)
        b = child(a, "b", "SRC new")
        return a, b, child(b, "c", "SRC old"), child(a, "sibling", "SRC old")

    def test_late_parent_note_and_stable_quote_with_changed_context(self):
        a, b, c, sibling = self._branches()
        self.go("citation", revision=a, quote="TAG", source_quote="SRC", origin="probe")
        for owner, turn in ((b, "first"), (b, "second"), (a, "late")):
            self.go("pitch", revision=owner, anchors=[dict(field="evidence", quote="SRC")],
                    reader="R", turn=turn, test="T", fallback="F")

        for rev, turn, changed in ((a, "late", False), (b, "second", False),
                                   (c, "second", True), (sibling, "late", False)):
            angle = self.go("focus", revision=rev)["angle"]
            self.assertEqual((angle["turn"], angle["current"], angle["evidence_changed"]), (turn, True, changed))
            state = self.go("context", revision=rev)
            cite, = [e for e in state["entries"] if e["kind"] == "citation"]
            self.assertEqual((cite["current"], cite["evidence_changed"]), (True, rev == b))
            self.assertEqual(state["unresolved"], [])
        entries = self.go("context", revision=c)["entries"]
        self.assertEqual([e["turn"] for e in entries if e["kind"] == "pitch"], ["first", "second", "late"])

    def test_world_updates_on_a_branch_in_both_orders(self):
        a, b, c, sibling = self._branches()

        def update(rev, chapter):
            self.go("world", revision=rev, pov_character="B", chapter_num=chapter,
                    secrets=[dict(id="K", terms=["TAG"], known_by=["A"], revealed_in_chapter=3)])

        def check(rev, origin, allowed):
            state = self.go("context", revision=rev)["world"]
            self.assertEqual((state["revision"], state["passed"]), (origin, allowed))
            handoff = self.go("handoff", revision=rev, window=[0, 0])
            self.assertIs(handoff["world_passed"], allowed)
            self.assertIs(self.go("export", revision=rev)["ok"], allowed)

        update(c, 3)
        update(b, 1)
        update(a, 4)
        check(b, b, False)
        check(c, b, False)
        check(sibling, a, True)
        update(b, 3)
        check(c, c, True)
        update(a, 1)
        check(c, a, False)
        update(c, 4)
        check(c, c, True)
        check(b, a, False)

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

