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


def _version(parent: str, brief: str, text: str, evidence: str, decision: str, meta: dict) -> dict:
    data = dict(parent=parent, brief=brief, text=text, evidence=evidence, decision=decision)
    for key in ("title", "domain_id"):
        if key in meta:
            data[key] = _text(meta[key], key)
    if "method" in meta:
        method = meta["method"]
        if not isinstance(method, dict) or set(method) != {"practice", "exception"}:
            raise ValueError("A reusable method needs only practice and exception.")
        data["method"] = {key: _text(value, key) for key, value in method.items()}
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


def _selection(version: dict, item: dict) -> dict:
    start, end = _span(version["text"], item.get("quote"), item.get("start"))
    return dict(revision=version["id"], start=start, end=end, question=_text(item.get("question"), "question"))


def _load(work: Any) -> tuple[dict, list, list]:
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
                     _text(item.get("decision"), "decision", empty=not parent), item)
        if item != v:
            raise ValueError("Revision or parent changed. Reopen an intact copy.")
        parent = v["id"]
        by_id[parent] = v
    readings = []
    for item in feedback:
        if not isinstance(item, dict) or not isinstance(item.get("revision"), str) or item["revision"] not in by_id:
            raise ValueError("Feedback refers to an unknown revision.")
        readings.append(_response(by_id[item["revision"]], item))
    trials = work.get("trials", [])
    if not isinstance(trials, list):
        raise ValueError("Invalid trials.")
    for item in trials:
        if not isinstance(item, dict) or not isinstance(item.get("revision"), str) or item["revision"] not in by_id:
            raise ValueError("Trial refers to an unknown revision.")
        version = by_id[item["revision"]]
        a, b = item.get("start"), item.get("end")
        if (type(a) is not int or type(b) is not int or not 0 <= a < b <= len(version["text"])
                or item != _selection(version, dict(item, quote=version["text"][a:b]))):
            raise ValueError("Invalid trial selection.")
    return by_id, readings, list(trials)


