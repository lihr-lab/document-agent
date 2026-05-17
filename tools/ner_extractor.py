"""
NER：支持 spaCy / HanLP 模型级识别，并与规则结果合并（合同编号、金额等）。

环境变量：
  NER_BACKEND=regex|spacy|hanlp|hybrid   默认 hybrid
  NER_MAX_CHARS=8000
  SPACY_NER_MODEL=zh_core_web_sm         需: pip install spacy && python -m spacy download zh_core_web_sm
  HANLP_NER_PRESET=msra_electra_small    需: pip install hanlp（首次运行会下载权重）

对外 API 不变：extract_entities(text) -> dict[str, list[str]]
"""
from __future__ import annotations

import re
import threading
from collections import defaultdict
from typing import Any, Callable, DefaultDict, Dict, List, Optional, Tuple

from config import settings

_load_lock = threading.Lock()
_spacy_nlp: Any = None
_spacy_load_failed: bool = False
_hanlp_ner: Any = None
_hanlp_load_failed: bool = False

# HanLP 2.x 预训练 NER（中文 MSRA，体积小）
_HANLP_PRETRAINED: Dict[str, Callable[[], str]] = {}


def _lazy_hanlp_urls() -> None:
    global _HANLP_PRETRAINED
    if _HANLP_PRETRAINED:
        return
    try:
        import hanlp.pretrained.ner as hanlp_ner

        _HANLP_PRETRAINED = {
            "msra_electra_small": lambda: hanlp_ner.MSRA_NER_ELECTRA_SMALL_ZH,
            "msra_bert": lambda: hanlp_ner.MSRA_NER_BERT_BASE_ZH,
            "msra_albert": lambda: hanlp_ner.MSRA_NER_ALBERT_BASE_ZH,
        }
    except Exception:
        _HANLP_PRETRAINED = {}


def _extract_regex(text: str) -> Dict[str, List[str]]:
    """规则补充：日期、金额、合同编号、公司名模式。"""
    result: Dict[str, List[str]] = {}

    date_patterns = [
        r"\d{4}年\d{1,2}月\d{1,2}日",
        r"\d{4}-\d{2}-\d{2}",
        r"\d{4}/\d{2}/\d{2}",
    ]
    dates: List[str] = []
    for pat in date_patterns:
        dates.extend(re.findall(pat, text))
    if dates:
        result["日期"] = list(dict.fromkeys(dates))

    amount_patterns = [
        r"¥[\d,]+(?:\.\d+)?\s*(?:元|万元)?",
        r"人民币\s*[\d,]+(?:\.\d+)?\s*(?:元|万元)?",
        r"[\d,]+(?:\.\d+)?\s*(?:万元|元)",
    ]
    amounts: List[str] = []
    for pat in amount_patterns:
        amounts.extend(re.findall(pat, text))
    if amounts:
        result["金额"] = list(dict.fromkeys(amounts))

    contract_ids = re.findall(r"[A-Z]{2,5}[-—]\d{4}[-—]\d+", text)
    if contract_ids:
        result["合同编号"] = list(dict.fromkeys(contract_ids))

    companies = re.findall(
        r"[\u4e00-\u9fa5（）()]+(?:有限公司|科技有限公司|集团有限公司|制造有限公司)", text
    )
    if companies:
        result["公司名称"] = list(dict.fromkeys(companies))

    return result


def _get_spacy_nlp():
    global _spacy_nlp, _spacy_load_failed
    with _load_lock:
        if _spacy_load_failed:
            return None
        if _spacy_nlp is not None:
            return _spacy_nlp
        try:
            import spacy

            _spacy_nlp = spacy.load(settings.SPACY_NER_MODEL)
            return _spacy_nlp
        except Exception:
            _spacy_load_failed = True
            return None


def _spacy_label_bucket(label: str) -> str:
    m = {
        "PERSON": "人名",
        "PER": "人名",
        "ORG": "组织机构",
        "GPE": "地点",
        "LOC": "地点",
        "FAC": "地点",
        "EVENT": "事件",
        "LAW": "法律条文",
        "PRODUCT": "产品",
        "WORK_OF_ART": "作品名",
        "NORP": "民族/宗教/党派",
        "DATE": "日期",
        "TIME": "时间",
        "MONEY": "金额",
        "PERCENT": "百分比",
        "QUANTITY": "数量",
        "CARDINAL": "数量词",
        "ORDINAL": "序数",
        "LANGUAGE": "语言",
    }
    return m.get(label, f"实体_{label}")


