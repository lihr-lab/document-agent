from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field
import json


@dataclass
class TextChunk:
    """文本块数据结构"""
    content: str
    source_file: str
    page_number: int
    chunk_index: int
    is_table: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)


class SharedContext:
    """共享记忆总线，各 Agent 通过它交换数据"""

    def __init__(self):
        self.chunks: List[TextChunk] = []
        self.extraction_results: Dict[str, Any] = {}
        self.extraction_log: List[Dict[str, Any]] = []
        self.errors: List[str] = []

    # --- Chunk 操作 ---
    def add_chunks(self, chunks: List[TextChunk]):
        self.chunks.extend(chunks)

    def get_chunks(self, source_file: Optional[str] = None) -> List[TextChunk]:
        if source_file:
            return [c for c in self.chunks if c.source_file == source_file]
        return self.chunks

    def get_chunk_texts(self, source_file: Optional[str] = None) -> List[str]:
        return [c.content for c in self.get_chunks(source_file)]

    # --- 提取结果操作 ---
    def set_extraction_result(self, field_name: str, result: Dict[str, Any]):
        if field_name not in self.extraction_results:
            self.extraction_results[field_name] = []
        self.extraction_results[field_name].append(result)

    def get_extraction_result(self, field_name: str) -> List[Dict[str, Any]]:
        return self.extraction_results.get(field_name, [])

    def get_all_results(self) -> Dict[str, Any]:
        return self.extraction_results

    # --- 日志操作 ---
    def log(self, action: str, detail: str):
        self.extraction_log.append({
            "action": action,
            "detail": detail,
        })

    def get_logs(self) -> List[Dict[str, Any]]:
        return self.extraction_log

    # --- 错误记录 ---
    def add_error(self, error: str):
        self.errors.append(error)

    def has_errors(self) -> bool:
        return len(self.errors) > 0

    def get_errors(self) -> List[str]:
        return self.errors

    # --- 导出 ---
    def export_context(self) -> str:
        return json.dumps({
            "chunks_count": len(self.chunks),
            "extraction_results": self.extraction_results,
            "logs": self.extraction_log,
            "errors": self.errors
        }, ensure_ascii=False, indent=2)