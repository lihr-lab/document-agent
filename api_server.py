"""
Flask API 服务器 - 连接前端和文档提取智能体
"""
import os
import sys
import json
import tempfile
from pathlib import Path
from datetime import datetime
from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
import pandas as pd

# 添加项目根目录到路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from typing import Any, Dict, List

from memory.shared_context import SharedContext
from agents.preprocessing_agent import PreprocessingAgent
from agents.extraction_agent import ExtractionAgent
from agents.filling_agent import FillingAgent
from config import settings
from tools.field_discovery import suggest_additional_fields, merge_header_lists
from tools.contract_auditor import (
    AUTO_HEADERS,
    CROSS_DOC_HEADERS,
    analyze_cross_document_relations,
)

app = Flask(__name__)
CORS(app)

# 配置
UPLOAD_FOLDER = Path(__file__).parent / 'uploads'
OUTPUT_FOLDER = Path(__file__).parent / 'outputs'
UPLOAD_FOLDER.mkdir(exist_ok=True)
OUTPUT_FOLDER.mkdir(exist_ok=True)

# 存储处理状态
processing_status = {}


def _extract_display_value(field_data):
    """统一处理提取结果结构，输出可展示值。"""
    if isinstance(field_data, dict):
        return field_data.get("final_value", field_data.get("value", ""))
    if isinstance(field_data, list):
        if not field_data:
            return ""
        first = field_data[0]
        if isinstance(first, dict):
            return first.get("final_value", first.get("value", ""))
        return str(first)
    return str(field_data)


def _save_dataframe(df: pd.DataFrame, output_base: Path, file_format: str) -> Path:
    """按指定格式保存结果文件。"""
    if file_format == "csv":
        output_path = output_base.with_suffix(".csv")
        df.to_csv(output_path, index=False, encoding="utf-8-sig")
        return output_path

    output_path = output_base.with_suffix(".xlsx")
    df.to_excel(output_path, index=False)
    return output_path


def _ensure_audit_headers(headers: List[str], enabled: bool = True) -> List[str]:
    """默认补充审计字段，确保模板没写风险列时也能主动报警。"""
    if not enabled:
        return headers
    out = list(headers)
    for h in AUTO_HEADERS:
        if h not in out:
            out.append(h)
    return out


def _prepare_cross_document_relations(files: List[str]) -> Dict[str, Dict[str, Any]]:
    """预扫描整批文件，识别补充/变更/续签协议与原合同关系。"""
    context = SharedContext()
    preprocessor = PreprocessingAgent(context)
    for file_path in files:
        preprocessor.process(file_path)
    return analyze_cross_document_relations(context.get_chunks())


