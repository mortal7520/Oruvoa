"""Reader-safe views and locally declared outcomes. No publishing or network access."""
import difflib
import hashlib
import json
import secrets

from writehub.surfaces.facade import WriteHubService
from .journal import history, locate, record, required


def compare(left, right):
    return dict(ok=True, changes=list(difflib.unified_diff(
        left["text"].splitlines(keepends=True), right["text"].splitlines(keepends=True),
        fromfile=left["id"], tofile=right["id"])),
        evidence_changed=left["evidence"] != right["evidence"])


def blind(db, revision, other, first, second):
    if revision == other:
        raise ValueError("Choose separate versions")
    if not first["ok"] or not second["ok"]:
        return dict(ok=False, release="needs_review")
    order = [(revision, first["text"]), (other, second["text"])]
    if secrets.randbelow(2):
        order.reverse()
    key = record(db, revision, "blind", order=[r for r, _ in order],
                 excerpts=[t for _, t in order], question=first["question"])
    return dict(ok=True, ticket=key, A=order[0][1], B=order[1][1], question=first["question"])


def event(db, key, kind):
    result = next((e for e in history(db) if e["id"] == key and e["kind"] == kind), None)
    if not result:
        raise ValueError("Unknown " + kind)
    return result


def reaction(db, req):
    ticket = event(db, required(req, "ticket"), "blind")
    if req.get("side") not in ("A", "B"):
        raise ValueError("Choose A or B")
    i = int(req["side"] == "B")
    return dict(op="reply", revision=ticket["order"][i], quote=ticket["excerpts"][i],
                reaction=required(req, "reaction"), source=required(req, "source"))


def _routes(text, routes):
    # Each node is a passage from this exact edition, never arbitrary HTML or a URL.
    if not isinstance(routes, list) or not routes:
        raise ValueError("Expected passages")
    nodes = []
    for node in routes:
        if not isinstance(node, dict):
            raise ValueError("Expected a passage")
        choices = node.get("choices", {})
        if not isinstance(choices, dict) or any(
            not isinstance(k, str) or not k.strip() or type(i) is not int or not 0 <= i < len(routes)
            for k, i in choices.items()
        ):
            raise ValueError("Invalid reading choice")
        nodes.append(dict(text=locate(text, node)["quote"], choices=choices))
    stack, seen = [0], set()
    while stack:
        pos = stack.pop()
        if pos not in seen:
            seen.add(pos)
            stack.extend(nodes[pos]["choices"].values())
    if len(seen) != len(nodes):
        raise ValueError("Unreachable passage")
    return nodes


def edition(db, req, draft):
    fmt = required(req, "format")
    title, text = draft["title"], draft["text"]
    engine = WriteHubService(with_store=False)
    if fmt == "epub":
        content = engine.publish("epub3", text, title=title, author="AI", use_weavon=False)["epub_base64"]
    elif fmt == "fdx":
        content = engine.narrative("fountain_to_fdx", text=text, title=title)["fdx_xml"]
    elif fmt == "interactive":
        content = _routes(text, req.get("routes"))
    elif fmt == "text":
        content = text
    else:
        raise ValueError("Expected text, epub, fdx or interactive")
    view = dict(title=title, format=fmt, content=content)
    digest = hashlib.sha256(json.dumps(view, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    key = record(db, draft["revision"], "edition", format=fmt, digest=digest,
                 **({"nodes": content} if fmt == "interactive" else {}))
    return dict(ok=True, edition=key, digest=digest, release="local_draft_only", **view)


def outcome(db, req):
    item = event(db, required(req, "edition"), "edition")
    kind = required(req, "event")
    if kind not in ("read", "retell", "share", "purchase", "decline", "question"):
        raise ValueError("Unknown reader event")
    source = required(req, "source")
    if source not in ("self", "model", "human", "platform"):
        raise ValueError("Invalid source")
    if kind in ("purchase", "share") and source not in ("human", "platform"):
        raise ValueError("Model and self responses are not external transactions")
    key = record(db, item["revision"], "outcome", edition=item["id"], event=kind,
                 origin=required(req, "origin"), source=source, note=required(req, "note"),
                 verified=False)
    return dict(ok=True, id=key, revision=item["revision"], verified=False)


def play(item, req):
    nodes = item.get("nodes")
    if not nodes:
        raise ValueError("Expected an interactive edition")
    pos = 0
    path = req.get("path", [])
    if not isinstance(path, list):
        raise ValueError("Expected an ordered path")
    for label in path:
        if not isinstance(label, str) or label not in nodes[pos]["choices"]:
            raise ValueError("Unknown choice")
        pos = nodes[pos]["choices"][label]
    return dict(ok=True, text=nodes[pos]["text"], choices=list(nodes[pos]["choices"]))
