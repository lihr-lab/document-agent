"""
基于文档样本的字段自主发现（合同台账等场景），与模板表头合并去重。
需配置 DASHSCOPE_API_KEY；失败时静默返回空列表。
"""
from __future__ import annotations

import json
import re
from typing import List

from openai import OpenAI

from config import settings

DISCOVER_PROMPT = """你是合同/商务文档结构化专家。根据下列文档摘录，列出适合作为**台账表格列名**的字段（中文短名，5-20字以内）。
不要解释，不要编号说明；已有列名不要重复。

## 已有模板列名（勿重复）
{existing}

## 文档摘录
{sample}

## 输出
仅输出 JSON：{{"suggested_fields": ["字段1", "字段2", ...]}}，字段数不超过 {max_extra}。
"""


def suggest_additional_fields(
    sample_text: str,
    existing_headers: List[str],
    max_extra: int = 12,
) -> List[str]:
    if not settings.LLM_API_KEY or not (sample_text or "").strip():
        return []

    client = OpenAI(api_key=settings.LLM_API_KEY, base_url=settings.LLM_BASE_URL)
    existing = "、".join(existing_headers) if existing_headers else "（无）"
    prompt = DISCOVER_PROMPT.format(
        existing=existing[:2000],
        sample=sample_text[:12000],
        max_extra=max_extra,
    )
    try:
        resp = client.chat.completions.create(
            model=settings.LLM_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
            max_tokens=400,
        )
        raw = (resp.choices[0].message.content or "").strip()
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
        data = json.loads(raw)
        fields = data.get("suggested_fields") or []
        if not isinstance(fields, list):
            return []
        cleaned = [str(f).strip() for f in fields if str(f).strip()]
        return cleaned[:max_extra]
    except Exception:
        return []


def merge_header_lists(template_headers: List[str], suggested: List[str], cap: int = 40) -> List[str]:
    merged: List[str] = []
    seen = set()
    for h in template_headers + suggested:
        key = h.strip()
        if not key or key in seen:
            continue
        seen.add(key)
        merged.append(key)
        if len(merged) >= cap:
            break
    return merged
