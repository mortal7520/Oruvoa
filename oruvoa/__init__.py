"""One portable project per book. Text and review semantics belong to WriteHub."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from writehub.surfaces.facade import WriteHubService
from . import journal, readers, studio
from .journal import required as _required


def _pack(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _engine(op, **fields):
    result = WriteHubService(with_store=False).editorial("work", op=op, **fields)
    if result.get("status") or type(result.get("ok")) is not bool:
        raise ValueError("Author engine unavailable")
    return result


def _chain(db, revision):
    versions, seen = [], set()
    notes = {"feedback": [], "trials": []}
    while revision:
        if revision in seen:
            raise ValueError("Cyclic history")
        seen.add(revision)
        row = db.execute("SELECT body FROM revisions WHERE id=?", (revision,)).fetchone()
        if not row:
            raise ValueError("Unknown revision")
        item = json.loads(row[0])
        if item["id"] != revision:
            raise ValueError("Revision mismatch")
        versions.append(item)
        revision = item["parent"]
    for rev, kind, body in db.execute("SELECT revision,kind,body FROM notes ORDER BY rowid"):
        if rev in seen:
            notes[kind].append(json.loads(body))
    return dict(format="writehub.work/1", versions=versions[::-1], **notes)


def _note(db, kind, entry):
    db.execute("INSERT INTO notes VALUES(?,?,?)", (entry["revision"], kind, _pack(entry)))
    if kind == "feedback":
        count, = db.execute("SELECT count(*) FROM notes WHERE kind='feedback' AND revision=?",
                            (entry["revision"],)).fetchone()
        return journal.reading_id(entry["revision"], count)


def _save(db, version, question):
    if not isinstance(question, str):
        raise ValueError("Expected a question string")
    db.execute("INSERT INTO revisions VALUES(?,?,?,?)",
               (version["id"], version["parent"], _pack(version), question))


def _run(db, req):
    op = _required(req, "op")
    if op == "open":
        if db.execute("SELECT 1 FROM sqlite_master").fetchone():
            raise ValueError("Use a new book")
        if "work" in req:
            if set(req) - {"op", "work", "question"}:
                raise ValueError("Import an existing book separately")
            initial = req["work"]
            _engine("resume", work=initial)
            # resume verifies the chain and trials; refuse unknown feedback
            # fields rather than silently persisting extra client metadata.
            for entry in initial["feedback"]:
                if set(entry) != {"revision", "source", "start", "quote", "reaction"}:
                    raise ValueError("Unexpected feedback fields")
        else:
            initial = _engine("start", title=_required(req, "title"), brief=_required(req, "brief"),
                              text=req.get("text", ""), domain_id=req.get("domain_id", "everyday_bilingual"),
                              evidence=req.get("evidence", ""))["work"]
        db.execute("CREATE TABLE revisions(id TEXT PRIMARY KEY, parent TEXT, body TEXT, question TEXT)")
        db.execute("CREATE INDEX children ON revisions(parent)")
        db.execute("CREATE TABLE notes(revision TEXT, kind TEXT, body TEXT)")
        db.execute("CREATE TABLE selections(revision TEXT, reason TEXT)")
        db.execute("PRAGMA user_version=1")
        for v in initial["versions"][:-1]:
            _save(db, v, "")
        for kind in ("feedback", "trials"):
            for entry in initial.get(kind, []):
                _note(db, kind, entry)
        v = initial["versions"][-1]
        _save(db, v, req.get("question", ""))
        db.execute("INSERT INTO selections VALUES(?,?)", (v["id"], "open"))
        return dict(ok=True, selected=v["id"], generation=1)
    if db.execute("PRAGMA user_version").fetchone()[0] != 1:
        raise ValueError("Unsupported book")
    generation, selected = db.execute(
        "SELECT rowid, revision FROM selections ORDER BY rowid DESC LIMIT 1").fetchone()
    if op == "desk":
        return journal.desk(db, selected, generation)
    if op == "outcome":
        return readers.outcome(db, req)
    if op == "react":
        result = _run(db, readers.reaction(db, req))
        journal.record(db, result["revision"], "blind_reply",
                       target=result["id"], ticket=req["ticket"], side=req["side"])
        return result
    if op == "play":
        item = readers.event(db, _required(req, "edition"), "edition")
        branch = _chain(db, item["revision"])
        return journal.hold(db, branch["versions"]) or readers.play(item, req)
    rev = selected if op in ("handoff", "focus", "learning", "trace") and "revision" not in req else _required(req, "revision")
    work = _chain(db, rev)
    versions = work["versions"]
    if op in ("pitch", "focus", "learning", "trace"):
        _engine("resume", work=work, window=[0, 0])
        if op == "trace":
            v = versions[-1]
            report = WriteHubService(with_store=False).fact(
                "verify", text=v["text"], evidence_text=_required(v, "evidence"))
            return studio.trace(db, req, versions, report)
        if op == "pitch":
            return studio.pitch(db, req, versions[-1])
        if op == "learning":
            return studio.learning(versions)
        return studio.focus(db, req, versions, generation, selected)
    if op == "respond":
        return journal.respond(db, req, rev)
    if op in ("compare", "blind"):
        other = _required(req, "other")
        right = _chain(db, other)
        if op == "compare":
            return readers.compare(versions[-1], right["versions"][-1])
        question = _required(req, "question")
        def excerpt(book, key, quote):
            return journal.hold(db, book["versions"]) or _engine(
                "sample", work=book, revision=key, quote=_required(req, quote), question=question)
        return readers.blind(db, rev, other, excerpt(work, rev, "quote"),
                             excerpt(right, other, "other_quote"))
    if op in ("observation", "question", "citation", "challenge", "pause", "resolve", "world",
              "lesson", "context"):
        _engine("resume", work=work, window=[0, 0])
        return journal.annotate(db, req, versions)
    if op == "export":
        _engine("resume", work=work, window=[0, 0])
        # A v1 branch has no journal. Reopening it would erase active holds.
        held = journal.hold(db, versions)
        if held:
            return dict(held, error="This branch has active holds. Transfer the closed work.db instead.")
        return dict(ok=True, private_work=work, scope="private_branch_only",
                    publication_authorized=False)
    if op == "handoff":
        result = _engine("resume", work=work, **({"window": req["window"]} if "window" in req else {}))
        question, = db.execute("SELECT question FROM revisions WHERE id=?", (rev,)).fetchone()
        tips = [row[0] for row in db.execute(
            "SELECT id FROM revisions r WHERE NOT EXISTS "
            "(SELECT 1 FROM revisions c WHERE c.parent=r.id) ORDER BY rowid")]
        state = journal.context(db, versions)
        return dict(result, selected=selected, generation=generation, question=question, tips=tips,
                    issues=state["unresolved"], world_passed=state["world"]["passed"] if state["world"] else None,
                    history_count=len(state["entries"]),
                    readings=[r[0] for r in db.execute("SELECT DISTINCT revision FROM notes WHERE kind='feedback'")],
                    choices=[dict(revision=r, reason=s) for r, s in db.execute(
                        "SELECT revision, reason FROM selections ORDER BY rowid")])
    if op == "draft":
        # WriteHub applies anchored edits, verifies the parent and seals a new version.
        edit = req.get("edit")
        if not isinstance(edit, dict) or set(edit) - {
                "before", "start", "after", "decision", "evidence", "method", "title", "domain_id"}:
            raise ValueError("Invalid edit")
        if "evidence" in edit:
            _required(edit, "evidence")
        result = _engine("revise", work=work, base=rev, **edit)
        v = result["work"]["versions"][-1]
        _save(db, v, req.get("question", ""))
        if "author" in req:
            journal.record(db, v["id"], "contribution", author=_required(req, "author"))
        return dict(ok=True, revision=v["id"], selected=selected, generation=generation)
    if op == "select":
        if type(req.get("generation")) is not int or req["generation"] != generation:
            raise ValueError("Selection changed. Read handoff again.")
        _engine("resume", work=work, window=[0, 0])
        db.execute("INSERT INTO selections VALUES(?,?)", (rev, _required(req, "decision")))
        return dict(ok=True, selected=rev, generation=generation + 1)
    if op == "reply":
        fields = {k: req[k] for k in ("quote", "reaction", "source", "start") if k in req}
        result = _engine("reply", work=work, revision=rev, **fields)
        reading = result["work"]["feedback"][-1]
        key = _note(db, "feedback", reading)
        return dict(ok=True, revision=rev, id=key)
    if op == "method":
        result = _engine("method", work=work, revision=rev)
        method = result.get("method")
        if not result["ok"] or not isinstance(method, dict):
            raise ValueError("No transferable method")
        return dict(ok=True, method={k: _required(method, k) for k in ("practice", "exception")})
    if op == "sample":
        held = journal.hold(db, versions)
        if held:
            return held
        sample = _engine("sample", work=work, revision=rev, **{
            k: req[k] for k in ("quote", "question", "start") if k in req})
        if sample["ok"]:
            start = req.get("start")
            if start is None:
                start = work["versions"][-1]["text"].index(sample["text"])
            trial = dict(revision=rev, start=start, end=start + len(sample["text"]),
                         question=sample["question"])
            if trial not in work["trials"]:
                _note(db, "trials", trial)
        return sample
    if op in ("deliver", "edition", "proof"):
        if rev != selected or type(req.get("generation")) is not int or req["generation"] != generation:
            raise ValueError("Only the current selection can be delivered")
        held = journal.hold(db, versions)
        if held:
            return held
        v = work["versions"][-1]
        _required(v, "text")
        opts = {}
        if op == "proof":
            opts["render"] = True
            if "trial" in req:
                opts["trial"] = req["trial"]
        result = _engine("compose", work=work, base=rev, **opts)
        if not result["ok"]:
            return dict(ok=False, release=result["release"], review=result["review"])
        draft = dict(ok=True, release=result["release"], revision=rev, title=v["title"], text=v["text"])
        if op == "proof":
            for trial in result["work"]["trials"]:
                if trial not in work["trials"]:
                    _note(db, "trials", trial)
            return dict(ok=True, reader={**draft, "epub_base64": result["epub_base64"]},
                        sample=result.get("sample"), private=dict(
                            review=result["review"], changes=result.get("docx_base64")))
        return readers.edition(db, req, draft) if op == "edition" else draft
    raise ValueError("Unknown operation")


def run(book, request):
    """Local private API. A successful read is a snapshot, never publication permission."""
    if not isinstance(request, dict):
        raise ValueError("Expected one request object")
    path = Path(book).resolve()
    write = request.get("op") not in ("handoff", "context", "method", "export", "deliver", "compare", "play",
                                      "desk", "focus", "learning", "trace")
    mode = "rwc" if request.get("op") == "open" else "rw" if write else "ro"
    with closing(sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        result = _run(db, request)
        db.commit()
        return result
