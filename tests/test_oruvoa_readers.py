import base64
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from oruvoa import run


class ReaderPaths(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "private.db"
        self.a = self.call("open", title="Signal", brief="private",
                           text="Wait. Left. Right.", domain_id="fiction_novel")["selected"]
        self.b = self.call("draft", revision=self.a, author="private author",
                           edit=dict(before="Wait.", after="Go.", decision="private note"))["revision"]

    def call(self, op, **kw):
        return run(self.path, dict(op=op, **kw))

    def edition(self, fmt, **kw):
        return self.call("edition", revision=self.a, generation=1, format=fmt, **kw)

    def test_blind(self):
        args = dict(revision=self.a, other=self.b, quote="Wait.", other_quote="Go.", question="Why?")
        self.assertIn("Go.", str(self.call("compare", revision=self.a, other=self.b)))
        view = self.call("blind", **args)
        self.assertEqual(set(view), {"ok", "ticket", "A", "B", "question"})
        side = "A" if view["A"] == "Wait." else "B"
        self.call("select", revision=self.b, decision="go", generation=1)
        self.call("react", ticket=view["ticket"], side=side, source="model", reaction="pause")
        self.assertEqual(self.call("handoff")["feedback"], [])
        desk = self.call("desk")
        self.assertEqual(desk["inbox"][0]["revision"], self.a)
        target = desk["inbox"][0]["id"]
        result = self.call("respond", revision=self.b, target=target, decision="Keep the current opening")
        self.assertEqual(result["read_revision"], self.a)
        self.assertEqual(self.call("desk")["inbox"], [])
        with self.assertRaises(ValueError):
            self.call("respond", revision=self.b, target=target, decision="Second response")
        self.assertEqual(self.call("handoff", revision=self.a)["feedback"][0]["reaction"], "pause")
        self.call("pause", revision=self.b, origin="author", note="hold")
        self.assertFalse(self.call("blind", **args)["ok"])

    def test_same_passage_in_two_blind_questions_replied_to_in_reverse(self):
        c = self.call("draft", revision=self.a,
                      edit=dict(before="Wait.", after="Z_CORE", decision="C"))["revision"]
        trials = [self.call("blind", revision=rev, other=self.b, quote=quote,
                            other_quote="Go.", question=q)
                  for rev, quote, q in [(self.a, "Wait.", "Q1"), (c, "Z_CORE", "Q2")]]
        reply = dict(source="model", reaction="R")
        expected = {}
        for view in reversed(trials):
            side = "A" if view["A"] == "Go." else "B"
            ticket = view["ticket"]
            result = self.call("react", ticket=ticket, side=side, **reply)
            self.assertEqual(result["revision"], self.b)
            expected[result["id"]] = dict(ticket=ticket, side=side, question=view["question"])
        direct = self.call("reply", revision=self.b, quote="Go.", ticket=trials[0]["ticket"],
                           side="A" if trials[0]["A"] == "Go." else "B", **reply)
        inbox = {i["id"]: i for i in self.call("desk")["inbox"]}
        self.assertNotIn("blind", inbox[direct["id"]])
        self.assertEqual(len(expected), 2)
        for target, origin in expected.items():
            self.assertEqual(inbox[target]["blind"], origin)
            self.call("respond", revision=c, target=target, decision="D")
        decisions = self.call("desk")["decisions"]
        self.assertEqual({d["target"]: d["blind"] for d in decisions}, expected)

    def test_lost_link_rolls_back_the_reading(self):
        view = self.call("blind", revision=self.a, other=self.b, quote="Wait.",
                         other_quote="Go.", question="Q")
        with patch("oruvoa.journal.record", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.call("react", ticket=view["ticket"], side="A", source="model", reaction="R")
        self.assertEqual(self.call("desk")["inbox"], [])

    def test_interactive_and_feedback(self):
        with self.assertRaises(ValueError):
            self.edition("interactive", routes=[dict(quote="Wait.", choices={"x": 1})])
        item = self.edition("interactive", routes=[
            dict(quote="Wait.", choices={"L": 1, "R": 2}), dict(quote="Left."), dict(quote="Right.")])
        key = item["edition"]
        self.assertEqual(self.call("play", edition=key, path=["L"]), dict(ok=True, text="Left.", choices=[]))
        with self.assertRaises(ValueError):
            self.call("play", edition=key, path=["R", "L"])
        self.call("select", revision=self.b, decision="switch", generation=1)
        event = dict(edition=key, origin="exercise", note="left path", source="model")
        with self.assertRaises(ValueError):
            self.call("outcome", event="purchase", **event)
        receipt = self.call("outcome", event="retell", **event)
        self.assertEqual(receipt["revision"], self.a)
        self.assertFalse(receipt["verified"])
        self.call("challenge", revision=self.a, origin="reader", note="check")
        self.assertFalse(self.call("play", edition=key)["ok"])
        self.assertFalse(self.call("edition", revision=self.b, generation=2, format="text")["ok"])

    def test_epub_and_fdx(self):
        doc = self.edition("fdx")["content"]
        self.assertIn("FinalDraft", doc)
        self.assertNotIn("private", doc)
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(self.edition("epub")["content"]))) as z:
            self.assertIsNone(z.testzip())
            self.assertIn(b"Wait.", z.read("OEBPS/ch001.xhtml"))
        with self.assertRaises(ValueError):
            self.call("edition", revision=self.b, generation=1, format="epub")
