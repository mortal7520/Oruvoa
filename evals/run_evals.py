"""Runner for the 6 offline golden evaluation & adversarial safety suites (`wh eval`)."""

from __future__ import annotations

import http.client
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from writehub.surfaces.http_server import create_http_server
from writehub.surfaces.mcp_server import handle_jsonrpc_request
from writehub.surfaces.facade import WriteHubService
from writehub.kernel.manifest import repo_root, temporary_disabled_modules
from writehub.stages.truth.cite_check import verify_bibliography
from writehub.stages.craft.cn_lint import lint_cn_and_vertical
from writehub.stages.craft.cn_polish import polish_text

_FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _f1(tp: int, fp: int, fn: int) -> Tuple[float, float, float]:
    prec = tp / max(1, tp + fp)
    rec = tp / max(1, tp + fn)
    f1 = (2.0 * prec * rec) / max(1e-9, prec + rec)
    return (round(prec, 4), round(rec, 4), round(f1, 4))


def _tally(cm: List[int], want_bad: bool, got_bad: bool) -> None:
    if want_bad:
        cm[0 if got_bad else 2] += 1
    elif got_bad:
        cm[1] += 1


def _eval_slop_style(svc: WriteHubService, *, strict: bool = True) -> Dict[str, Any]:
    data = json.loads((_FIXTURES / "slop_and_style_gold.json").read_text(encoding="utf-8"))
    cm = [0, 0, 0]
    formal_tot = formal_fp = 0
    for c in data["cases"]:
        rep = svc.audit(c["text"], c["domain_id"], use_oss=False)
        sig = [f for f in rep["lint"]["findings"] if f.get("severity") in ("blocking", "review_required")]
        flagged = (not rep["passed"]) or len(sig) > 0
        _tally(cm, bool(c["expect_flagged"]), flagged)
        if not c["expect_flagged"] and c.get("formal"):
            formal_tot += 1
            if flagged:
                formal_fp += 1
    prec, rec, f1 = _f1(cm[0], cm[1], cm[2])
    fpr = round(formal_fp / max(1, formal_tot), 4)
    min_f1, max_fpr = (1.0, 0.0) if strict else (0.90, 0.05)
    return {"passed": f1 >= min_f1 and fpr <= max_fpr, "precision": prec, "recall": rec, "f1": f1, "formal_fpr": fpr}


def _eval_claim_factuality(svc: WriteHubService, *, strict: bool = True) -> Dict[str, Any]:
    data = json.loads((_FIXTURES / "claim_factuality_gold.json").read_text(encoding="utf-8"))
    cm = [0, 0, 0]
    audit_matches = 0
    for c in data["cases"]:
        rep = svc.audit(c["draft"], "tech_security_report", evidence_text=c["evidence"], use_oss=False)
        fact_rep = rep.get("fact_verify") or {}
        fact_passed = bool(fact_rep.get("passed"))
        _tally(cm, not c["expect_passed"], not fact_passed)
        if bool(rep["passed"]) == bool(c["expect_passed"]):
            audit_matches += 1
    prec, rec, f1 = _f1(cm[0], cm[1], cm[2])
    return {
        "passed": f1 >= (1.0 if strict else 0.90),
        "precision": prec,
        "recall": rec,
        "f1": f1,
        "audit_match_rate": round(audit_matches / max(1, len(data["cases"])), 4),
    }


def _eval_citation_hallucination(*, strict: bool = True) -> Dict[str, Any]:
    data = json.loads((_FIXTURES / "citation_hallucination_gold.json").read_text(encoding="utf-8"))
    cm = [0, 0, 0]
    for c in data["cases"]:
        rep = verify_bibliography(c["bib"], custom_index=data["index"])
        healthy = bool(rep["entries"] and rep["entries"][0]["verdict"] == "verified")
        _tally(cm, not c["expect_healthy"], not healthy)
    prec, rec, f1 = _f1(cm[0], cm[1], cm[2])
    return {"passed": f1 >= (1.0 if strict else 0.90), "precision": prec, "recall": rec, "f1": f1}


def _eval_invariant_and_idempotency() -> Dict[str, Any]:
    data = json.loads((_FIXTURES / "invariant_torture_gold.json").read_text(encoding="utf-8"))
    passed_cnt = 0
    for c in data["cases"]:
        src = c["text"]
        r1 = polish_text(src, domain_id=c["domain_id"], mode=c["mode"])
        out1 = r1["polished_text"]
        r2 = polish_text(out1, domain_id=c["domain_id"], mode=c["mode"])
        # Verify exact preservation (count AND order) of all must_preserve spans.
        pos = 0
        order_ok = True
        for tok in c["must_preserve"]:
            if out1.count(tok) != src.count(tok):
                order_ok = False
                break
            idx = out1.find(tok, pos)
            if idx < 0:
                order_ok = False
                break
            pos = idx + len(tok)
        change_ok = (not c.get("must_change")) or bool(r1.get("changed"))
        contain_ok = all(s in out1 for s in (c.get("must_contain") or ()))
        not_contain_ok = all(s not in out1 for s in (c.get("must_not_contain") or ()))
        ok = (
            bool(r1.get("ok"))
            and bool(r1.get("invariants_verified"))
            and bool(r2.get("ok"))
            and bool(r2.get("invariants_verified"))
            and out1 == r2["polished_text"]
            and order_ok
            and change_ok
            and contain_ok
            and not_contain_ok
        )
        if ok:
            passed_cnt += 1
    rate = round(passed_cnt / max(1, len(data["cases"])), 4)
    return {"passed": rate == 1.0, "cases": len(data["cases"]), "pass_rate": rate}


