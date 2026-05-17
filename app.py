"""
文档理解与信息提取智能体 —— 批量处理版
完全适配现有的 ExtractionAgent
"""
import os
import sys
import streamlit as st
import pandas as pd
from pathlib import Path
from datetime import datetime

# 确保项目根目录在 sys.path 中
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from memory.shared_context import SharedContext
from agents.preprocessing_agent import PreprocessingAgent
from agents.extraction_agent import ExtractionAgent
from agents.filling_agent import FillingAgent
from config.settings import INPUT_DIR, OUTPUT_DIR, TEMPLATE_DIR

st.set_page_config(
    page_title="文档理解智能体",
    page_icon="📄",
    layout="wide"
)

st.title("📄 文档理解与信息提取智能体")
st.caption("批量处理合同、发票等文档，自动提取关键信息到 Excel 台账")

# ========== 侧边栏 ==========
with st.sidebar:
    st.header("📤 上传文件")

    # 批量上传文档
    uploaded_files = st.file_uploader(
        "批量上传文档（PDF、DOCX、图片）",
        type=["pdf", "docx", "doc", "png", "jpg", "jpeg"],
        accept_multiple_files=True,
        key="doc_uploader"
    )

    if uploaded_files:
        st.success(f"✅ 已上传 {len(uploaded_files)} 个文档")
        for f in uploaded_files:
            file_size = f.size / 1024
            st.write(f"• {f.name} ({file_size:.1f} KB)")

    st.divider()

    # 上传模板
    uploaded_template = st.file_uploader(
        "上传 Excel 模板（第一行为字段名）",
        type=["xlsx", "xls"],
        key="template_uploader"
    )

    if uploaded_template:
        st.success(f"✅ 模板已上传：{uploaded_template.name}")

    st.divider()

    # 配置选项
    st.header("⚙️ 配置")

    chunk_size = st.slider(
        "文本分块大小",
        min_value=500,
        max_value=2000,
        value=1000,
        step=100,
        help="每块文本的字符数"
    )

    chunk_overlap = st.slider(
        "分块重叠",
        min_value=0,
        max_value=500,
        value=200,
        step=50
    )

    top_k = st.slider(
        "检索文档块数",
        min_value=1,
        max_value=10,
        value=5,
        help="RAG 检索时返回的相关文档块数"
    )

    include_metadata = st.checkbox("包含文档元数据", value=True, help="添加文件名、处理时间等")

# ========== 主区域 ==========
# 显示模板表头预览
if uploaded_template:
    from openpyxl import load_workbook
    import tempfile

    with tempfile.NamedTemporaryFile(delete=False, suffix='.xlsx') as tmp:
        tmp.write(uploaded_template.getbuffer())
        tmp_path = tmp.name

    wb = load_workbook(tmp_path)
    ws = wb.active
    headers = []
    for col in range(1, ws.max_column + 1):
        val = ws.cell(row=1, column=col).value
        if val:
            headers.append(str(val).strip())
    wb.close()
    os.unlink(tmp_path)

    col1, col2 = st.columns(2)
    with col1:
        st.metric("待处理文档数", len(uploaded_files) if uploaded_files else 0)
    with col2:
        st.metric("待提取字段数", len(headers))

    with st.expander("📋 字段列表"):
        for i, h in enumerate(headers, 1):
            st.write(f"{i}. {h}")

st.divider()

# ========== 运行按钮 ==========
run_button = st.button(
    "🚀 开始批量提取",
    type="primary",
    use_container_width=True,
    disabled=not (uploaded_files and uploaded_template)
)

