"""Offline exercise of one work across authors. All reader events are synthetic."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

from oruvoa import run


class AuthorSpine(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.book = self.folder / "内室.db"
        self.root = self.use("open", title="代收", brief="PRIVATE 为夜班工人写一段小说",
                             domain_id="fiction_novel")["selected"]

    def use(self, op, **kwargs):
        return run(self.book, dict(op=op, **kwargs))

    def test_offline_build_can_continue_a_closed_book_outside_checkout(self):
        # -E -S excludes PYTHONPATH and installed packages, including setuptools.
        lib = self.folder / "offline library"
        python = [sys.executable, "-B", "-E", "-S"]
        subprocess.run([*python, "setup.py", "build_py", "--build-lib", str(lib)],
                       cwd=Path(__file__).resolve().parents[1], check=True, timeout=30)
        self.use("observation", revision=self.root, note="portable", origin="fixture")
        result = subprocess.run([*python, "-m", "oruvoa", "--book", str(self.book)],
                                input=json.dumps(dict(op="context", revision=self.root)).encode(),
                                cwd=lib, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["entries"][0]["note"], "portable")

    def test_stop_or_continue_without_forced_fork(self):
        pause = self.use("pause", revision=self.root, note="先等当事人同意", origin="author")
        self.assertIn(pause["id"], self.use("handoff")["issues"])
        self.assertEqual(len(self.use("desk")["branches"]), 1)
        self.assertFalse(self.use("deliver", revision=self.root, generation=1)["ok"])
        text = "门房替全楼签收，唯独自己的挂号信，他请邮递员明天再来。"
        rev = self.use("draft", revision=self.root, edit=dict(
            before="", after=text, decision="改成虚构情境"))["revision"]
        self.use("select", revision=rev, generation=1, decision="单线")
        self.assertFalse(self.use("sample", revision=rev, quote=text, question="为什么？")["ok"])
        self.use("resolve", revision=rev, target=pause["id"], decision="已去除可识别素材")
        self.assertEqual(self.use("deliver", revision=rev, generation=2)["text"], text)
        self.assertIn(pause["id"], self.use("context", revision=self.root)["unresolved"])

    def test_late_dissent_follows_original_and_method_needs_a_new_test(self):
        r = self.root
        self.use("observation", revision=r, note="一个人替全楼签字", origin="fiction")
        self.use("pitch", revision=r, anchors=[dict(field="brief", quote="夜班工人")],
                 reader="值夜班的人", turn="把收件人变成门房", test="谁替他签字", fallback="只写存根")
        a, b = "门房代签了一楼的信。", "门房在存根上练了半宿自己的名字。"
        x, y = [self.use("draft", revision=r, edit=dict(before="", after=t, decision="试写"))["revision"]
                for t in (a, b)]
        self.assertTrue(self.use("compare", revision=x, other=y)["changes"])
        trial = self.use("blind", revision=x, other=y, quote=a, other_quote=b, question="哪一句让你想追问？")
        self.assertEqual(set(trial), {"ok", "ticket", "A", "B", "question"})
        self.use("select", revision=y, generation=1, decision="存根")
        # A new process gets the closed book, not a reconstruction from the trial.
        migrated = self.folder / "second author.db"
        shutil.copyfile(self.book, migrated)
        self.book = migrated
        self.assertTrue(self.use("focus", find="存根")["angle"]["current"])
        self.use("react", ticket=trial["ticket"], side="A" if trial["A"] == a else "B",
                 source="model", reaction="PRIVATE 这里看不出他为什么签字。")
        note, = self.use("desk")["inbox"]
        self.assertEqual(note["revision"], x)
        hold = self.use("challenge", revision=y, note="是谁的存根？", origin="editor")
        method = dict(practice="把解释换成可见的动作", exception="业务交接必须明说责任")
        final = "门房撕下自己那张空白存根，在背面练了半宿的名字。"
        z = self.use("draft", revision=y, author="second", edit=dict(
            before=b, after=final, decision="补上存根归属", method=method))["revision"]
        self.use("select", revision=z, generation=2, decision="回到他的信")
        self.assertFalse(self.use("proof", revision=z, generation=3)["ok"])
        self.use("resolve", revision=z, target=hold["id"], decision="主语和物件现在对应")
        self.use("respond", revision=z, target=note["id"], decision="保留动机的空白")
        self.assertEqual(self.use("desk")["decisions"][0]["read_revision"], x)
        self.assertEqual(self.use("handoff", revision=x)["current"]["text"], a)
        proof = self.folder / "internal.zip"
        result = subprocess.run([sys.executable, "-B", "-m", "oruvoa", "--book", str(self.book),
                                 "--edition", str(proof)], input=json.dumps(dict(
                                     op="proof", revision=z, generation=3)).encode(),
                                capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout)
        with zipfile.ZipFile(proof) as archive:
            self.assertEqual(archive.read("reader/draft.txt").decode(), final)
            self.assertIn("private/changes.docx", archive.namelist())
        view = self.use("edition", revision=z, generation=3, format="text")
        self.assertEqual(view["content"], final)
        self.assertNotIn("PRIVATE", json.dumps(view, ensure_ascii=False))
        event = dict(edition=view["edition"], origin="fixture", source="model", note="记得练名字")
        with self.assertRaises(ValueError):
            self.use("outcome", event="purchase", **event)
        self.assertFalse(self.use("outcome", event="retell", **event)["verified"])
        idea = self.use("learning")
        self.assertEqual((idea["before"], idea["after"], idea["verified"]), (y, z, False))
        # Only this synthetic, reviewed practice is transferred.
        self.book = self.folder / "next.db"
        root = self.use("open", title="收件指引", brief="说清谁能签收")["selected"]
        self.assertFalse(self.use("context", revision=root)["entries"])
        self.use("lesson", revision=root, method=idea["method"], outcome="retire",
                 reason="收件人必须知道谁能签", counterexample="签收权限含糊")
        self.assertNotIn("PRIVATE", json.dumps(self.use("context", revision=root), ensure_ascii=False))

    def test_private_export_cannot_strip_active_holds(self):
        text = "The report has 10 pages."
        r = self.use("draft", revision=self.root, edit=dict(
            before="", after=text, evidence=text, decision="test"))["revision"]
        self.use("citation", revision=r, quote="10 pages", source_quote="10 pages", origin="fixture")
        dispute = self.use("challenge", revision=r, note="check", origin="editor")
        stale = self.use("draft", revision=r, edit=dict(
            before="10", after="11", decision="new count"))["revision"]
        self.use("resolve", revision=stale, target=dispute["id"], decision="read the report")
        for branch in (r, stale):
            export = self.use("export", revision=branch)
            self.assertFalse(export["ok"])
            self.assertNotIn("private_work", export)
            self.assertIn("work.db", export["error"])
        self.use("resolve", revision=r, target=dispute["id"], decision="recounted")
        self.assertEqual(self.use("export", revision=r)["private_work"]["format"], "writehub.work/1")
        self.use("world", revision=r, pov_character="B", chapter_num=1, secrets=[
            dict(id="secret", known_by=["A"], terms=["report"], revealed_in_chapter=3)])
        self.assertFalse(self.use("export", revision=r)["ok"])
