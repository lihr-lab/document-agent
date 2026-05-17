"""
主程序入口：端到端文档理解与信息提取
"""
import os
import sys

from memory.shared_context import SharedContext
from agents.preprocessing_agent import PreprocessingAgent
from agents.extraction_agent import ExtractionAgent
from agents.filling_agent import FillingAgent
from config.settings import INPUT_DIR, TEMPLATE_DIR


def main():
    # Step 0: 初始化共享记忆
    context = SharedContext()

    # Step 1: 获取输入文件
    input_files = get_input_files()
    if not input_files:
        print("❌ 没有找到待处理的文档，请将文件放入 data/input/ 目录")
        return

    print(f"\n📄 发现 {len(input_files)} 个待处理文件：")
    for f in input_files:
        print(f"   - {os.path.basename(f)}")

    # Step 2: 文档预处理（Agent 1）
    print("\n🔍 Step 1: 文档预处理...")
    preprocessor = PreprocessingAgent(context)
    for file_path in input_files:
        chunks = preprocessor.process(file_path)
        print(f"   ✅ {os.path.basename(file_path)} → {len(chunks)} 个文本块")

    # Step 3: 获取模板并解析表头
    template_path = get_template_path()
    if not template_path:
        print("❌ 没有找到目标表格模板，请将模板放入 data/templates/ 目录")
        return

    headers = read_template_headers(template_path)
    if not headers:
        print("❌ 模板表头为空")
        return
    print(f"\n📋 模板表头：{headers}")

    # Step 4: 信息提取（Agent 2）
    print("\n🤖 Step 2: 信息提取...")
    extractor = ExtractionAgent(context)
    results = extractor.extract_fields(headers, input_files)

    for field, result in results.items():
        value = result.get("final_value", result.get("value", "N/A"))
        if isinstance(value, list):
            value = value[0].get("value", "N/A") if value else "N/A"
        print(f"   📝 {field}: {value}")

    # Step 5: 表格填写（Agent 3）
    print("\n📊 Step 3: 表格填写...")
    filler = FillingAgent(context)

    # 判断单文档还是多文档
    if len(input_files) == 1:
        output_path = filler.fill_template(template_path, "output.xlsx")
    else:
        output_path = filler.fill_multiple_documents(template_path, "merged_output.xlsx")

    print(f"\n✅ 完成！输出文件：{output_path}")

    # Step 6: 打印日志
    if context.has_errors():
        print("\n⚠️ 处理过程中出现以下问题：")
        for err in context.get_errors():
            print(f"   - {err}")

    print("\n📋 处理日志：")
    for log in context.get_logs():
        print(f"   [{log['action']}] {log['detail']}")


def get_input_files() -> list:
    """获取输入目录下的所有文档文件"""
    os.makedirs(INPUT_DIR, exist_ok=True)
    supported_ext = ['.pdf', '.docx', '.doc', '.png', '.jpg', '.jpeg', '.tiff', '.bmp']
    files = []
    for f in os.listdir(INPUT_DIR):
        ext = os.path.splitext(f)[1].lower()
        if ext in supported_ext:
            files.append(os.path.join(INPUT_DIR, f))
    return files


def get_template_path() -> str:
    """获取模板文件路径"""
    os.makedirs(TEMPLATE_DIR, exist_ok=True)
    for f in os.listdir(TEMPLATE_DIR):
        if f.endswith('.xlsx') and not f.startswith('~'):
            return os.path.join(TEMPLATE_DIR, f)
    return ""


def read_template_headers(template_path: str) -> list:
    """读取模板第一行表头"""
    from openpyxl import load_workbook
    wb = load_workbook(template_path)
    ws = wb.active
    headers = []
    for col in range(1, ws.max_column + 1):
        val = ws.cell(row=1, column=col).value
        if val:
            headers.append(str(val).strip())
    wb.close()
    return headers


if __name__ == "__main__":
    main()