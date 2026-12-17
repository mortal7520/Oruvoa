"""Private author views. Exact source positions are not semantic verdicts."""
from .journal import context, locate, record, required


def pitch(db, req, version):
    # Ground an angle in the commission or the evidence, never a style reference.
    anchors = req.get("anchors")
    if not isinstance(anchors, list) or not anchors:
        raise ValueError("Anchor the idea in a brief or source")
    items = []
    for a in anchors:
        if not isinstance(a, dict) or a.get("field") not in ("brief", "evidence"):
            raise ValueError("Select brief or evidence")
        field = a["field"]
        items.append(dict(field=field, **locate(version[field], a)))
    data = {k: required(req, k) for k in ("reader", "turn", "test", "fallback")}
    key = record(db, version["id"], "pitch", anchors=items, **data)
    return dict(ok=True, id=key)


def focus(db, req, versions, generation, selected):
    """Page through competing occurrences. Positions always refer to this revision."""
    v = versions[-1]
    field = req.get("field", "text")
    if field not in ("brief", "text", "evidence"):
        raise ValueError("Unknown field")
    text = v[field]
    start, size = req.get("start", 0), req.get("size", 1200)
    if type(start) is not int or not 0 <= start <= len(text) or type(size) is not int or size < 1:
        raise ValueError("Invalid window")
    hit = None
    if "find" in req:
        term = required(req, "find")
        hit = text.find(term, start)
        if hit < 0:
            raise ValueError("No further occurrence")
        start = max(0, hit - max(0, size - len(term)) // 2)
        again = text.find(term, hit + 1)
    end = min(start + size, len(text))
    state = context(db, versions)
    angles = [e for e in state["entries"] if e["kind"] == "pitch"]
    angle = angles[-1] if angles else None
    if angle:
        angle["current"] = all(v[a["field"]].startswith(a["quote"], a["start"])
                               for a in angle["anchors"])
    window = dict(field=field, start=start, end=end, total=len(text), excerpt=text[start:end])
    if hit is not None:
        window.update(hit=hit, next_hit=again if again >= 0 else None)
    return dict(ok=True, revision=v["id"], selected=selected, generation=generation,
                title=v.get("title"), domain_id=v.get("domain_id"), window=window,
                angle=angle, issues=state["unresolved"],
                question=db.execute("SELECT question FROM revisions WHERE id=?", (v["id"],)).fetchone()[0])


def learning(versions):
    # A declared technique can be a hypothesis even if no words changed.
    for previous, current in reversed(list(zip(versions, versions[1:]))):
        if "method" in current and current["text"] != previous["text"]:
            return dict(ok=True, method=current["method"], before=previous["id"],
                        after=current["id"], verified=False)
    raise ValueError("No method attached to a change in the text")

