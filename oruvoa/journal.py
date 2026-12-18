"""Private branch history. Only explicit excerpts may cross the reader boundary."""
import json
import uuid

from writehub.surfaces.facade import WriteHubService


def required(data, key):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Missing " + key)
    return value


def record(db, revision, kind, **values):
    # Existing v1 books gain the optional history only on their first write.
    db.execute("CREATE TABLE IF NOT EXISTS journal(id TEXT PRIMARY KEY, revision TEXT, kind TEXT, body TEXT)")
    key = uuid.uuid4().hex
    db.execute("INSERT INTO journal VALUES(?,?,?,?)",
               (key, revision, kind, json.dumps(values, ensure_ascii=False, allow_nan=False)))
    return key


def history(db, versions=None):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='journal'").fetchone():
        return []
    ids = None if versions is None else {v["id"] for v in versions}
    return [dict(json.loads(body), id=key, revision=rev, kind=kind)
            for key, rev, kind, body in db.execute("SELECT * FROM journal ORDER BY rowid")
            if ids is None or rev in ids]


def locate(text, item):
    quote = required(item, "quote")
    start = item.get("start")
    if start is None:
        start = text.find(quote)
        if start >= 0 and text.find(quote, start + 1) >= 0:
            raise ValueError("Repeated quote. Specify start.")
    if type(start) is not int or start < 0 or not text.startswith(quote, start):
        raise ValueError("Quote not found at the given position")
    return {"quote": quote, "start": start}


def world(version, rules):
    service = WriteHubService(with_store=False)
    result = service.narrative("pov_firewall", text=version["text"], **rules)
    if type(result.get("passed")) is not bool:
        raise ValueError("Narrative engine unavailable")
    return result


def _latest(entries, kind):
    latest = {}
    for index, item in enumerate(entries):
        if item["kind"] == kind:
            latest[item["revision"]] = (index, item)
    return latest


def inherit(entries, versions, kind):
    latest = _latest(entries, kind)
    return next((latest[ver["id"]][1] for ver in reversed(versions) if ver["id"] in latest), None)


def _world_check(entries, versions):
    latest = _latest(entries, "world")
    v = versions[-1]
    seen, nearest = -1, None
    for ver in reversed(versions):
        found = latest.get(ver["id"])
        if not found or found[0] <= seen:
            continue
        seen = found[0]
        result = dict(world(v, found[1]["rules"]), revision=ver["id"])
        if not result["passed"]:
            return result
        if nearest is None:
            nearest = result
    return nearest


def context(db, versions):
    entries = history(db, versions)
    closed = {e["target"] for e in entries if e["kind"] == "resolve"}
    unresolved = [e["id"] for e in entries if e["kind"] in ("challenge", "pause") and e["id"] not in closed]
    v = versions[-1]
    by_id = {ver["id"]: ver for ver in versions}
    check = _world_check(entries, versions)
    for item in entries:
        if item["kind"] == "citation":
            item["current"] = (v["text"].startswith(item["quote"], item["start"]) and
                               v["evidence"].startswith(item["source_quote"], item["source_start"]))
            item["evidence_changed"] = by_id[item["revision"]]["evidence"] != v["evidence"]
            if not item["current"] and item["id"] not in closed:
                unresolved.append(item["id"])
        elif item["kind"] == "pitch":
            item["evidence_changed"] = by_id[item["revision"]]["evidence"] != v["evidence"]
    return dict(entries=entries, unresolved=unresolved, world=check)


