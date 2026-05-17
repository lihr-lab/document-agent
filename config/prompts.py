# 字段提取 Prompt 模板
EXTRACTION_PROMPT = """你是一个专业的文档信息提取专家。请根据以下信息完成字段提取。

## 目标字段
需要提取的字段名：{field_name}

## 文档内容
以下是从文档中检索到的相关段落：
{document_chunks}

## 任务要求
1. 从上述文档内容中提取字段"{field_name}"对应的值；段落已标注【来源文件】，source 必须与之一致。
2. 如果文档中没有明确提到该字段，请返回 "NOT_FOUND"
3. 如果提取的值不确定，请标注置信度（0-1之间的浮点数）
4. **跨文档场景**：若同一字段在多个来源文件中出现**不同**的有效取值，必须输出 **JSON 数组**，每个元素对应一个来源，便于系统仲裁；若全文档仅有一个取值，输出单个 JSON 对象即可。
5. 输出格式必须是严格的JSON（单个对象或对象数组），不要包含其他文字

单个取值时：
{{
    "field": "{field_name}",
    "value": "提取到的值",
    "confidence": 0.9,
    "source": "来源文件名",
    "context": "包含该值的原始句子"
}}

多个取值时（数组）：
[
  {{"field": "{field_name}", "value": "甲值", "confidence": 0.85, "source": "合同A.pdf", "context": "..."}},
  {{"field": "{field_name}", "value": "乙值", "confidence": 0.8, "source": "补充协议B.pdf", "context": "..."}}
]
"""

# 冲突仲裁 Prompt 模板
ARBITRATION_PROMPT = """你是一个专业的文档信息审核专家。同一个字段"{field_name}"在多份文档中出现了不同的值，请进行仲裁决策。

## 候选值列表
{candidates}

## 仲裁因素
请综合以下因素做出判断：
1. 文档版本（草稿 vs 终稿 vs 补充协议）
2. 文档日期（越新越可信）
3. 文档来源可靠性
4. 数值的上下文合理性

## 任务要求
1. 从候选值中选择最可信的一个值
2. 给出明确的仲裁理由
3. 输出格式必须是严格的JSON

输出格式：
{{
    "field": "{field_name}",
    "final_value": "最终选定的值",
    "confidence": 0.95,
    "arbitration_reason": "选择该值的详细理由",
    "rejected_values": ["被淘汰的值1", "被淘汰的值2"]
}}
"""

# 多值字段合并 Prompt
MERGE_PROMPT = """你是一个文档信息整合专家。请对字段"{field_name}"的多个值进行合并去重。

## 待合并的值列表
{values}

## 任务要求
1. 去除重复的值
2. 保留所有不重复的有效值
3. 用中文分号"；"将多个值连接
4. 输出JSON格式

输出格式：
{{
    "field": "{field_name}",
    "merged_value": "值1；值2；值3",
    "original_count": 5,
    "merged_count": 3,
    "removed_duplicates": ["重复值1", "重复值2"]
}}
"""

# 批量字段提取 Prompt
BATCH_EXTRACTION_PROMPT = """你是一个专业的文档信息提取专家。请根据以下信息一次性提取多个字段。

## 目标字段
需要提取的字段名列表：{headers_json}

## 文档内容
以下是从文档中检索到的相关段落：
{document_chunks}

## 任务要求
1. 针对字段列表中的每一个字段，提取最符合文档内容的值。
2. 如果某个字段在文档中没有明确提到，请返回 "NOT_FOUND"。
3. 如果提取结果不确定，请给出置信度（0-1 之间的浮点数）。
4. 输出必须是严格的 JSON 对象，key 为字段名，value 可以是字符串、对象或数组。
5. 不要输出任何解释性文字。

输出示例：
{{
    "合同编号": {{"field": "合同编号", "value": "HT-2024-001", "confidence": 0.95, "source": "合同A.pdf", "context": "..."}},
    "甲方": {{"field": "甲方", "value": "科技有限公司", "confidence": 0.9, "source": "合同A.pdf", "context": "..."}},
    "合同金额": "¥1,200,000元",
    "签订日期": [
        {{"field": "签订日期", "value": "2024年3月1日", "confidence": 0.8, "source": "草稿.pdf", "context": "..."}},
        {{"field": "签订日期", "value": "2024年3月15日", "confidence": 0.95, "source": "终稿.pdf", "context": "..."}}
    ]
}}
"""