@app.route('/api/upload', methods=['POST'])
def upload_files():
    """上传文档和模板"""
    try:
        # 创建会话ID
        session_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        session_folder = UPLOAD_FOLDER / session_id
        session_folder.mkdir(exist_ok=True)

        # 保存文档
        files = request.files.getlist('files')
        saved_files = []
        for file in files:
            file_path = session_folder / file.filename
            file.save(file_path)
            saved_files.append(str(file_path))

        # 保存模板
        template = request.files.get('template')
        template_path = None
        if template:
            template_path = session_folder / template.filename
            template.save(template_path)
            template_path = str(template_path)

        # 读取模板表头
        headers = []
        if template_path:
            df = pd.read_excel(template_path)
            headers = df.columns.tolist()

        # 存储会话信息
        processing_status[session_id] = {
            'files': saved_files,
            'template': template_path,
            'headers': headers,
            'status': 'uploaded'
        }

        return jsonify({
            'success': True,
            'session_id': session_id,
            'file_count': len(saved_files),
            'headers': headers
        })

    except Exception as e:
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/process/<session_id>', methods=['POST'])
def process_documents(session_id):
    """处理文档提取"""
    try:
        session_info = processing_status.get(session_id)
        if not session_info:
            return jsonify({'success': False, 'error': 'Session not found'}), 404

        # 获取配置
        config = request.json or {}

        # 更新配置
        settings.CHUNK_SIZE = int(config.get('chunk_size', 1000))
        settings.CHUNK_OVERLAP = int(config.get('chunk_overlap', 200))
        settings.TOP_K_RETRIEVAL = int(config.get('top_k', 5))
        settings.CONFIDENCE_THRESHOLD = float(config.get('confidence_threshold', 0.6))
        settings.LLM_MODEL = config.get('llm_model', settings.LLM_MODEL)

        extraction_method = config.get('extraction_method', 'hybrid')
        output_mode = config.get('output_mode', config.get('output_format', 'separate'))
        file_format = config.get('file_format', 'xlsx').lower()
        if file_format not in ['xlsx', 'csv']:
            file_format = 'xlsx'

        headers = list(session_info['headers'])
        if not headers:
            return jsonify({'success': False, 'error': '模板表头为空，无法提取'}), 400
        headers = _ensure_audit_headers(
            headers,
            enabled=bool(config.get('enable_contract_audit', True)),
        )
        session_info['headers'] = headers
        processing_status[session_id]['headers'] = headers

        expand_discovery = bool(config.get('expand_fields_with_discovery'))

        # 处理文档：支持 merged(跨文档整合) 与 separate(逐文档输出)
        all_results = []
        field_details: Dict[str, Any] = {}
        all_errors: List[str] = []
        all_logs: List[Dict[str, Any]] = []
        shared_context = None
        cross_doc_relations: Dict[str, Dict[str, Any]] = {}

        if output_mode == 'merged':
            shared_context = SharedContext()
            preprocessor = PreprocessingAgent(shared_context)
            for idx, file_path in enumerate(session_info['files'], 1):
                preprocessor.process(file_path)
                processing_status[session_id]['progress'] = {
                    'current': idx,
                    'total': len(session_info['files'])
                }

            if expand_discovery:
                sample = "\n\n".join(
                    c.content[:1500] for c in shared_context.get_chunks()[:24]
                )
                suggested = suggest_additional_fields(sample, headers)
                headers = merge_header_lists(headers, suggested)
                session_info['headers'] = headers
                processing_status[session_id]['headers'] = headers

            extractor = ExtractionAgent(shared_context, extraction_method=extraction_method)
            merged_result = extractor.extract_fields(headers, [])
            cross_doc_relations = analyze_cross_document_relations(shared_context.get_chunks())
            if cross_doc_relations:
                relation_lines = []
                decision_lines = []
                for source, rel in cross_doc_relations.items():
                    relation_lines.append(f"{source}: {_extract_display_value(rel.get('跨文档关联', ''))}")
                    decision_lines.append(f"{source}: {_extract_display_value(rel.get('整合决策', ''))}")
                merged_result["跨文档关联"] = {
                    "field": "跨文档关联",
                    "value": "\n".join(relation_lines),
                    "confidence": 0.85,
                    "source": "整批文档",
                }
                merged_result["整合决策"] = {
                    "field": "整合决策",
                    "value": "\n".join(decision_lines),
                    "confidence": 0.85,
                    "source": "整批文档",
                }

            merged_row = {'文件名': f"合并结果({len(session_info['files'])}个文档)"}
            for field in headers:
                merged_row[field] = _extract_display_value(merged_result.get(field, ''))
                field_details[field] = merged_result.get(field, {})
            merged_row['文本块数'] = len(shared_context.get_chunks())
            merged_row['处理时间'] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            all_results.append(merged_row)
            all_errors = list(shared_context.get_errors())
            all_logs = list(shared_context.get_logs())
        else:
            if bool(config.get('enable_contract_audit', True)):
                try:
                    cross_doc_relations = _prepare_cross_document_relations(session_info['files'])
                except Exception as rel_exc:
                    all_errors.append(f'跨文档关联分析: {rel_exc}')

            if expand_discovery:
                scout = SharedContext()
                scout_pre = PreprocessingAgent(scout)
                for fp in session_info['files']:
                    scout_pre.process(fp)
                sample = "\n\n".join(c.content[:800] for c in scout.get_chunks()[:40])
                suggested = suggest_additional_fields(sample, headers)
                headers = merge_header_lists(headers, suggested)
                session_info['headers'] = headers
                processing_status[session_id]['headers'] = headers

            for idx, file_path in enumerate(session_info['files'], 1):
                context = SharedContext()
                preprocessor = PreprocessingAgent(context)
                chunks = preprocessor.process(file_path)

                extractor = ExtractionAgent(context, extraction_method=extraction_method)
                result = extractor.extract_fields(headers, [os.path.basename(file_path)])
                file_name = os.path.basename(file_path)
                relation_fields = cross_doc_relations.get(file_name, {})
                for rel_field in CROSS_DOC_HEADERS:
                    if rel_field in headers and rel_field in relation_fields:
                        result[rel_field] = relation_fields[rel_field]

                doc_result = {'文件名': file_name}
                for field in headers:
                    doc_result[field] = _extract_display_value(result.get(field, ''))
                doc_result['文本块数'] = len(chunks)
                doc_result['处理时间'] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                all_results.append(doc_result)
                field_details[file_name] = result

                all_errors.extend(context.get_errors())
                all_logs.extend(context.get_logs())

                processing_status[session_id]['progress'] = {
                    'current': idx,
                    'total': len(session_info['files'])
                }

        df = pd.DataFrame(all_results)
        output_base = OUTPUT_FOLDER / f"{session_id}_结果"
        output_path = _save_dataframe(df, output_base, file_format)

        filled_template_path = None
        tpl = session_info.get('template')
        if tpl and os.path.isfile(tpl):
            try:
                if output_mode == 'merged' and shared_context is not None:
                    filler = FillingAgent(shared_context)
                    filled_template_path = filler.fill_template(
                        tpl,
                        f"{session_id}_台账填写.xlsx",
                        output_dir=str(OUTPUT_FOLDER),
                    )
                elif output_mode != 'merged' and field_details:
                    fill_ctx = SharedContext()
                    fill_ctx.extraction_results = {}
                    for fname, res in field_details.items():
                        for field_name, val in res.items():
                            fill_ctx.extraction_results.setdefault(field_name, [])
                            item = dict(val) if isinstance(val, dict) else {'value': val}
                            item['source'] = fname
                            fill_ctx.extraction_results[field_name].append(item)
                    filler = FillingAgent(fill_ctx)
                    filled_template_path = filler.fill_multiple_documents(
                        tpl,
                        f"{session_id}_台账填写.xlsx",
                        output_dir=str(OUTPUT_FOLDER),
                    )
            except Exception as fill_exc:
                all_errors.append(f'表格填写智能体: {fill_exc}')

        structured_payload = {
            'session_id': session_id,
            'generated_at': datetime.now().isoformat(),
            'output_mode': output_mode,
            'headers': headers,
            'field_details': field_details,
            'errors': all_errors,
            'logs_tail': all_logs[-200:],
            'output_table': str(output_path),
            'filled_template': filled_template_path,
        }
        structured_path = OUTPUT_FOLDER / f"{session_id}_structured.json"
        structured_path.write_text(
            json.dumps(structured_payload, ensure_ascii=False, indent=2),
            encoding='utf-8',
        )

        processing_status[session_id]['output'] = str(output_path)
        processing_status[session_id]['structured_export'] = str(structured_path)
        processing_status[session_id]['filled_template'] = filled_template_path
        processing_status[session_id]['status'] = 'completed'
        processing_status[session_id]['file_format'] = file_format
        processing_status[session_id]['output_mode'] = output_mode

        # 准备返回数据
        result_data = df.to_dict(orient='records')

        return jsonify({
            'success': True,
            'data': result_data,
            'headers': headers,
            'file_count': len(session_info['files']),
            'output_path': str(output_path),
            'structured_export': str(structured_path),
            'filled_template': filled_template_path,
            'output_mode': output_mode,
            'file_format': file_format,
            'field_details': field_details,
            'errors': all_errors,
        })

    except Exception as e:
        if session_id in processing_status:
            processing_status[session_id]['status'] = 'error'
        return jsonify({'success': False, 'error': str(e)}), 500


@app.route('/api/status/<session_id>', methods=['GET'])
def get_status(session_id):
    """获取处理状态"""
    status = processing_status.get(session_id, {})
    return jsonify({
        'status': status.get('status', 'unknown'),
        'progress': status.get('progress', {})
    })


@app.route('/api/download/<session_id>', methods=['GET'])
def download_result(session_id):
    """下载结果文件"""
    session_info = processing_status.get(session_id)
    if session_info and session_info.get('output'):
        suffix = Path(session_info['output']).suffix or '.xlsx'
        return send_file(
            session_info['output'],
            as_attachment=True,
            download_name=f"提取结果_{session_id}{suffix}"
        )
    return jsonify({'success': False, 'error': 'File not found'}), 404


@app.route('/api/health', methods=['GET'])
def health_check():
    """健康检查"""
    return jsonify({'status': 'ok', 'timestamp': datetime.now().isoformat()})


if __name__ == '__main__':
    debug_enabled = os.environ.get('DOC_AGENT_DEBUG', '0').lower() in ('1', 'true', 'yes')
    app.run(
        host='0.0.0.0',
        port=5000,
        debug=debug_enabled,
        use_reloader=debug_enabled,
    )
