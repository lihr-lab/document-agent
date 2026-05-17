"""
端到端测试脚本
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from memory.shared_context import SharedContext
from agents.preprocessing_agent import PreprocessingAgent
from agents.extraction_agent import ExtractionAgent
from agents.filling_agent import FillingAgent
from config import settings
from tools.conflict_resolver import resolve_by_policy


def test_with_sample_data():
    """用示例数据测试完整流程"""
    context = SharedContext()

    # 模拟一些文本块（不需要真实文件）
    from memory.shared_context import TextChunk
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


if __name__ == "__main__":
    test_with_sample_data()