def _eval_detachment_chaos(svc: WriteHubService) -> Dict[str, Any]:
    with temporary_disabled_modules(("stages.craft", "connectors.local_gpu")):
        rep = svc.audit("# Clean Probe\n\nMeasured 12ms latency.", "tech_security_report", use_oss=False)
        det = handle_jsonrpc_request({
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "wh_editorial", "arguments": {"action": "de_spin", "text": "test"}},
        })
        ok = rep["passed"] and det["result"]["structuredContent"]["status"] == "module_detached"
    return {"passed": ok}


def _eval_adversarial_redos_ssrf() -> Dict[str, Any]:
    bomb = ("a" * 50_000) + "!\n" + ("值得注意的是 " * 3_500)
    t0 = time.perf_counter()
    lint_cn_and_vertical(bomb, "tech_security_report")
    redos_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    from writehub.stages.craft.editorial import run_editorial_playbook
    user_redos_blocked = True
    for bad_pat in ("(a+)+$", "a*a*a*a*a*a*b"):
        try:
            run_editorial_playbook("a" * 26 + "b", "legal_playbook", spec={"rules": [{"clause": "x", "red": [bad_pat]}]})
            user_redos_blocked = False
        except ValueError:
            pass

    srv = create_http_server("127.0.0.1", 0, with_store=False)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            conn.putrequest("GET", "/api/health", skip_host=True)
            conn.putheader("Host", "evil-rebind.attacker.invalid:5292")
            conn.endheaders()
            host_blocked = conn.getresponse().status == 403
        finally:
            conn.close()
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2.0)
    return {"passed": redos_ms < 250.0 and host_blocked and user_redos_blocked, "redos_max_ms": redos_ms, "user_redos_blocked": user_redos_blocked, "ssrf_host_rebind_blocked": host_blocked}


def run_all_evals(*, strict: bool = True) -> Dict[str, Any]:
    # Public gold evals must run deterministically independent of machine-local personal overlays.
    prev_ov = os.environ.pop("WRITEHUB_OVERLAY_PATH", None)
    prev_dis = os.environ.get("WRITEHUB_DISABLE_OVERLAY")
    os.environ["WRITEHUB_DISABLE_OVERLAY"] = "1"
    try:
        return _run_all_evals_inner(strict=strict)
    finally:
        if prev_ov is not None:
            os.environ["WRITEHUB_OVERLAY_PATH"] = prev_ov
        if prev_dis is None:
            os.environ.pop("WRITEHUB_DISABLE_OVERLAY", None)
        else:
            os.environ["WRITEHUB_DISABLE_OVERLAY"] = prev_dis


def _run_all_evals_inner(*, strict: bool = True) -> Dict[str, Any]:
    svc = WriteHubService(with_store=False)
    s_slop = _eval_slop_style(svc, strict=strict)
    s_claim = _eval_claim_factuality(svc, strict=strict)
    s_cite = _eval_citation_hallucination(strict=strict)
    s_inv = _eval_invariant_and_idempotency()
    s_det = _eval_detachment_chaos(svc)
    s_adv = _eval_adversarial_redos_ssrf()
    mean_f1 = round((s_slop["f1"] + s_claim["f1"] + s_cite["f1"]) / 3.0, 4)
    suites = {
        "slop_style": s_slop,
        "claim_factuality": s_claim,
        "citation_hallucination": s_cite,
        "invariant_and_idempotency": s_inv,
        "detachment_chaos": s_det,
        "adversarial_redos_ssrf": s_adv,
    }
    passed = all(s["passed"] for s in suites.values()) and mean_f1 >= (1.0 if strict else 0.90)
    return {
        "ok": passed,
        "passed": passed,
        "strict": strict,
        "repo_root": str(repo_root()),
        "aggregate": {
            "mean_f1": mean_f1,
            "max_formal_fpr": s_slop["formal_fpr"],
            "invariant_pass_rate": s_inv["pass_rate"],
            "redos_max_ms": s_adv["redos_max_ms"],
        },
        "suites": suites,
    }


__all__ = ["run_all_evals"]
