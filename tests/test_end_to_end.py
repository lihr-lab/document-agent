"""
端到端测试脚本
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from memory.shared_context import SharedContext, TextChunk
from agents.preprocessing_agent import PreprocessingAgent
from agents.extraction_agent import ExtractionAgent
from agents.filling_agent import FillingAgent
from config import settings
from tools.conflict_resolver import resolve_by_policy
from tools.contract_auditor import (
    analyze_cross_document_relations,
    audit_contract_chunks,
    audit_result_for_header,
    audit_result_to_fields,
)


def test_with_sample_data():
    """用示例数据测试完整流程"""
    context = SharedContext()

    # 模拟一些文本块（不需要真实文件）
    context.add_chunks([
        TextChunk(
            content="合同编号：HT-2024-001\n甲方：科技有限公司\n合同总金额：¥1,200,000元\n签订日期：2024年3月15日",
            source_file="采购合同_终稿.pdf",
            page_number=1,
            chunk_index=0
        ),
        TextChunk(
            content="合同暂定金额为人民币100万元，最终以实际结算为准。签订日期为2024年3月1日。",
            source_file="采购合同_草稿.pdf",
            page_number=1,
            chunk_index=0
        ),
    ])

    # 模拟模板表头
    headers = ["合同编号", "甲方", "合同金额", "签订日期", "乙方"]

    # Agent 2 提取
    extractor = ExtractionAgent(context)
    results = extractor.extract_fields(headers, ["test.pdf"])

    print("提取结果：")
    for field, result in results.items():
        print(f"  {field}: {result.get('value', result.get('final_value', 'N/A'))}")

    # Agent 3 填写（不依赖实际模板文件）
    print("\n提取完成，如需测试完整写入功能，请放入真实模板文件到 data/templates/")


def test_preprocessing_chunk_overlap_uses_runtime_settings():
    """分块大小/重叠应读取运行时配置，支撑前端滑块生效。"""
    context = SharedContext()
    preprocessor = PreprocessingAgent(context)

    old_size = settings.CHUNK_SIZE
    old_overlap = settings.CHUNK_OVERLAP
    try:
        settings.CHUNK_SIZE = 10
        settings.CHUNK_OVERLAP = 3
        chunks = preprocessor._split_text("abcdefghij12345", "demo.docx", 1)
        assert [c.content for c in chunks] == ["abcdefghij", "hij12345"]
    finally:
        settings.CHUNK_SIZE = old_size
        settings.CHUNK_OVERLAP = old_overlap


def test_conflict_resolver_prefers_latest_or_formal_source():
    candidates = [
        {
            "field": "合同金额",
            "value": "100万元",
            "confidence": 0.95,
            "source": "采购合同_草稿.docx",
            "context": "签订日期：2026年5月1日，合同金额100万元",
        },
        {
            "field": "合同金额",
            "value": "120万元",
            "confidence": 0.9,
            "source": "采购合同_终稿.docx",
            "context": "签订日期：2026年5月10日，合同金额120万元",
        },
    ]

    resolved = resolve_by_policy("合同金额", candidates)
    assert resolved["value"] == "120万元"


def test_conflict_resolver_merges_multi_value_fields():
    candidates = [
        {"field": "服务范围", "value": "安装调试", "confidence": 0.8, "source": "A.docx"},
        {"field": "服务范围", "value": "培训支持", "confidence": 0.8, "source": "B.docx"},
        {"field": "服务范围", "value": "安装调试", "confidence": 0.7, "source": "C.docx"},
    ]

    resolved = resolve_by_policy("服务范围", candidates)
    assert resolved["value"] == "安装调试；培训支持"


def test_contract_auditor_detects_hidden_traps():
    chunks = [
        TextChunk(
            content=(
                "甲方逾期付款按日千分之五支付违约金，乙方延期交货仅固定赔偿500元/天。"
                "乙方必须在收到首笔预付款前开具100%全额发票。"
                "严重故障时可指派实习生或第三方网络维护人员到场。"
            ),
            source_file="测试合同3.docx",
            page_number=1,
            chunk_index=0,
        ),
        TextChunk(
            content=(
                "不可抗力包括原材料暴涨30%及关键技工离职。"
                "连续无故障运行2小时且合格率95%即视为最终验收通过。"
            ),
            source_file="测试合同4.docx",
            page_number=1,
            chunk_index=0,
        ),
        TextChunk(
            content=(
                "乙方有权在不通知甲方的情况下，将特种专业工程分包或转让，"
                "法律责任由第三方承担。工程完工后甲方一次性支付未来一年维保费60万元。"
            ),
            source_file="测试合同5.docx",
            page_number=1,
            chunk_index=0,
        ),
    ]

    audit = audit_contract_chunks(chunks)
    fields = audit_result_to_fields(audit)
    risk_text = fields["合同特殊风险"]["value"]

    assert audit["risk_level"] == "CRITICAL"
    assert "发票超前开具风险" in risk_text
    assert "违约责任极端不对等" in risk_text
    assert "不可抗力范围被恶意扩大" in risk_text
    assert "工业验收标准过低" in risk_text
    assert "疑似违法转包/分包" in risk_text
    assert "维保费被绑定到工程完工节点" in risk_text

    remark = audit_result_for_header("备注", audit)
    assert remark is not None
    assert "风险等级：CRITICAL" in remark["value"]


def test_cross_document_relation_detects_amendment():
    chunks = [
        TextChunk(
            content="合同编号：CG-2026-AUTO-099\n项目名称：新能源汽车产线自动化升级项目\n合同总金额：4700000元",
            source_file="测试合同2.docx",
            page_number=1,
            chunk_index=0,
        ),
        TextChunk(
            content=(
                "补充协议\n原合同编号：CG-2026-AUTO-099\n"
                "项目名称：新能源汽车产线自动化升级项目\n新增视觉检测模块，追加金额300000元，以本协议为准。"
            ),
            source_file="测试合同4.docx",
            page_number=1,
            chunk_index=0,
        ),
    ]

    relations = analyze_cross_document_relations(chunks)
    relation = relations["测试合同4.docx"]["跨文档关联"]["value"]
    decision = relations["测试合同4.docx"]["整合决策"]["value"]

    assert "补充/变更/续签协议" in relation
    assert "测试合同2.docx" in relation
    assert "覆盖" in decision or "累加" in decision or "合并" in decision


if __name__ == "__main__":
    test_with_sample_data()
