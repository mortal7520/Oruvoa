"""Post-publish telemetry & reader-comment feedback loop (closes the real-world publishing flywheel)."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Mapping as AbcMapping, Sequence as AbcSequence
from typing import Any, Dict, List, Mapping, Optional, Sequence

from ...kernel.manifest import is_module_enabled
from ...kernel.store import WriteHubStore


def _parse_finite_metric(val: Any, *, is_rate: bool = False) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        try:
            f = float(val)
        except OverflowError:
            return None
        if not math.isfinite(f):
            return None
        if is_rate and not (0.0 <= f <= 1.0):
            return None
        return 0.0 if f == 0.0 else f
    if not isinstance(val, str):
        return None
    s = val.strip()
    if not s:
        return None
    pct = s.endswith(("%", "％"))
    if pct:
        s = s[:-1].strip()
        if not s:
            return None
    try:
        f = float(s)
    except (ValueError, OverflowError):
        return None
    if not math.isfinite(f):
        return None
    if is_rate:
        if pct:
            if not (0.0 <= f <= 100.0):
                return None
            f = f / 100.0
        elif not (0.0 <= f <= 1.0):
            return None
    return 0.0 if f == 0.0 else f


def _normalize_comments(comments: Any) -> List[str]:
    if comments is None:
        return []
    if isinstance(comments, str):
        s = comments.strip()
        return [s] if s else []
    if isinstance(comments, (bytes, bytearray, AbcMapping)):
        return []
    if isinstance(comments, (AbcSequence, set, frozenset)):
        out: List[str] = []
        for item in comments:
            if isinstance(item, str):
                s = item.strip()
                if s:
                    out.append(s)
        return out
    return []


_FRICTION_PATTERNS: Sequence[tuple[str, re.Pattern[str]]] = (
    ("missing_evidence", re.compile(r"(?:数据来源|证据呢|有数据吗|胡说|没测过|source\?|citation|proof\?)", re.I)),
    ("too_long_or_slow", re.compile(r"(?:太长|铺垫太久|划走|啰嗦|废话多|too long|tl;?dr|get to the point)", re.I)),
    ("unclear_steps", re.compile(r"(?:怎么用|没看懂|步骤|跑不通|报错|how do i|unclear|doesn't work)", re.I)),
    ("ai_tone_complaint", re.compile(r"(?:AI味|机翻|套话|营销号|像机器人|sounds like ai|slop)", re.I)),
)


def record_publish_telemetry(
    store: Optional[WriteHubStore],
    doc_id: str,
    platform: str,
    metrics: Mapping[str, Any],
    *,
    comments: Sequence[str] | str = (),
) -> Dict[str, Any]:
    """Persist real post-publish engagement metrics & reader comments into local SQLite with numeric sanitization."""
    if not is_module_enabled("stages.publish"):
        return {"ok": True, "status": "detached"}
    if store is None:
        return {"ok": False, "status": "store_disabled", "error": "Store is disabled."}
    if metrics is not None and not isinstance(metrics, AbcMapping):
        raise ValueError("metrics must be a mapping.")
    clean_metrics: Dict[str, Any] = {}
    invalid_keys: List[str] = []
    for k, v in (metrics or {}).items():
        ks = str(k)
        is_rate = ks in ("completion_rate", "ctr")
        if is_rate:
            parsed = _parse_finite_metric(v, is_rate=True)
            if parsed is None:
                invalid_keys.append(ks)
            else:
                clean_metrics[ks] = round(parsed, 6)
        elif isinstance(v, float) and not math.isfinite(v):
            invalid_keys.append(ks)
        else:
            parsed = _parse_finite_metric(v, is_rate=False)
            clean_metrics[ks] = parsed if parsed is not None else v
    clean_comments = _normalize_comments(comments)
    res = store.record_telemetry(doc_id, platform, clean_metrics, clean_comments)
    if invalid_keys:
        res["ignored_invalid_metrics"] = invalid_keys
    return res


def analyze_publish_telemetry(
    store: Optional[WriteHubStore],
    *,
    doc_id: str = "",
    platform: str = "",
    limit: int = 50,
) -> Dict[str, Any]:
    """Aggregate real post-publish metrics and extract recurring reader friction signals for voluntary revision."""
    if not is_module_enabled("stages.publish"):
        return {"ok": True, "status": "detached", "records_count": 0}
    if store is None:
        return {"ok": False, "status": "store_disabled", "records_count": 0}
    rows = store.list_telemetry(doc_id=doc_id, platform=platform, limit=limit)
    friction_counts: Counter[str] = Counter()
    completion_rates: List[float] = []
    ctr_rates: List[float] = []
    invalid_samples = 0
    for r in rows:
        raw_m = r.get("metrics")
        if isinstance(raw_m, AbcMapping):
            m = raw_m
        else:
            m = {}
            if raw_m is not None:
                invalid_samples += 1
        if m.get("completion_rate") is not None:
            v = _parse_finite_metric(m["completion_rate"], is_rate=True)
            if v is not None:
                completion_rates.append(v)
            else:
                invalid_samples += 1
        if m.get("ctr") is not None:
            v = _parse_finite_metric(m["ctr"], is_rate=True)
            if v is not None:
                ctr_rates.append(v)
            else:
                invalid_samples += 1
        for s in _normalize_comments(r.get("comments")):
            for tag, rx in _FRICTION_PATTERNS:
                if rx.search(s):
                    friction_counts[tag] += 1
    return {
        "ok": True,
        "records_count": len(rows),
        "valid_samples": len(completion_rates) + len(ctr_rates),
        "invalid_samples": invalid_samples,
        "avg_completion_rate": round(sum(completion_rates) / len(completion_rates), 4) if completion_rates else None,
        "avg_ctr": round(sum(ctr_rates) / len(ctr_rates), 4) if ctr_rates else None,
        "rate_aggregation": "unweighted_record_mean",
        "metric_note": "Unweighted mean across valid telemetry records only; does not represent impression-weighted or user-level conversion.",
        "top_reader_frictions": [{"signal": k, "count": v} for k, v in friction_counts.most_common()],
        "recent_records": rows[:10],
    }


__all__ = ["analyze_publish_telemetry", "record_publish_telemetry"]
