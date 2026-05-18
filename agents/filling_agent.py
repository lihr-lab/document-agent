"""
Agent 3：表格填写智能体
职责：将提取结果映射到目标 Excel 模板，处理跨文档合并，输出最终表格
"""
import os
from typing import Dict, Any, List, Optional
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from openpyxl.comments import Comment
from openpyxl.utils import get_column_letter

from memory.shared_context import SharedContext
from config.settings import OUTPUT_DIR


class FillingAgent:
    """表格填写智能体"""

    def __init__(self, context: SharedContext):
        self.context = context
        os.makedirs(OUTPUT_DIR, exist_ok=True)

    def fill_template(self, template_path: str, output_name: str = "output.xlsx",
                      output_dir: Optional[str] = None) -> str:
        wb = self._load_template(template_path)
        ws = wb.active

        headers = self._read_headers(ws)
        if not headers:
            self.context.add_error("模板表头为空，无法填写")
            return ""

        self.context.log("FillingAgent", f"模板表头：{headers}")

        extraction_results = self.context.get_all_results()
        headers = self._ensure_result_headers(ws, headers, extraction_results)

        for k, v in extraction_results.items():
            self.context.log("FillingAgent", f"  字段 {k}: {self._extract_value(v)}")

        row_data = self._map_fields_to_row(headers, extraction_results)

        for h in headers:
            self.context.log("FillingAgent", f"  映射 {h}: {row_data.get(h, '')!r}")

        next_row = self._find_next_empty_row(ws)
        self._write_row(ws, next_row, headers, row_data)
        self._add_source_comments(ws, next_row, headers, extraction_results)
        self._format_sheet(ws)

        base_dir = output_dir or OUTPUT_DIR
        os.makedirs(base_dir, exist_ok=True)
        output_path = os.path.join(base_dir, output_name)
        wb.save(output_path)
        self.context.log("FillingAgent", f"表格已保存：{output_path}")
        return output_path

    def fill_multiple_documents(self, template_path: str, output_name: str = "merged_output.xlsx",
                              output_dir: Optional[str] = None) -> str:
        wb = self._load_template(template_path)
        ws = wb.active
        headers = self._read_headers(ws)
        extraction_results = self.context.get_all_results()
        headers = self._ensure_result_headers(ws, headers, extraction_results)
        grouped_results = self._group_by_source(extraction_results)

        next_row = self._find_next_empty_row(ws)
        for source, fields in grouped_results.items():
            row_data = self._map_fields_to_row(headers, fields)
            self._write_row(ws, next_row, headers, row_data)
            self._add_source_comments(ws, next_row, headers, fields)
            next_row += 1

        self._format_sheet(ws)
        base_dir = output_dir or OUTPUT_DIR
        os.makedirs(base_dir, exist_ok=True)
        output_path = os.path.join(base_dir, output_name)
        wb.save(output_path)
        self.context.log("FillingAgent", f"跨文档合并表格已保存：{output_path}，共 {len(grouped_results)} 行")
        return output_path

    # ========== 核心取值逻辑（修复版） ==========
    def _extract_value(self, result_item) -> str:
        """从提取结果中稳健地取出字符串值"""
        if result_item is None:
            return ""

        # 情况1：dict 类型
        if isinstance(result_item, dict):
            return str(result_item.get("final_value",
                       result_item.get("value",
                       result_item.get("merged_value", ""))))

        # 情况2：list 类型
        if isinstance(result_item, list):
            if len(result_item) == 0:
                return ""
            first = result_item[0]
            if isinstance(first, dict):
                return str(first.get("final_value", first.get("value", "")))
            return str(first)

        # 情况3：字符串或其他
        return str(result_item)

    def _map_fields_to_row(self, headers: List[str], results: Dict[str, Any]) -> Dict[str, str]:
        row_data = {}

        for header in headers:
            # 精确匹配
            if header in results:
                row_data[header] = self._extract_value(results[header])
                continue

            # 模糊匹配
            matched = self._fuzzy_match(header, results)
            if matched:
                row_data[header] = self._extract_value(results[matched])
            else:
                row_data[header] = ""

        return row_data

    def _fuzzy_match(self, header: str, results: Dict[str, Any]) -> Optional[str]:
        for field_name in results.keys():
            if header in field_name or field_name in header:
                return field_name
        return None

    # ========== 模板读取 ==========
    def _load_template(self, template_path: str) -> Workbook:
        if os.path.exists(template_path):
            return load_workbook(template_path)
        else:
            self.context.log("FillingAgent", f"模板不存在，创建新工作簿：{template_path}")
            return Workbook()

    def _read_headers(self, ws) -> List[str]:
        headers = []
        for col in range(1, ws.max_column + 1):
            cell_value = ws.cell(row=1, column=col).value
            if cell_value:
                headers.append(str(cell_value).strip())
        return headers

    def _ensure_result_headers(self, ws, headers: List[str], results: Dict[str, Any]) -> List[str]:
        """模板缺少新增审计字段时自动追加列，保证台账能亮出风险。"""
        out = list(headers)
        for field_name in results.keys():
            if field_name in out:
                continue
            out.append(field_name)
            ws.cell(row=1, column=len(out), value=field_name)
        return out

    def _find_next_empty_row(self, ws) -> int:
        for row in range(2, ws.max_row + 2):
            is_empty = all(ws.cell(row=row, column=col).value is None
                           for col in range(1, ws.max_column + 1))
            if is_empty:
                return row
        return ws.max_row + 1

    def _write_row(self, ws, row_num: int, headers: List[str], row_data: Dict[str, str]):
        for col_idx, header in enumerate(headers, 1):
            value = row_data.get(header, "")
            ws.cell(row=row_num, column=col_idx, value=value)

    def _add_source_comments(self, ws, row_num: int, headers: List[str],
                             results: Dict[str, Any]):
        for col_idx, header in enumerate(headers, 1):
            if header in results:
                source_info = self._extract_source_info(results[header])
                if source_info:
                    cell = ws.cell(row=row_num, column=col_idx)
                    comment = Comment(source_info, "Document-Agent")
                    comment.width = 300
                    comment.height = 100
                    cell.comment = comment

    def _extract_source_info(self, result_item) -> str:
        item = result_item
        if isinstance(result_item, list) and len(result_item) > 0:
            item = result_item[0]
        if isinstance(item, dict):
            src = item.get("source", "")
            reason = item.get("arbitration_reason", "")
            if src:
                info = f"来源：{src}"
                if reason:
                    info += f"\n理由：{reason}"
                return info
        return ""

    def _group_by_source(self, results: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        grouped = {}
        for field_name, field_result in results.items():
            items = field_result if isinstance(field_result, list) else [field_result]
            for item in items:
                if isinstance(item, dict):
                    source = item.get("source", "unknown")
                    if source not in grouped:
                        grouped[source] = {}
                    grouped[source][field_name] = item
        return grouped

    def _format_sheet(self, ws):
        header_font = Font(name='微软雅黑', bold=True, size=11, color='FFFFFF')
        header_fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
        header_alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cell_font = Font(name='微软雅黑', size=10)
        cell_alignment = Alignment(vertical='center', wrap_text=True)
        thin_border = Border(
            left=Side(style='thin'), right=Side(style='thin'),
            top=Side(style='thin'), bottom=Side(style='thin')
        )

        for col in range(1, ws.max_column + 1):
            cell = ws.cell(row=1, column=col)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_alignment
            cell.border = thin_border

        for row in range(2, ws.max_row + 1):
            for col in range(1, ws.max_column + 1):
                cell = ws.cell(row=row, column=col)
                cell.font = cell_font
                cell.alignment = cell_alignment
                cell.border = thin_border

        for col in range(1, ws.max_column + 1):
            max_width = 0
            for row in range(1, ws.max_row + 1):
                cell_value = str(ws.cell(row=row, column=col).value or "")
                char_width = sum(2 if ord(c) > 127 else 1 for c in cell_value)
                max_width = max(max_width, char_width)
            ws.column_dimensions[get_column_letter(col)].width = min(max_width + 4, 50)