# ========== 处理逻辑 ==========
if run_button and uploaded_files and uploaded_template:
    # 创建进度显示
    progress_bar = st.progress(0.0)  # 初始化为 0.0
    status_text = st.empty()
    result_placeholder = st.empty()

    try:
        # 更新配置
        from config import settings
        settings.CHUNK_SIZE = chunk_size
        settings.CHUNK_OVERLAP = chunk_overlap
        settings.TOP_K_RETRIEVAL = top_k

        # 创建目录
        os.makedirs(INPUT_DIR, exist_ok=True)
        os.makedirs(OUTPUT_DIR, exist_ok=True)
        os.makedirs(TEMPLATE_DIR, exist_ok=True)

        # 保存模板
        template_path = os.path.join(TEMPLATE_DIR, uploaded_template.name)
        with open(template_path, "wb") as f:
            f.write(uploaded_template.getbuffer())

        # 保存所有文档
        status_text.text("📁 保存上传文件...")
        progress_bar.progress(0.05)  # 5%

        saved_files = []
        for i, uploaded_file in enumerate(uploaded_files):
            file_path = os.path.join(INPUT_DIR, uploaded_file.name)
            with open(file_path, "wb") as f:
                f.write(uploaded_file.getbuffer())
            saved_files.append(file_path)
            # 进度：5% - 15%
            progress = 0.05 + (i / len(uploaded_files)) * 0.1
            progress_bar.progress(progress)

        # ========== 批量处理 ==========
        all_results = []
        all_chunks_info = []

        for idx, file_path in enumerate(saved_files):
            # 更新状态
            # 进度：15% - 95%
            progress = 0.15 + (idx / len(saved_files)) * 0.8
            progress_bar.progress(progress)
            status_text.text(f"📄 处理文档 {idx+1}/{len(saved_files)}：{os.path.basename(file_path)}")

            # 为每个文档创建独立的 SharedContext
            doc_context = SharedContext()

            # Step 1: 预处理
            status_text.text(f"  🔍 预处理：{os.path.basename(file_path)}")
            preprocessor = PreprocessingAgent(doc_context)
            chunks = preprocessor.process(file_path)
            all_chunks_info.append({
                'file': os.path.basename(file_path),
                'chunks': len(chunks)
            })

            # Step 2: 提取字段
            status_text.text(f"  🤖 提取字段：{os.path.basename(file_path)}")
            extractor = ExtractionAgent(doc_context)

            # 调用你的 extract_fields 方法
            result = extractor.extract_fields(headers, [os.path.basename(file_path)])

            # 整理结果
            doc_result = {}
            for field, field_data in result.items():
                if isinstance(field_data, dict):
                    doc_result[field] = field_data.get('value', 'ERROR')
                else:
                    doc_result[field] = str(field_data)

            # 添加元数据
            if include_metadata:
                doc_result['_文件名'] = os.path.basename(file_path)
                doc_result['_文本块数'] = len(chunks)
                doc_result['_处理时间'] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            all_results.append(doc_result)

            # 显示当前文档的提取结果（可选）
            with st.expander(f"📄 {os.path.basename(file_path)} 提取结果"):
                for field, value in doc_result.items():
                    if not field.startswith('_'):
                        # 限制显示长度
                        display_value = str(value)[:200] + "..." if len(str(value)) > 200 else value
                        st.write(f"**{field}**: {display_value}")

        # Step 3: 生成输出文件
        status_text.text("📊 生成 Excel 表格...")
        progress_bar.progress(0.98)  # 98%

        # 创建 DataFrame
        df = pd.DataFrame(all_results)

        # 重新排列列（元数据放在最后）
        metadata_cols = ['_文件名', '_文本块数', '_处理时间'] if include_metadata else []
        content_cols = [col for col in df.columns if col not in metadata_cols]
        # 只保留实际存在的列
        content_cols = [col for col in content_cols if col in df.columns]
        metadata_cols = [col for col in metadata_cols if col in df.columns]
        df = df[content_cols + metadata_cols]

        # 保存文件
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_filename = f"批量提取结果_{timestamp}.xlsx"
        output_path = os.path.join(OUTPUT_DIR, output_filename)

        with pd.ExcelWriter(output_path, engine='openpyxl') as writer:
            df.to_excel(writer, sheet_name='提取结果', index=False)

            # 添加统计信息
            stats_df = pd.DataFrame({
                '统计项': ['处理文档数', '提取字段数', '处理时间', '总文本块数'],
                '数值': [
                    len(saved_files),
                    len(headers),
                    datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    sum([c['chunks'] for c in all_chunks_info])
                ]
            })
            stats_df.to_excel(writer, sheet_name='统计信息', index=False)

            # 添加文档信息
            info_df = pd.DataFrame(all_chunks_info)
            info_df.to_excel(writer, sheet_name='文档信息', index=False)

        progress_bar.progress(1.0)  # 100%
        status_text.text("✅ 处理完成！")

        # ========== 显示结果 ==========
        with result_placeholder.container():
            st.success(f"🎉 批量处理完成！共处理 {len(saved_files)} 个文档，提取 {len(headers)} 个字段")

            # 计算成功率
            success_count = 0
            total_cells = len(saved_files) * len(headers)
            for result in all_results:
                for field in headers:
                    val = result.get(field, '')
                    if val and 'ERROR' not in str(val) and 'NOT_FOUND' not in str(val):
                        success_count += 1
            success_rate = (success_count / total_cells * 100) if total_cells > 0 else 0

            # 指标卡片
            col1, col2, col3, col4 = st.columns(4)
            with col1:
                st.metric("处理文档数", len(saved_files))
            with col2:
                st.metric("提取字段数", len(headers))
            with col3:
                st.metric("总文本块数", sum([c['chunks'] for c in all_chunks_info]))
            with col4:
                st.metric("提取成功率", f"{success_rate:.1f}%")

            # 表格预览
            st.subheader("📊 提取结果预览")
            st.dataframe(df, use_container_width=True, height=400)

            # 下载按钮
            col1, col2, col3 = st.columns([1, 2, 1])
            with col2:
                with open(output_path, "rb") as f:
                    st.download_button(
                        label="⬇️ 下载 Excel 表格",
                        data=f,
                        file_name=output_filename,
                        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        type="primary",
                        use_container_width=True
                    )

        # 显示错误日志（如果有）
        # 注意：由于每个文档独立 context，这里简化处理
        st.info("💡 提示：详细信息请查看控制台输出或 data/output 目录下的结果文件")

    except Exception as e:
        st.error(f"❌ 处理失败：{str(e)}")
        import traceback
        st.code(traceback.format_exc())

    finally:
        # 不清理进度条和状态，让用户看到最终结果
        pass

elif run_button:
    if not uploaded_files:
        st.warning("请先在左侧上传文档文件")
    if not uploaded_template:
        st.warning("请先在左侧上传模板文件")

# ========== 使用说明 ==========
with st.expander("📖 使用说明"):
    st.markdown("""
    ### 🚀 快速开始
    1. **上传文档**：支持 PDF、Word、图片，可批量上传
    2. **上传模板**：Excel 模板，第一行填写字段名
    3. **配置参数**：调整分块大小、检索数量等
    4. **开始提取**：点击按钮自动处理
    
    ### 📝 模板示例
    创建一个 Excel 文件，第一行填写要提取的字段：
    
    | 合同编号 | 甲方 | 合同金额 | 签订日期 | 乙方 |
    |---------|------|---------|---------|------|
    
    ### ⚠️ 注意事项
    - 确保 API Key 有效且账户不欠费
    - 大型文档处理可能需要较长时间
    - 结果会保存到 `data/output/` 目录
    - 每个文档独立处理，互不影响
    """)