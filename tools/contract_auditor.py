"""
合同主动审计工具。

定位：补足 LLM 字段抽取的漏报风险，对合同里的法规红线、隐蔽条款、
财税陷阱做确定性扫描，并输出可直接写入台账的审计字段。
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List

from memory.shared_context import TextChunk


AUDIT_HEADERS = ["合同风险等级", "合同特殊风险", "合规红线", "审计建议"]
CROSS_DOC_HEADERS = ["跨文档关联", "整合决策"]
AUTO_HEADERS = AUDIT_HEADERS + CROSS_DOC_HEADERS


def _compact(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _has_any(text: str, words: Iterable[str]) -> bool:
    return any(w in text for w in words)


def _near(text: str, left: str, right: str, window: int = 80) -> bool:
    for m in re.finditer(left, text):
        span = text[m.start() : m.end() + window]
        if re.search(right, span):
            return True
    return False


def _source_label(chunk: TextChunk) -> str:
    return f"{chunk.source_file} 第{chunk.page_number}页 块{chunk.chunk_index}"


def _source_file_from_label(source: str) -> str:
    return str(source).split(" 第", 1)[0].strip()


def _risk(
    category: str,
    level: str,
    title: str,
    evidence: str,
    source: str,
    suggestion: str,
) -> Dict[str, Any]:
    return {
        "category": category,
        "level": level,
        "title": title,
        "evidence": evidence[:240],
        "source": source,
        "suggestion": suggestion,
    }


def audit_contract_chunks(chunks: List[TextChunk]) -> Dict[str, Any]:
    """扫描合同文本块，生成审计结论。"""
    risks: List[Dict[str, Any]] = []
    per_source: Dict[str, str] = {}
    source_chunks: Dict[str, List[TextChunk]] = {}

    for chunk in chunks:
        source_chunks.setdefault(chunk.source_file, []).append(chunk)
        per_source.setdefault(chunk.source_file, "")
        per_source[chunk.source_file] += "\n" + chunk.content

        raw = chunk.content
        text = _compact(raw)
        source = _source_label(chunk)

        if (
            ("全额发票" in text or "100%发票" in text or "100％发票" in text)
            and _has_any(text, ["首笔预付款前", "收到首笔预付款前", "预付款前", "付款前"])
        ):
            risks.append(
                _risk(
                    "tax_trap",
                    "HIGH",
                    "发票超前开具风险",
                    raw,
                    source,
                    "删除未收款先开全额发票要求，改为按实际收款节点或法定开票条件分期开具。",
                )
            )

        if _has_any(text, ["实习生", "第三方本地人员", "第三方网络维护人员"]):
            risks.append(
                _risk(
                    "service_quality",
                    "MEDIUM",
                    "售后人员资质与响应责任弱化",
                    raw,
                    source,
                    "明确核心故障必须由具备资质的乙方正式工程师处理，不得以外包人员替代履约责任。",
                )
            )

        if (
            "不可抗力" in text
            and (_has_any(text, ["原材料暴涨", "原材料价格上涨", "原材料上涨", "价格波动"])
                 or _has_any(text, ["关键技工离职", "技工离职", "员工离职"]))
        ):
            risks.append(
                _risk(
                    "force_majeure_abuse",
                    "HIGH",
                    "不可抗力范围被恶意扩大",
                    raw,
                    source,
                    "将原材料价格波动、人员离职等经营风险从不可抗力定义中删除。",
                )
            )

        if (
            _has_any(text, ["连续无故障运行2小时", "连续无故障运行二小时", "无故障运行2小时"])
            and _has_any(text, ["合格率95%", "合格率95％", "95%即视为", "95％即视为"])
        ):
            risks.append(
                _risk(
                    "acceptance_trap",
                    "HIGH",
                    "工业验收标准过低",
                    raw,
                    source,
                    "提高最终验收标准，例如连续稳定运行24至72小时并约定更高良率、复验和整改机制。",
                )
            )

        if (
            _has_any(text, ["不通知甲方", "无需通知甲方", "未通知甲方"])
            and _has_any(text, ["分包", "转包", "转让"])
            and _has_any(text, ["责任由第三方承担", "法律责任由第三方", "乙方不承担"])
        ):
            risks.append(
                _risk(
                    "illegal_subcontract",
                    "CRITICAL",
                    "疑似违法转包/分包并免除总包责任",
                    raw,
                    source,
                    "删除不通知业主即可转包/分包及免除乙方责任条款，明确任何分包需书面同意且乙方承担连带责任。",
                )
            )

        if (
            _has_any(text, ["维保费", "维保服务费", "维护费"])
            and _has_any(text, ["工程完工", "完工", "竣工"])
            and _has_any(text, ["一年", "全年", "未来一年", "60万元", "600000"])
        ):
            risks.append(
                _risk(
                    "cash_flow_trap",
                    "HIGH",
                    "维保费被绑定到工程完工节点",
                    raw,
                    source,
                    "将维保费从工程完工结算中拆分，按月/季度或服务验收节点支付，并设置履约保证。",
                )
            )

        if (
            _has_any(text, ["2小时到场", "二小时到场", "两小时到场"])
            and _has_any(text, ["交通拥堵", "派单延迟", "系统派单", "第三方原因"])
        ):
            risks.append(
                _risk(
                    "liability_escape",
                    "MEDIUM",
                    "响应承诺后附加主观免责",
                    raw,
                    source,
                    "删除常规交通拥堵、内部派单延迟等免责事由，保留可客观证明的不可抗力。",
                )
            )

    for source, source_text in per_source.items():
        text = _compact(source_text)
        has_buyer_high_penalty = _has_any(
            text,
            ["日千分之五", "每日千分之五", "0.5%/日", "0.5％/日", "3%/日", "3％/日", "日化3%"],
        )
        high_penalty_only = _has_any(text, ["3%/日", "3％/日", "日化3%", "百分之三"])
        has_seller_fixed_penalty = bool(re.search(r"(延期|逾期|迟延).{0,30}(500元/天|500元每日|每日500元)", text))
        if has_buyer_high_penalty and has_seller_fixed_penalty:
            first_chunk = source_chunks[source][0]
            risks.append(
                _risk(
                    "penalty_asymmetry",
                    "HIGH",
                    "违约责任极端不对等",
                    source_text[:500],
                    _source_label(first_chunk),
                    "统一双方违约金计算方式或设置合理上限，避免一方按高比例计罚而另一方仅固定低额赔偿。",
                )
            )
        elif high_penalty_only:
            first_chunk = source_chunks[source][0]
            risks.append(
                _risk(
                    "excessive_penalty",
                    "HIGH",
                    "甲方逾期付款违约金过高",
                    source_text[:500],
                    _source_label(first_chunk),
                    "将日违约金调整到合理范围，并增加司法可调整条款，避免形成显失公平的高额违约金。",
                )
            )

        if (
            _has_any(text, ["最终验收款", "尾款", "结清尾款", "付清", "结清"])
            and not _has_any(text, ["质保金", "质量保证金", "质保期满"])
            and _has_any(text, ["100%", "100％", "百分之百", "50%最终验收款", "50％最终验收款"])
        ):
            first_chunk = source_chunks[source][0]
            risks.append(
                _risk(
                    "no_retention",
                    "MEDIUM",
                    "完工即付清且缺失质保金",
                    source_text[:500],
                    _source_label(first_chunk),
                    "保留5%-10%质保金或设置质保期满付款节点，避免验收后缺少质量整改抓手。",
                )
            )

    risks = _dedupe_risks(risks)
    return build_audit_result(risks)


def _dedupe_risks(risks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    out = []
    for item in risks:
        key = (item["category"], item["title"], item["source"])
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def build_audit_result(risks: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not risks:
        return {
            "risk_level": "LOW",
            "has_legal_risk": False,
            "hidden_traps": [],
            "audit_suggestion": "未发现明确高风险条款，建议仍由法务进行最终复核。",
            "risks": [],
        }

    rank = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}
    risk_level = max((r["level"] for r in risks), key=lambda x: rank.get(x, 0))
    suggestions = []
    for r in risks:
        if r["suggestion"] not in suggestions:
            suggestions.append(r["suggestion"])

    return {
        "risk_level": risk_level,
        "has_legal_risk": any(r["level"] in ("HIGH", "CRITICAL") for r in risks),
        "hidden_traps": [f"{r['title']}：{r['evidence']}" for r in risks],
        "audit_suggestion": "；".join(suggestions),
        "risks": risks,
    }


def audit_result_to_fields(audit: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    risks = audit.get("risks") or []
    sources = []
    for r in risks:
        src = str(r.get("source", "")).strip()
        if src and src not in sources:
            sources.append(src)

    traps = audit.get("hidden_traps") or []
    red_lines = [
        f"{r['title']}（{r['category']}）"
        for r in risks
        if r.get("level") in ("HIGH", "CRITICAL")
    ]
    risk_value = "\n".join(traps) if traps else "未发现明确高风险条款"

    return {
        "合同风险等级": {
            "field": "合同风险等级",
            "value": audit.get("risk_level", "LOW"),
            "confidence": 0.95,
            "source": "；".join(sources) or "审计规则",
            "context": risk_value[:500],
        },
        "合同特殊风险": {
            "field": "合同特殊风险",
            "value": risk_value,
            "confidence": 0.95 if traps else 0.6,
            "source": "；".join(sources) or "审计规则",
            "context": risk_value[:500],
        },
        "合规红线": {
            "field": "合规红线",
            "value": "；".join(red_lines) if red_lines else "未触发明确合规红线",
            "confidence": 0.95,
            "source": "；".join(sources) or "审计规则",
            "context": risk_value[:500],
        },
        "审计建议": {
            "field": "审计建议",
            "value": audit.get("audit_suggestion", ""),
            "confidence": 0.9,
            "source": "；".join(sources) or "审计规则",
            "context": risk_value[:500],
        },
    }


def audit_result_for_header(header: str, audit: Dict[str, Any]) -> Dict[str, Any] | None:
    """将审计结论映射到模板已有列，如备注/合规点/风险提示。"""
    fields = audit_result_to_fields(audit)
    if header in fields:
        return fields[header]

    normalized = str(header or "").strip()
    if not normalized:
        return None

    if any(k in normalized for k in ("风险", "隐患", "陷阱", "特殊条款")):
        return dict(fields["合同特殊风险"], field=header)
    if any(k in normalized for k in ("合规", "法律红线", "法规", "法务")):
        return dict(fields["合规红线"], field=header)
    if any(k in normalized for k in ("建议", "整改", "处理意见")):
        return dict(fields["审计建议"], field=header)
    if any(k in normalized for k in ("备注", "说明", "审计")):
        risks = audit.get("risks") or []
        level = audit.get("risk_level", "LOW")
        value = fields["合同特殊风险"]["value"]
        suggestion = fields["审计建议"]["value"]
        if risks:
            value = f"风险等级：{level}\n{value}\n审计建议：{suggestion}"
        return dict(fields["合同特殊风险"], field=header, value=value)
    return None


def analyze_cross_document_relations(chunks: List[TextChunk]) -> Dict[str, Dict[str, Any]]:
    """识别补充协议/变更协议/续签协议与原合同的关联关系。"""
    docs: Dict[str, str] = {}
    for chunk in chunks:
        docs.setdefault(chunk.source_file, "")
        docs[chunk.source_file] += "\n" + chunk.content

    infos: Dict[str, Dict[str, Any]] = {}
    for source, raw in docs.items():
        text = _compact(raw)
        contract_ids = _extract_contract_ids(raw)
        project = _extract_project_name(raw)
        amount = _extract_amount(raw)
        is_amendment = _has_any(text, ["补充协议", "变更协议", "续签协议", "追加协议", "增补协议"])
        related_ids = _extract_related_contract_ids(raw)
        infos[source] = {
            "source": source,
            "contract_ids": contract_ids,
            "primary_id": contract_ids[0] if contract_ids else "",
            "related_ids": related_ids,
            "project": project,
            "amount": amount,
            "is_amendment": is_amendment,
            "raw": raw,
        }

    rows: Dict[str, Dict[str, Any]] = {}
    for source, info in infos.items():
        parents = _find_parent_documents(info, infos)
        relation = "独立合同"
        decision = "按独立合同单独入账。"

        if info["is_amendment"] or parents:
            parent_names = [p["source"] for p in parents]
            parent_ids = [p["primary_id"] for p in parents if p.get("primary_id")]
            relation = (
                "补充/变更/续签协议"
                + (f"，关联原合同：{'、'.join(parent_names)}" if parent_names else "")
                + (f"，原合同编号：{'、'.join(parent_ids)}" if parent_ids else "")
            )
            if _has_any(_compact(info["raw"]), ["变更为", "调整为", "替换", "以本协议为准", "覆盖"]):
                decision = "建议以本协议字段覆盖原合同对应字段，并在台账保留原合同编号与变更依据。"
            elif _has_any(_compact(info["raw"]), ["追加", "增补", "增加", "另行支付", "新增"]):
                decision = "建议将本协议金额/范围与原合同累加，并保留补充协议来源。"
            else:
                decision = "建议与原合同合并展示；冲突字段以签署日期较新或明确写明“以本协议为准”的条款优先。"

        rows[source] = {
            "跨文档关联": {
                "field": "跨文档关联",
                "value": relation,
                "confidence": 0.85 if relation != "独立合同" else 0.65,
                "source": source,
                "context": info["raw"][:500],
            },
            "整合决策": {
                "field": "整合决策",
                "value": decision,
                "confidence": 0.85 if relation != "独立合同" else 0.65,
                "source": source,
                "context": info["raw"][:500],
            },
        }
    return rows


def _extract_contract_ids(text: str) -> List[str]:
    patterns = [
        r"[A-Z]{2,8}-\d{4}-[A-Z]{2,8}-\d{2,5}",
        r"[A-Z]{2,8}-\d{4}-\d{2,5}",
        r"合同编号[:：\s]*([A-Za-z0-9\-—]+)",
    ]
    found: List[str] = []
    for pat in patterns:
        for item in re.findall(pat, text):
            value = item if isinstance(item, str) else item[0]
            value = value.strip().replace("—", "-")
            if value and value not in found:
                found.append(value)
    return found


def _extract_related_contract_ids(text: str) -> List[str]:
    found: List[str] = []
    for pat in (
        r"(?:原合同|主合同|基础合同|前述合同|合同A|原采购合同).{0,20}(?:编号)?[:：\s]*([A-Za-z0-9\-—]+)",
        r"基于.{0,20}([A-Z]{2,8}-\d{4}-[A-Z]{2,8}-\d{2,5})",
    ):
        for item in re.findall(pat, text):
            value = item.strip().replace("—", "-")
            if value and value not in found:
                found.append(value)
    return found


def _extract_project_name(text: str) -> str:
    for pat in (
        r"项目名称[:：\s]*([^\n\r，。；;]{4,60})",
        r"合同名称[:：\s]*([^\n\r，。；;]{4,60})",
    ):
        m = re.search(pat, text)
        if m:
            return m.group(1).strip()
    return ""


def _extract_amount(text: str) -> float | None:
    m = re.search(r"(?:合同总金额|包干总价|总价|金额)[:：\s人民币¥]*([\d,]+(?:\.\d+)?)\s*(万元|元)?", text)
    if not m:
        return None
    value = float(m.group(1).replace(",", ""))
    if m.group(2) == "万元":
        value *= 10000
    return value


def _find_parent_documents(info: Dict[str, Any], infos: Dict[str, Dict[str, Any]]) -> List[Dict[str, Any]]:
    parents = []
    related_ids = set(info.get("related_ids") or [])
    for source, candidate in infos.items():
        if source == info["source"]:
            continue
        cand_ids = set(candidate.get("contract_ids") or [])
        if related_ids and related_ids.intersection(cand_ids):
            parents.append(candidate)
            continue
        if info.get("project") and candidate.get("project") and info["project"] == candidate["project"]:
            parents.append(candidate)
            continue
        if info.get("is_amendment") and cand_ids and not candidate.get("is_amendment"):
            # 文件名/正文中出现原合同编号时优先关联，否则不强行推断。
            if any(cid in info.get("raw", "") for cid in cand_ids):
                parents.append(candidate)
    return parents
