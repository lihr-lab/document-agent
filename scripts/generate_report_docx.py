# -*- coding: utf-8 -*-
"""生成实验报告 Word 文档"""
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt


def set_doc_font(doc: Document, font_name: str = "宋体", font_size: int = 12):
    style = doc.styles["Normal"]
    style.font.name = font_name
    style.font.size = Pt(font_size)
    style._element.rPr.rFonts.set(qn("w:eastAsia"), font_name)


def add_table(doc: Document, headers: list, rows: list):
    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.style = "Table Grid"
    hdr = table.rows[0].cells
    for i, h in enumerate(headers):
        hdr[i].text = h
    for ri, row in enumerate(rows):
        for ci, val in enumerate(row):
            table.rows[ri + 1].cells[ci].text = str(val)
    doc.add_paragraph()


def main():
    out = Path(__file__).resolve().parent.parent.parent / "实验报告_基于多智能体协作的非结构化文档自主处理系统.docx"

    doc = Document()
    set_doc_font(doc)

    title = doc.add_heading("基于多智能体协作的非结构化文档自主处理系统", level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    sub = doc.add_paragraph("实验报告")
    sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.add_paragraph()

    # ========== 一 ==========
    doc.add_heading("一、实验目的与背景", level=1)
    doc.add_heading("1.1 实验目的", level=2)
    doc.add_paragraph(
        "本实验旨在设计并实现一套基于多智能体协作的非结构化文档自主处理系统，使系统能够："
        "主动理解 PDF、Word、扫描件等非结构化文档的语义内容；在目标表格模板约束下，"
        "自主判断关键信息的提取范围与策略；将抽取结果结构化存储，并自动回填至 Excel/CSV 台账模板；"
        "在多文档场景下具备跨文档信息整合与冲突仲裁能力，而非对单文档做被动、孤立的字段匹配。"
        "通过以「批量采购合同 → 结构化台账」为典型场景完成端到端验证，检验多智能体分工、"
        "共享记忆总线与 RAG+LLM 协同的工程可行性。"
    )
    doc.add_heading("1.2 研究背景与问题陈述", level=2)
    doc.add_paragraph(
        "在企业法务、采购、财务等场景中，大量业务信息仍以合同、协议、扫描件等形式存在。"
        "传统单模型+固定正则方案往往只能完成单文档、固定字段的抽取，缺乏按模板动态扩展字段、"
        "基于语义的相关段落召回（RAG）以及多来源候选值下的主动决策（仲裁）能力。"
        "多智能体协作将复杂任务分解为预处理、语义提取、表格填写三个阶段，各 Agent 职责单一、"
        "可独立演进；通过 SharedContext 共享记忆总线传递 TextChunk 与提取结果，符合关注点分离与管道化编排原则。"
    )
    add_table(
        doc,
        ["难点类别", "具体表现"],
        [
            ["格式异构", "PDF 原生文本、Word 段落+表格、扫描图像，解析链路不统一"],
            ["语义分散", "关键字段分布在正文、表格、页眉页脚，位置不固定"],
            ["跨文档冲突", "补充协议、修订稿对同一字段给出不同取值"],
            ["结构化成本高", "人工抄录 Excel 台账耗时、易错，难以规模化"],
        ],
    )
    doc.add_heading("1.3 实验环境", level=2)
    doc.add_paragraph(
        "开发语言：Python 3.x。核心依赖：PyMuPDF、python-docx、OpenCV、Tesseract、"
        "OpenAI 兼容 API（阿里云百炼 DashScope）、Flask、openpyxl、pandas。"
        "前端：静态 Web（web_fronted）+ Flask API（api_server.py，端口 5000）。"
        "大模型默认 qwen3.5-flash；向量模型 text-embedding-v1。"
        "NER 支持 spaCy / HanLP / 规则 hybrid。"
    )

    # ========== 二 ==========
    doc.add_heading("二、系统架构设计", level=1)
    doc.add_heading("2.1 总体架构", level=2)
    doc.add_paragraph(
        "系统采用三层智能体 + 工具层 + 共享记忆架构：用户上传多份合同与 Excel 模板 → "
        "Flask API / main.py 编排 → PreprocessingAgent → ExtractionAgent → FillingAgent → "
        "输出结果表.xlsx、structured.json、台账填写.xlsx。"
    )
    doc.add_heading("2.2 三个智能体的职责划分", level=2)

    doc.add_paragraph("（1）文档预处理智能体（PreprocessingAgent）", style="List Bullet")
    add_table(
        doc,
        ["输入格式", "处理策略"],
        [
            ["PDF 原生", "PyMuPDF 按页提取，按 CHUNK_SIZE 分块"],
            ["PDF 扫描件", "页均字符<20 则 OCR（OpenCV 预处理 + Tesseract）"],
            ["DOCX", "段落 + 表格单元格拼接"],
            ["图片", "直接 OCR"],
        ],
    )

    doc.add_paragraph("（2）信息提取智能体（ExtractionAgent）", style="List Bullet")
    doc.add_paragraph(
        "职责：RAG 语义检索、LLM 字段抽取、跨文档冲突仲裁。支持 direct/rag/hybrid 策略；"
        "小文档快速路径跳过 Embedding；批量 LLM 一次抽全表；多候选时调用仲裁 Prompt。"
        "工具：text-embedding-v1、ner_extractor（spaCy/HanLP/规则）、field_discovery（可选扩展列）。"
    )

    doc.add_paragraph("（3）表格填写智能体（FillingAgent）", style="List Bullet")
    doc.add_paragraph(
        "将 extraction_results 映射到 Excel 模板，支持 fill_template（合并一行）与 "
        "fill_multiple_documents（逐文档多行），并写入来源批注。"
    )

    doc.add_heading("2.3 交互流转与输出模式", level=2)
    add_table(
        doc,
        ["模式", "行为", "适用场景"],
        [
            ["separate（默认）", "每份合同独立抽取 → 一行/合同", "批量合同台账（推荐）"],
            ["merged", "多合同合并 chunk → 字段仲裁 → 一行总览", "多版本合成单一结论"],
        ],
    )

    doc.add_heading("2.4 主动决策与冲突仲裁", level=2)
    doc.add_paragraph(
        "流程：LLM 多来源输出候选数组 → 单候选且置信度≥0.6 直接采纳 → "
        "否则 LLM 仲裁（含 arbitration_reason、rejected_values）→ "
        "失败时 conflict_resolver 取最高置信度回退 → structured.json 完整落盘。"
    )

    # ========== 三 ==========
    doc.add_heading("三、核心技术与工具分析", level=1)
    doc.add_heading("3.1 RAG + 模板表头", level=2)
    doc.add_paragraph(
        "模板表头定义「要抽什么」，Embedding 按字段名语义召回 Top-K 文本块，"
        "LLM 在片段上做阅读理解式 JSON 抽取。长文档避免全文塞入上下文；短文档走快速路径。"
    )
    doc.add_heading("3.2 OCR", level=2)
    doc.add_paragraph(
        "扫描 PDF/图片无文本层时，PyMuPDF 无法直接提取；系统用页均字符启发式切换 OCR，"
        "经灰度、二值化、去噪后 Tesseract 识别（chi_sim+eng）。"
    )
    doc.add_heading("3.3 NER", level=2)
    doc.add_paragraph(
        "NER 作为 LLM 提示增强，不替代 LLM。规则层覆盖日期、金额、合同编号、公司名；"
        "模型层为 spaCy/HanLP；hybrid 合并且去重。默认整篇只跑一次 NER（EXTRACTION_NER_ONCE）。"
    )
    doc.add_heading("3.4 性能优化", level=2)
    doc.add_paragraph(
        "批量 Embedding、批量 LLM 全字段、并行逐字段、跳过 RAG 快速路径、Flash 模型、"
        "EXTRACTION_SKIP_NER 等，目标将短合同场景控制在约 1～2 分钟量级。"
    )

    # ========== 四 ==========
    doc.add_heading("四、实验过程与结果展示", level=1)
    doc.add_heading("4.1 实验场景", level=2)
    doc.add_paragraph(
        "上传 3 份测试采购合同（测试合同1～3.docx）及含表头"
        "「合同编号、甲方、合同金额、签订日期、乙方」的 Excel 模板；"
        "启动 api_server 与前端，配置 DASHSCOPE_API_KEY，选择混合提取策略，下载结果文件。"
    )
    doc.add_heading("4.2 预处理结果", level=2)
    add_table(
        doc,
        ["文件", "文本块数"],
        [
            ["测试合同1.docx", "3"],
            ["测试合同2.docx", "4"],
            ["测试合同3.docx", "3"],
            ["合计", "10"],
        ],
    )
    doc.add_heading("4.3 跨文档整合案例（merged 模式）", level=2)
    doc.add_paragraph(
        "以下为项目 outputs/20260515_154540_681870_structured.json 中的仲裁结果摘要："
    )
    add_table(
        doc,
        ["字段", "最终取值", "仲裁要点"],
        [
            ["甲方", "上海智远机器人有限公司", "合同2 含「甲方（盖章）」形式要件"],
            ["合同金额", "490,000.00 元", "合同2 正文直接声明，置信度 0.95"],
            ["签订日期", "2026 年 5 月 20 日", "合同3 版本较新"],
            ["乙方", "东莞高科精密模具有限公司", "合同2 盖章终稿优先"],
            ["合同编号", "CG-2026-BJ-112", "结合文档序号与格式一致性"],
        ],
    )
    doc.add_paragraph("合并模式单行台账示意：")
    add_table(
        doc,
        ["文件名", "合同编号", "甲方", "合同金额", "签订日期", "乙方", "文本块数"],
        [
            [
                "合并结果(3个文档)",
                "CG-2026-BJ-112",
                "上海智远机器人有限公司",
                "490,000.00 元",
                "2026 年 5 月 20 日",
                "东莞高科精密模具有限公司",
                "10",
            ],
        ],
    )
    doc.add_heading("4.4 逐份模式台账（separate，推荐）", level=2)
    add_table(
        doc,
        ["文件名", "合同编号", "甲方", "合同金额", "签订日期", "乙方"],
        [
            [
                "测试合同1.docx",
                "CG-2026-SH-045",
                "北京云图科技有限公司",
                "1,105,000.00 元",
                "2026 年 5 月 6 日",
                "深圳鑫达电子元器件有限公司",
            ],
            [
                "测试合同2.docx",
                "CG-2026-SH-088",
                "上海智远机器人有限公司",
                "490,000.00 元",
                "2026 年 5 月 15 日",
                "东莞高科精密模具有限公司",
            ],
            [
                "测试合同3.docx",
                "CG-2026-BJ-112",
                "上海宏远科技有限公司",
                "（按正文抽取）",
                "2026 年 5 月 20 日",
                "杭州智芯物联网技术有限公司",
            ],
        ],
    )

    # ========== 五 ==========
    doc.add_heading("五、实验总结与心得", level=1)
    doc.add_heading("5.1 优点", level=2)
    doc.add_paragraph(
        "模块化：三 Agent 可独立测试；可解释性：日志+仲裁理由+Excel 批注；"
        "策略可配置：RAG/直抽/合并逐份/NER/模型；贴合合同台账业务场景。"
    )
    doc.add_heading("5.2 不足与改进", level=2)
    add_table(
        doc,
        ["问题", "改进思路"],
        [
            ["依赖云端 LLM", "支持本地开源模型"],
            ["仲裁额外调用", "规则优先，仅高冲突字段仲裁"],
            ["OCR 复杂版式", "接入 PaddleOCR 或版面分析"],
            ["分块未完全重叠", "实现 CHUNK_OVERLAP 滑动窗口"],
        ],
    )
    doc.add_heading("5.3 心得", level=2)
    doc.add_paragraph(
        "模板是「自主范围」的锚点；跨文档仲裁与 source 标注使系统具备在多证据间做选择的行为特征；"
        "性能与质量需通过批量 LLM、快速路径、Flash 模型等可配置折中。"
        "本系统基本满足三智能体、RAG、NER、OCR、跨文档整合与台账生成的课程要求。"
    )

    doc.add_heading("附录：主要模块对照", level=1)
    add_table(
        doc,
        ["模块", "路径"],
        [
            ["预处理智能体", "agents/preprocessing_agent.py"],
            ["提取智能体", "agents/extraction_agent.py"],
            ["填写智能体", "agents/filling_agent.py"],
            ["共享记忆", "memory/shared_context.py"],
            ["Prompt", "config/prompts.py"],
            ["Web API", "api_server.py"],
            ["前端", "web_fronted/"],
        ],
    )

    doc.save(out)
    print(f"已生成: {out}")


if __name__ == "__main__":
    main()
