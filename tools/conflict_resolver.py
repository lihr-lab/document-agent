"""
跨文档字段冲突仲裁工具（启发式层）。
LLM 仲裁逻辑在 ExtractionAgent 中；此处提供无模型时的回退与候选归一化。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Dict, List


def normalize_candidate(item: Any) -> Dict[str, Any]:
    if isinstance(item, dict):
        return item
    return {"field": "", "value": str(item), "confidence": 0.0, "source": "unknown"}


def pick_by_max_confidence(candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not candidates:
        return {"value": "NOT_FOUND", "confidence": 0.0, "source": "N/A"}
    best = max(candidates, key=lambda x: float(x.get("confidence") or 0))
    out = dict(best)
    out.setdefault("arbitration_reason", "启发式：取置信度最高的候选")
    return out


def candidates_to_json(candidates: List[Dict[str, Any]]) -> str:
    return json.dumps(candidates, ensure_ascii=False, indent=2)


def merge_unique_sources(candidates: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """按 (source, value) 去重，保留首次出现顺序。"""
    seen = set()
    out: List[Dict[str, Any]] = []
    for c in candidates:
        key = (str(c.get("source", "")), str(c.get("value", "")))
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
    return out


def _as_text(candidate: Dict[str, Any], *keys: str) -> str:
    return " ".join(str(candidate.get(k, "") or "") for k in keys)


def _parse_date(text: str) -> datetime | None:
    patterns = [
        (r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", "%Y-%m-%d"),
        (r"(\d{4})[-/\.](\d{1,2})[-/\.](\d{1,2})", "%Y-%m-%d"),
    ]
    for pattern, _fmt in patterns:
        matches = re.findall(pattern, text)
        if not matches:
            continue
        y, m, d = matches[-1]
        try:
            return datetime(int(y), int(m), int(d))
        except ValueError:
            continue
    return None


def _source_version_score(source: str) -> int:
    score = 0
    lower = source.lower()
    keyword_scores = {
        "终稿": 500,
        "final": 500,
        "正式": 400,
        "盖章": 350,
        "补充协议": 300,
        "修订": 200,
        "最新版": 200,
        "草稿": -300,
        "draft": -300,
        "作废": -500,
    }
    for keyword, delta in keyword_scores.items():
        if keyword in lower or keyword in source:
            score += delta
    numbers = [int(x) for x in re.findall(r"\d+", source)]
    if numbers:
        score += max(numbers)
    return score


def _candidate_sort_key(candidate: Dict[str, Any]) -> tuple:
    text = _as_text(candidate, "value", "context", "source")
    date = _parse_date(text)
    date_score = int(date.timestamp()) if date else 0
    source_score = _source_version_score(str(candidate.get("source", "")))
    confidence = float(candidate.get("confidence") or 0)
    return date_score, source_score, confidence


def pick_latest_candidate(candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
    """按候选上下文日期、文件版本线索、置信度选择最新/最正式的候选。"""
    if not candidates:
        return {"value": "NOT_FOUND", "confidence": 0.0, "source": "N/A"}
    best = max(candidates, key=_candidate_sort_key)
    out = dict(best)
    out.setdefault(
        "arbitration_reason",
        "启发式：按候选上下文日期、文件名版本线索和置信度选择最新/最正式的值",
    )
    return out


def merge_candidate_values(candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
    """多值字段去重合并，保留来源说明。"""
    values: List[str] = []
    sources: List[str] = []
    for item in candidates:
        value = str(item.get("value", "") or "").strip()
        if not value or value in ("NOT_FOUND", "LLM_ERROR"):
            continue
        if value not in values:
            values.append(value)
        source = str(item.get("source", "") or "").strip()
        if source and source not in sources:
            sources.append(source)
    return {
        "field": candidates[0].get("field", "") if candidates else "",
        "merged_value": "；".join(values),
        "value": "；".join(values),
        "confidence": max((float(c.get("confidence") or 0) for c in candidates), default=0),
        "source": "；".join(sources),
        "arbitration_reason": "启发式：该字段适合保留多值，已跨文档去重合并",
    }


def should_merge_field(field_name: str) -> bool:
    merge_keywords = (
        "明细", "清单", "范围", "内容", "条款", "事项", "备注", "附件",
        "产品", "设备", "服务", "地址", "联系人", "电话", "账号",
    )
    pick_one_keywords = ("编号", "日期", "金额", "总价", "单价", "甲方", "乙方", "期限")
    if any(k in field_name for k in pick_one_keywords):
        return False
    return any(k in field_name for k in merge_keywords)


def resolve_by_policy(field_name: str, candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
    """无模型或模型仲裁失败时的跨文档决策策略。"""
    normalized = merge_unique_sources([normalize_candidate(c) for c in candidates])
    if not normalized:
        return {"field": field_name, "value": "NOT_FOUND", "confidence": 0.0, "source": "N/A"}
    if should_merge_field(field_name):
        out = merge_candidate_values(normalized)
    else:
        out = pick_latest_candidate(normalized)
    out.setdefault("field", field_name)
    return out
