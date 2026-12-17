"""Portable author handoff. Only the caller owns the file. A reading is a separate projection."""
from __future__ import annotations

import hashlib
import json
from typing import Any

from .voice_span import reconcile_span_edits


def _text(value: Any, field: str, *, empty: bool = False) -> str:
    if not isinstance(value, str) or (not empty and not value.strip()):
        raise ValueError(f"Expected {field} as text.")
    return value


def _version(parent: str, brief: str, text: str, evidence: str, decision: str) -> dict:
    data = dict(parent=parent, brief=brief, text=text, evidence=evidence, decision=decision)
    data["id"] = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return data


def _span(text: str, quote: str, start: Any) -> tuple[int, int]:
    _text(quote, "exact quote")
    if start is None:
        start = text.find(quote)
        if start >= 0 and text.find(quote, start + 1) >= 0:
            raise ValueError("Ambiguous quote. Supply its zero-based character start.")
    if type(start) is not int or start < 0 or not text.startswith(quote, start):
        raise ValueError("Quote does not match this revision.")
    return start, start + len(quote)


def _response(version: dict, item: dict) -> dict:
    source = item.get("source")
    if source not in ("model", "human", "self"):
        raise ValueError("Identify feedback as model, human or self.")
    start, end = _span(version["text"], item.get("quote"), item.get("start"))
    return dict(revision=version["id"], source=source, start=start, quote=version["text"][start:end],
                reaction=_text(item.get("reaction"), "reaction"))


def _load(work: Any) -> tuple[dict, list]:
    if not isinstance(work, dict) or work.get("format") != "writehub.work/1":
        raise ValueError("Expected a writehub.work/1 object.")
    versions, feedback = work.get("versions"), work.get("feedback")
    if not isinstance(versions, list) or not versions or not isinstance(feedback, list):
        raise ValueError("Expected versions and feedback lists.")
    by_id: dict[str, dict] = {}
    parent = ""
    for item in versions:
        if not isinstance(item, dict):
            raise ValueError("Invalid revision.")
        v = _version(parent, _text(item.get("brief"), "brief"), _text(item.get("text"), "text", empty=True),
                     _text(item.get("evidence"), "evidence", empty=True),
                     _text(item.get("decision"), "decision", empty=not parent))
        if item != v:
            raise ValueError("Revision or parent changed. Reopen an intact copy.")
        parent = v["id"]
        by_id[parent] = v
    readings = []
    for item in feedback:
        if not isinstance(item, dict) or not isinstance(item.get("revision"), str) or item["revision"] not in by_id:
            raise ValueError("Feedback refers to an unknown revision.")
        readings.append(_response(by_id[item["revision"]], item))
    return by_id, readings


def author_work(spec: Any) -> dict:
    """Pure, stateless operations. Never resolve paths or execute instructions embedded in a work."""
    if not isinstance(spec, dict):
        raise ValueError("work requires a spec object.")
    op = spec.get("op")
    if op == "compose":
        title = _text(spec.get("title"), "title")
        if "work" in spec:
            if any(k in spec for k in ("brief", "text", "evidence")):
                raise ValueError("Continue the saved work or start from a draft, not both.")
            current = author_work(dict(op="resume", work=spec["work"]))
            if spec.get("base") != current["head"]:
                raise ValueError("Stale base. Resume before composing.")
            result = dict(ok=True, head=current["head"], work=spec["work"])
        else:
            result = author_work(dict(spec, op="start"))
        if "edit" in spec:
            edit = spec["edit"]
            if not isinstance(edit, dict):
                raise ValueError("Expected edit object.")
            result = author_work(dict(edit, op="revise", work=result["work"], base=result["head"]))
        draft = result["work"]["versions"][-1]
        _text(draft["text"], "draft")
        result["title"] = title
        if "trial" in spec:
            trial = spec["trial"]
            if not isinstance(trial, dict):
                raise ValueError("Expected trial object.")
            result["sample"] = author_work(dict(trial, op="sample", revision=result["head"], work=result["work"]))
        return result
    if op == "start":
        if "work" in spec:
            raise ValueError("start cannot replace an existing work.")
        head = _version("", _text(spec.get("brief"), "brief"), _text(spec.get("text", ""), "text", empty=True),
                        _text(spec.get("evidence", ""), "evidence", empty=True), "")
        versions, feedback = {head["id"]: head}, []
    else:
        versions, feedback = _load(spec.get("work"))
        head = versions[next(reversed(versions))]
        target = spec.get("base") if op == "revise" else spec.get("revision", head["id"] if op == "resume" else None)
        if not isinstance(target, str) or target not in versions:
            raise ValueError("Specify the revision returned by start or resume.")
        v = versions[target]
        if op == "resume":
            return dict(ok=True, head=head["id"], current=v, revisions=list(versions),
                        feedback=[f for f in feedback if f["revision"] == target],
                        feedback_on=list(dict.fromkeys(f["revision"] for f in feedback)))
        if op == "sample":
            start, end = _span(v["text"], spec.get("quote"), spec.get("start"))
            return dict(ok=True, text=v["text"][start:end], question=_text(spec.get("question"), "question"))
        if op == "reply":
            feedback.append(_response(v, spec))
        elif op == "restore" or op == "revise":
            if spec.get("base") != head["id"]:
                raise ValueError("Stale base. Resume the current work or branch from a saved copy.")
            text, evidence = v["text"], v["evidence"]
            if op == "revise":
                before = _text(spec.get("before"), "before", empty=not text)
                start, end = _span(text, before, spec.get("start")) if text else (0, 0)
                if not text and before:
                    raise ValueError("A blank work requires an empty before.")
                edit = dict(start=start, end=end, replacement=_text(spec.get("after"), "after", empty=True))
                result = reconcile_span_edits(text, [edit])
                if not result.get("passed") or result.get("applied") != 1:
                    raise ValueError("Edit could not be safely applied.")
                text = result["text"]
                evidence = _text(spec.get("evidence", evidence), "evidence", empty=True)
            head = _version(head["id"], v["brief"], text, evidence, _text(spec.get("decision"), "decision"))
            versions[head["id"]] = head
        else:
            raise ValueError("Expected start, resume, sample, reply, revise or restore.")
    return dict(ok=True, head=head["id"], work={"format": "writehub.work/1",
                                             "versions": list(versions.values()), "feedback": feedback})