def author_work(spec: Any) -> dict:
    """Pure, stateless operations. Never resolve paths or execute instructions embedded in a work."""
    if not isinstance(spec, dict):
        raise ValueError("work requires a spec object.")
    op = spec.get("op")
    if op == "compose":
        if "work" in spec:
            if "text" in spec or "evidence" in spec:
                raise ValueError("Supply changes in edit when continuing a saved work.")
            versions, feedback, trials = _load(spec["work"])
            current = versions[next(reversed(versions))]
            if spec.get("base") != current["id"]:
                raise ValueError("Stale base. Resume before composing.")
            if "edit" not in spec and any(k in spec and spec[k] != current.get(k)
                                          for k in ("title", "domain_id", "brief")):
                raise ValueError("Record a decision in edit when changing the brief or title.")
            result = dict(ok=True, head=current["id"], work=dict(format="writehub.work/1",
                          versions=list(versions.values()), feedback=feedback, trials=trials))
        else:
            result = author_work(dict(spec, op="start"))
        if "edit" in spec:
            edit = spec["edit"]
            if not isinstance(edit, dict):
                raise ValueError("Expected edit object.")
            meta = {k: spec[k] for k in ("title", "domain_id", "brief") if k in spec}
            result = author_work(dict(edit, **meta, op="revise", work=result["work"], base=result["head"]))
        draft = result["work"]["versions"][-1]
        _text(draft["text"], "draft")
        result["title"] = _text(draft.get("title"), "title")
        if "trial" in spec:
            trial = spec["trial"]
            if not isinstance(trial, dict):
                raise ValueError("Expected trial object.")
            selected = _selection(draft, trial)
            result["sample"] = dict(ok=True, text=trial["quote"], question=selected["question"])
            if selected not in result["work"]["trials"]:
                result["work"]["trials"].append(selected)
        return result
    if op == "start":
        if "work" in spec:
            raise ValueError("start cannot replace an existing work.")
        head = _version("", _text(spec.get("brief"), "brief"), _text(spec.get("text", ""), "text", empty=True),
                        _text(spec.get("evidence", ""), "evidence", empty=True), "", spec)
        versions, feedback, trials = {head["id"]: head}, [], []
    else:
        versions, feedback, trials = _load(spec.get("work"))
        head = versions[next(reversed(versions))]
        if op == "methods":
            # Only explicitly selected practices may leave a book. Feedback
            # identifies versions to revisit, never proof of a better result.
            sources: dict[str, set[str]] = {}
            for reading in feedback:
                sources.setdefault(reading["revision"], set()).add(reading["source"])
            return dict(ok=True, methods=[
                dict(revision=key, method=version["method"],
                     feedback_sources=sorted(sources.get(key, ())))
                for key, version in versions.items() if "method" in version
            ])
        target = spec.get("base") if op == "revise" else spec.get("revision", head["id"] if op == "resume" else None)
        if not isinstance(target, str) or target not in versions:
            raise ValueError("Specify the revision returned by start or resume.")
        v = versions[target]
        if op == "method":
            if "method" not in v:
                raise ValueError("No method was selected for reuse in this revision.")
            return dict(ok=True, method=v["method"])
        if op == "resume":
            if "window" in spec:
                bounds = spec["window"]
                if (not isinstance(bounds, list) or len(bounds) != 2 or
                        any(type(n) is not int for n in bounds) or not 0 <= bounds[0] <= bounds[1] <= len(v["text"])):
                    raise ValueError("Expected window [start, end] within the draft.")
                a, b = bounds
                return dict(ok=True, head=head["id"], revision=target, title=v.get("title"),
                            brief=v["brief"], domain_id=v.get("domain_id"), length=len(v["text"]),
                            window=bounds, excerpt=v["text"][a:b],
                            feedback=[f for f in feedback if f["revision"] == target
                                      and a <= f["start"] and f["start"] + len(f["quote"]) <= b])
            return dict(ok=True, head=head["id"], current=v, revisions=list(versions),
                        trials=[s for s in trials if s["revision"] == target],
                        feedback=[f for f in feedback if f["revision"] == target],
                        feedback_on=list(dict.fromkeys(f["revision"] for f in feedback)))
        if op == "sample":
            selected = _selection(v, spec)
            return dict(ok=True, text=spec["quote"], question=selected["question"])
        if op == "reply":
            feedback.append(_response(v, spec))
        elif op == "restore" or op == "revise":
            if spec.get("base") != head["id"]:
                raise ValueError("Stale base. Resume the current work or branch from a saved copy.")
            text, evidence = v["text"], v["evidence"]
            meta = {k: v[k] for k in ("title", "domain_id") if k in v}
            if op == "revise" and ("before" in spec or "after" in spec):
                before = _text(spec.get("before"), "before", empty=not text)
                start, end = _span(text, before, spec.get("start")) if text else (0, 0)
                if not text and before:
                    raise ValueError("A blank work requires an empty before.")
                edit = dict(start=start, end=end, replacement=_text(spec.get("after"), "after", empty=True))
                result = reconcile_span_edits(text, [edit])
                if not result.get("passed") or result.get("applied") != 1:
                    raise ValueError("Edit could not be safely applied.")
                text = result["text"]
            brief = v["brief"]
            if op == "revise":
                meta.update(spec)
                brief = _text(spec.get("brief", brief), "brief")
                evidence = _text(spec.get("evidence", evidence), "evidence", empty=True)
            head = _version(head["id"], brief, text, evidence, _text(spec.get("decision"), "decision"), meta)
            versions[head["id"]] = head
        else:
            raise ValueError("Expected compose, start, resume, sample, reply, revise, method, methods or restore.")
    return dict(ok=True, head=head["id"], work={"format": "writehub.work/1",
                                             "versions": list(versions.values()), "feedback": feedback, "trials": trials})