def _extract_spacy(text: str) -> Dict[str, List[str]]:
    nlp = _get_spacy_nlp()
    if not nlp or not text.strip():
        return {}
    doc = nlp(text[: settings.NER_MAX_CHARS])
    buckets: DefaultDict[str, List[str]] = defaultdict(list)
    for ent in doc.ents:
        key = _spacy_label_bucket(ent.label_)
        span = ent.text.strip()
        if span and span not in buckets[key]:
            buckets[key].append(span)
    return dict(buckets)


def _get_hanlp_ner():
    global _hanlp_ner, _hanlp_load_failed
    with _load_lock:
        if _hanlp_load_failed:
            return None
        if _hanlp_ner is not None:
            return _hanlp_ner
        try:
            import hanlp

            _lazy_hanlp_urls()
            preset = settings.HANLP_NER_PRESET
            key_fn = _HANLP_PRETRAINED.get(preset) or _HANLP_PRETRAINED.get(
                "msra_electra_small"
            )
            if not key_fn:
                _hanlp_load_failed = True
                return None
            _hanlp_ner = hanlp.load(key_fn())
            return _hanlp_ner
        except Exception:
            _hanlp_load_failed = True
            return None


def _hanlp_msra_tag_bucket(tag: str) -> str:
    """MSRA 风格标签到中文桶名。"""
    t = tag.upper()
    if t in ("NR", "PER", "PERSON"):
        return "人名"
    if t in ("NS", "LOC", "LOCATION", "GPE"):
        return "地点"
    if t in ("NT", "ORG", "ORGANIZATION"):
        return "组织机构"
    return f"实体_{tag}"


def _collect_hanlp_tuples(node: Any, acc: List[Tuple[str, str]]) -> None:
    """递归解析 HanLP 可能返回的嵌套 list / tuple / '词/标签' 字符串。"""
    if node is None:
        return
    if isinstance(node, tuple) and len(node) >= 2 and isinstance(node[0], str):
        text, tag = str(node[0]).strip(), str(node[1]).strip()
        if text:
            acc.append((text, tag))
        return
    if isinstance(node, str):
        s = node.strip()
        if "/" in s and len(s) < 256 and not s.startswith("http"):
            body, _, tag = s.rpartition("/")
            body = body.strip()
            tag = tag.strip()
            if body and tag:
                acc.append((body, tag))
        return
    if isinstance(node, (list, tuple)):
        for x in node:
            _collect_hanlp_tuples(x, acc)


def _extract_hanlp(text: str) -> Dict[str, List[str]]:
    ner = _get_hanlp_ner()
    if not ner or not text.strip():
        return {}
    sample = text[: settings.NER_MAX_CHARS]
    raw: Any
    try:
        raw = ner(sample)
    except Exception:
        try:
            raw = ner([sample])
        except Exception:
            return {}

    pairs: List[Tuple[str, str]] = []
    _collect_hanlp_tuples(raw, pairs)

    buckets: DefaultDict[str, List[str]] = defaultdict(list)
    for surface, tag in pairs:
        key = _hanlp_msra_tag_bucket(tag)
        if surface and surface not in buckets[key]:
            buckets[key].append(surface)
    return dict(buckets)


def _merge_ner_dicts(*parts: Dict[str, List[str]]) -> Dict[str, List[str]]:
    out: DefaultDict[str, List[str]] = defaultdict(list)
    for d in parts:
        for k, vals in d.items():
            for v in vals:
                v = str(v).strip()
                if not v:
                    continue
                if v not in out[k]:
                    out[k].append(v)
    return dict(out)


def extract_entities(text: str) -> Dict[str, List[str]]:
    """
    实体预提取，供 LLM 提示使用。
    返回 dict：键为中文类别或「实体_LABEL」，值为去重后的字符串列表。
    """
    if not text:
        return {}

    backend = (settings.NER_BACKEND or "hybrid").lower().strip()
    regex_part = _extract_regex(text)

    if backend == "regex":
        return regex_part

    model_part: Dict[str, List[str]] = {}
    if backend == "spacy":
        model_part = _extract_spacy(text)
    elif backend == "hanlp":
        model_part = _extract_hanlp(text)
    elif backend == "hybrid":
        model_part = _extract_spacy(text)
        if not model_part:
            model_part = _extract_hanlp(text)
        regex_part = _extract_regex(text)
        # 模型已识别机构时，去掉规则里易误吞整句的「公司名称」
        if model_part.get("组织机构"):
            regex_part = dict(regex_part)
            regex_part.pop("公司名称", None)
        return _merge_ner_dicts(model_part, regex_part)

    # spacy / hanlp only（不合并规则）
    return model_part if model_part else regex_part