def annotate(db, req, versions):
    v = versions[-1]
    rev, kind = v["id"], req["op"]
    if kind == "context":
        return dict(ok=True, **context(db, versions))
    if kind in ("observation", "question", "challenge", "pause"):
        data = dict(note=required(req, "note"), origin=required(req, "origin"))
        if "quote" in req:
            data.update(locate(v["text"], req))
    elif kind == "citation":
        at = locate(v["text"], req)
        source = locate(v["evidence"], {"quote": req.get("source_quote"), "start": req.get("source_start")})
        data = dict(**at, source_quote=source["quote"], source_start=source["start"],
                    origin=required(req, "origin"))
    elif kind == "resolve":
        key = required(req, "target")
        if key not in context(db, versions)["unresolved"]:
            raise ValueError("No such open issue on this branch")
        data = dict(target=key, decision=required(req, "decision"))
    elif kind == "world":
        rules = dict(pov_character=required(req, "pov_character"), chapter_num=req.get("chapter_num", 1),
                     secrets=req.get("secrets"))
        if not isinstance(rules["secrets"], list) or not rules["secrets"]:
            raise ValueError("Expected nonempty secret records")
        check = world(v, rules)
        key = record(db, rev, kind, rules=rules)
        return dict(ok=True, id=key, check=check)
    elif kind == "lesson":
        outcome = required(req, "outcome")
        if outcome not in ("keep", "narrow", "retire"):
            raise ValueError("Expected keep, narrow or retire")
        method = req.get("method")
        if not isinstance(method, dict):
            raise ValueError("Expected transferred method")
        data = dict(method={k: required(method, k) for k in ("practice", "exception")},
                    outcome=outcome, reason=required(req, "reason"), counterexample=required(req, "counterexample"))
    else:
        raise ValueError("Unknown journal operation")
    return dict(ok=True, id=record(db, rev, kind, **data))


def hold(db, versions):
    state = context(db, versions)
    if state["unresolved"] or (state["world"] and not state["world"]["passed"]):
        return dict(ok=False, release="needs_review")
    return None


def reading_id(revision, number):
    return f"reading/{revision}/{number}"


def _desk_entries(db):
    # The v1 notes table is append-only. Index old and new replies exactly once.
    entries, counts = history(db), {}
    for rev, body in db.execute("SELECT revision,body FROM notes WHERE kind='feedback' ORDER BY rowid"):
        counts[rev] = counts.get(rev, 0) + 1
        entries.append(dict(json.loads(body), id=reading_id(rev, counts[rev]), kind="reading"))
    return entries


def desk(db, selected, generation):
    """Private work-wide index. A reader can report on a branch long after selection."""
    entries = _desk_entries(db)
    blinds = {e["id"]: e["question"] for e in entries if e["kind"] == "blind"}
    linked = {e["target"]: dict(ticket=e["ticket"], side=e["side"], question=blinds[e["ticket"]])
              for e in entries if e["kind"] == "blind_reply" and e["ticket"] in blinds}
    def attach(entry, target):
        info = linked.get(target)
        return dict(entry, blind=dict(info)) if info else entry
    handled = {e["target"] for e in entries if e["kind"] == "response"}
    inbox = [attach(e, e["id"]) if e["kind"] == "reading" else e
             for e in entries if e["kind"] in ("question", "outcome", "reading") and e["id"] not in handled]
    decisions = [attach(e, e["target"]) for e in entries if e["kind"] == "response"]
    return dict(ok=True, selected=selected, generation=generation, inbox=inbox,
                branches=[dict(revision=r, parent=p, question=q) for r, p, q in db.execute(
                    "SELECT id,parent,question FROM revisions ORDER BY rowid")],
                decisions=decisions,
                editions=[dict(id=e["id"], revision=e["revision"], digest=e["digest"], format=e["format"])
                          for e in entries if e["kind"] == "edition"])


def respond(db, req, revision):
    target = required(req, "target")
    entries = _desk_entries(db)
    original = next((e for e in entries if e["kind"] in ("reading", "question", "outcome")
                     and e["id"] == target), None)
    if not original or any(e["kind"] == "response" and e["target"] == target for e in entries):
        raise ValueError("Unknown or already handled input")
    # A decision may apply to a different branch. The reader's original stays put.
    key = record(db, revision, "response", target=target, read_revision=original["revision"],
                 decision=required(req, "decision"))
    return dict(ok=True, id=key, revision=revision, read_revision=original["revision"])
