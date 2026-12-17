"""End-to-end acceptance for the AI author interface, using only synthetic material."""
import unittest

from writehub.surfaces.facade import WriteHubService
from writehub.surfaces.mcp_server import handle_jsonrpc_request


class AuthorWorkTest(unittest.TestCase):
    def setUp(self):
        self.service = WriteHubService(with_store=False)

    def run_work(self, op, **kw):
        return self.service.editorial("work", spec=dict(op=op, **kw))

    def test_uncertain_evidence_keeps_only_private_work(self):
        for text, evidence in [
            ("The road is 1 km long.", "The road is 1 m long."),
            ("这是一条路。", "门开了。"),
            ("宽度为2秒。", "宽度为2米。"),
        ]:
            with self.subTest(text=text):
                spec = dict(brief="Check", title="Q", text=text, evidence=evidence,
                            domain_id="business_memo", render=True,
                            trial=dict(quote=text, question="Meaning?"))
                result = self.run_work("compose", **spec)
                self.assertFalse(result["ok"])
                self.assertEqual(result["release"], "needs_review")
                self.assertFalse(result["review"]["passed"])
                self.assertNotEqual(result["review"]["evidence_status"], "checked")
                self.assertFalse(set(result).intersection({"sample", "epub_base64", "docx_base64"}))
                self.assertEqual(result["work"]["versions"][0]["text"], text)
                self.assertEqual(self.run_work("sample", work=result["work"], revision=result["head"],
                                               **spec["trial"]), dict(ok=False, release="needs_review"))
        good = "The road is 1 km long."
        self.assertTrue(self.run_work("compose", text=good, evidence=good, brief="Check", title="Q")["ok"])

    def test_methods_are_private_by_default_and_bound_to_revision(self):
        method = dict(practice="Read aloud", exception="Diagrams")
        first = self.run_work("compose", title="A", text="Private.", brief="Secret",
                              edit=dict(method=method, decision="Do not share this."))
        second = self.run_work("reply", work=first["work"], revision=first["head"],
                               quote="Private.", reaction="No names", source="model")
        self.assertEqual(self.run_work("methods", work=second["work"]), dict(ok=True, methods=[
            dict(revision=first["head"], method=method, feedback_sources=["model"])]))
        stale = self.run_work("reply", work=first["work"], revision=first["work"]["versions"][0]["id"],
                              quote="Private.", reaction="Old", source="human")
        self.assertEqual(self.run_work("methods", work=stale["work"])["methods"][0]["feedback_sources"], [])

    def test_confined_transport_uses_plain_author_arguments(self):
        def call(**args):
            req = dict(jsonrpc="2.0", id=1, method="tools/call",
                       params=dict(name="wh_editorial", arguments=dict(action="work", **args)))
            return handle_jsonrpc_request(req, service=self.service, http_confined=True)

        draft = dict(op="compose", title="A", text="One chair.", brief="Fiction")
        self.assertIn("error", call(spec=draft))
        response = call(**draft, out_path="untrusted", allow_live=True)
        result = response["result"]["structuredContent"]
        self.assertEqual(result, self.run_work(**draft))
        original = call(op="resume", work=result["work"], window=[0, 3])
        self.assertEqual(original["result"]["structuredContent"]["excerpt"], "One")
        with self.assertRaises(ValueError):
            self.service.editorial("work", spec=draft, **draft)

    def test_new_author_gets_current_draft_and_prior_readings_stay_put(self):
        first = self.run_work(
            "compose", title="渡口", brief="虚构，给晚归的人读。", domain_id="fiction_novel",
            text="他回来了。\n\n后门还没关。", edit=dict(before="他回来了。", after="门铃响了。", decision="先听见他。"),
            trial=dict(quote="门铃响了。", question="你在等谁？"), render=True)
        self.assertTrue(first["ok"])
        self.assertIn("docx_base64", first)
        self.assertIn("epub_base64", first)
        self.assertEqual(first["sample"], dict(ok=True, text="门铃响了。", question="你在等谁？"))
        second = self.run_work("compose", title="渡口", work=first["work"], base=first["head"],
                               edit=dict(before="门铃响了。", after="门铃没响。", decision="他有钥匙。"))
        late = self.run_work("reply", work=second["work"], revision=first["head"],
                             quote="门铃响了。", source="model", reaction="我以为是客人。")
        now = self.run_work("resume", work=late["work"])
        self.assertEqual(now["current"]["text"], "门铃没响。\n\n后门还没关。")
        self.assertEqual(now["feedback"], [])
        old = self.run_work("resume", work=late["work"], revision=first["head"])
        self.assertEqual(old["feedback"][0]["reaction"], "我以为是客人。")
        restored = self.run_work("restore", work=late["work"], base=now["head"],
                                 revision=first["head"], decision="保留误会。")
        self.assertEqual(restored["work"]["versions"][-1]["text"], old["current"]["text"])
        self.assertEqual(len(first["work"]["versions"]), 2)
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.run_work("compose", base=first["head"], work=late["work"], title="渡口")

    def test_blocked_draft_is_recoverable_but_not_exported(self):
        text = "The report has 17 pages."
        spec = dict(op="compose", brief="A report.", title="Brief", domain_id="business_memo",
                    text=text, evidence="The report has 3 pages.", render=True,
                    trial=dict(quote=text, question="What would you tell a colleague?"))
        req = dict(jsonrpc="2.0", id=5, method="tools/call",
                   params=dict(name="wh_editorial", arguments=dict(action="work", spec=spec)))
        response = handle_jsonrpc_request(req, service=self.service)["result"]
        data = response["structuredContent"]
        self.assertTrue(response["isError"])
        self.assertEqual(data["release"], "blocked")
        self.assertEqual(data["work"]["versions"][-1]["text"], text)
        self.assertFalse(set(data).intersection(("epub_base64", "docx_base64", "sample")))

        fixed = self.run_work("compose", work=data["work"], base=data["head"],
                              edit=dict(before="17", after="3", decision="Refer to the actual report."))
        for result in (data, fixed):
            sample = self.run_work("sample", work=result["work"], revision=data["head"],
                                   quote="The report", question="What is the topic?")
            self.assertEqual(sample, dict(ok=False, release="blocked"))
        clean = self.run_work("sample", work=fixed["work"], revision=fixed["head"],
                              quote="The report", question="What is the topic?")
        self.assertEqual(clean, dict(ok=True, text="The report", question="What is the topic?"))

    def test_wrong_excerpt_or_protected_edit_cannot_replace_source(self):
        spec = dict(brief="Example", text="One. One. $x+2$", title="Trial")
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            self.run_work("compose", **spec, trial=dict(quote="One.", question="Why?"))
        with self.assertRaises(ValueError):
            self.run_work("compose", **spec, edit=dict(before="x+2", after="x+3", decision="Mistake"))

    def test_transfer_keeps_brief_and_only_exports_chosen_method(self):
        phrase = "Two chairs."
        initial = self.run_work("compose", title="First", brief="original", text=phrase + " Private.",
                                domain_id="fiction_novel", trial=dict(quote=phrase, question="Who sits here?"))
        method = dict(practice="Try silence", exception="When instructions are needed")
        updated = self.run_work("compose", work=initial["work"], base=initial["head"], title="Second",
                                brief="for a different audience", edit=dict(decision="Keep silence", method=method))
        book = updated["work"]
        original = self.run_work("resume", work=book, revision=initial["head"])
        self.assertEqual(original["current"]["title"], "First")
        self.assertEqual(original["trials"][0]["end"], len(phrase))
        window = self.run_work("resume", work=book, window=[0, len(phrase)])
        self.assertEqual(window["excerpt"], phrase)
        self.assertEqual(window["title"], "Second")
        self.assertEqual(window["brief"], "for a different audience")
        self.assertNotIn("Private.", str(window))
        self.assertEqual(self.run_work("method", work=book, revision=updated["head"]),
                         dict(ok=True, method=method))
        self.assertEqual(self.run_work("resume", work=book)["trials"], [])
        restored = self.run_work("restore", work=book, base=updated["head"],
                                 revision=initial["head"], decision="go back")
        self.assertEqual(restored["work"]["versions"][-1]["brief"], "original")
