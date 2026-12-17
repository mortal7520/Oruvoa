import tempfile
import unittest
from pathlib import Path

from oruvoa import run


class History(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.book = Path(tmp.name) / "project.db"
        self.text = "A box holds 8 pens."
        self.a = run(self.book, dict(op="open", title="Box", brief="Count", text=self.text,
                                     evidence=self.text))["selected"]

    def call(self, op, **kw):
        return run(self.book, dict(op=op, revision=self.a, **kw))

    def test_source_links_and_branch_specific_dispute(self):
        self.call("observation", note="Count", origin="field")
        self.call("question", note="Whose?", origin="reader")
        with self.assertRaises(ValueError):
            self.call("citation", quote="8 pens", source_quote="7 pens", origin="inventory")
        ref = self.call("citation", quote="8 pens", source_quote="8 pens", origin="inventory")["id"]
        b = self.call("draft", author="B", edit=dict(before="8", after="9", decision="New",
                                                     evidence="A box holds 9 pens."))["revision"]
        challenge = self.call("challenge", note="recount", origin="editor")["id"]
        self.assertFalse(self.call("deliver", generation=1)["ok"])
        self.assertEqual(self.call("context")["unresolved"], [challenge])
        self.a = b
        self.assertEqual(set(self.call("context")["unresolved"]), {challenge, ref})
        self.call("resolve", target=challenge, decision="counted again")
        self.call("resolve", target=ref, decision="replace link")
        self.call("citation", quote="9 pens", source_quote="9 pens", origin="new inventory")
        self.call("select", generation=1, decision="new")
        self.assertTrue(self.call("deliver", generation=2)["ok"])
        pause = self.call("pause", note="Stop for now", origin="author")
        self.assertFalse(self.call("sample", quote="pens", question="How many?")["ok"])
        self.call("resolve", target=pause["id"], decision="continue")
        self.assertTrue(self.call("sample", quote="pens", question="How many?")["ok"])

    def test_pov_and_method_exception(self):
        rules = [dict(id="secret", known_by=["A"], terms=["pens"], revealed_in_chapter=3)]
        check = self.call("world", pov_character="B", chapter_num=1, secrets=rules)
        self.assertFalse(check["check"]["passed"])
        self.assertFalse(self.call("deliver", generation=1)["ok"])
        self.call("world", pov_character="B", chapter_num=3, secrets=rules)
        self.assertTrue(self.call("deliver", generation=1)["ok"])
        self.call("lesson", method=dict(practice="Hint", exception="Facts"), outcome="retire",
                  counterexample="Specifications", reason="Need explicit count")
        self.assertEqual(self.call("context")["entries"][-1]["outcome"], "retire")
