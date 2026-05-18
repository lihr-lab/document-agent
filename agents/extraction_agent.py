"""
Agent 2：信息提取智能体
职责：RAG 语义匹配 + LLM 字段提取 + 跨文档冲突仲裁
使用 Qwen Embedding API 做向量化

性能：小文档自动跳过 RAG；文档块向量批量计算并跨字段复用；可选整篇只跑一次 NER。
"""
import json
import numpy as np
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Dict, Any, Optional
from openai import OpenAI

from memory.shared_context import SharedContext, TextChunk
from config import settings
from config.prompts import (
    EXTRACTION_PROMPT,
    ARBITRATION_PROMPT,
    BATCH_EXTRACTION_PROMPT,
)
from tools.conflict_resolver import (
    merge_unique_sources,
    resolve_by_policy,
)
from tools.contract_auditor import (
    audit_contract_chunks,
    audit_result_for_header,
)


class ExtractionAgent:
    """信息提取智能体"""

    def __init__(self, context: SharedContext, extraction_method: str = "hybrid"):
        self.context = context
        self.extraction_method = extraction_method
        # 用同一个 API 做 LLM 和 Embedding
        self.client = OpenAI(
            api_key=settings.LLM_API_KEY,
            base_url=settings.LLM_BASE_URL,
            timeout=settings.API_REQUEST_TIMEOUT_SECONDS,
            max_retries=1,
        )
        self._chunk_embeddings: Optional[List[List[float]]] = None
        self._ner_once_hint: str = ""

    def _should_use_fast_path(self, chunks: List[TextChunk]) -> bool:
        """内容很少时向量检索收益低、往返多，直接全文送 LLM 更快。"""
        if len(chunks) <= settings.EXTRACTION_FAST_MAX_CHUNKS:
            return True
        total = sum(len(c.content) for c in chunks)
        return total <= settings.EXTRACTION_FAST_MAX_CHARS

    def _build_ner_hint(self, chunks: List[TextChunk]) -> str:
        if settings.EXTRACTION_SKIP_NER:
            return ""
        merged = "\n\n".join(self._format_chunk_for_llm(c) for c in chunks)
        from tools.ner_extractor import extract_entities

        nr = extract_entities(merged[: settings.NER_MAX_CHARS])
        if not nr:
            return ""
        return "\n\n【NER预提取结果（仅供参考）】\n" + str(nr)

    def _embed_batch(self, texts: List[str]) -> List[List[float]]:
        """批量 Embedding，一次 HTTP；失败则逐条回退。"""
        if not texts:
            return []
        clipped = [t[:2000] for t in texts]
        try:
            resp = self.client.embeddings.create(
                model=settings.EMBEDDING_MODEL,
                input=clipped,
                timeout=settings.API_REQUEST_TIMEOUT_SECONDS,
            )
            ordered = sorted(resp.data, key=lambda d: d.index)
            return [row.embedding for row in ordered]
        except Exception as e:
            self.context.add_error(f"批量 Embedding 失败，改为逐条：{str(e)}")
            out: List[List[float]] = []
            dim_hint: Optional[int] = None
            for t in clipped:
                v = self._get_embedding(t)
                if v:
                    dim_hint = len(v)
                    out.append(v)
                else:
                    out.append([0.0] * (dim_hint or 1024))
            return out

    def _batch_llm_eligible(self, headers: List[str], chunks: List[TextChunk]) -> bool:
        if not settings.EXTRACTION_BATCH_LLM or not headers or not chunks:
            return False
        if len(headers) > settings.EXTRACTION_BATCH_MAX_FIELDS:
            return False
        body = "\n\n---\n\n".join(self._format_chunk_for_llm(c) for c in chunks)
        return len(body) <= settings.EXTRACTION_BATCH_MAX_DOC_CHARS

    def _extract_all_fields_one_llm(
        self, template_headers: List[str], all_chunks: List[TextChunk]
    ) -> Optional[Dict[str, Any]]:
        """单次 LLM 返回所有字段；失败返回 None 以回退逐字段。"""
        body = "\n\n---\n\n".join(self._format_chunk_for_llm(c) for c in all_chunks)
        body = body[: settings.EXTRACTION_BATCH_MAX_DOC_CHARS]
        suffix = self._ner_once_hint or ""
        prompt = BATCH_EXTRACTION_PROMPT.format(
            headers_json=json.dumps(template_headers, ensure_ascii=False),
            document_chunks=body + suffix,
        )
        max_out = min(8192, 400 + 90 * len(template_headers))
        try:
            response = self.client.chat.completions.create(
                model=settings.LLM_MODEL,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.05,
                max_tokens=max_out,
                timeout=max(120, settings.API_REQUEST_TIMEOUT_SECONDS),
            )
            raw = (response.choices[0].message.content or "").strip()
        except Exception as e:
            self.context.add_error(f"批量 LLM 提取失败，将回退逐字段：{e}")
            return None
        return self._parse_batch_field_map(raw, template_headers)

    def _parse_batch_field_map(
        self, raw: str, template_headers: List[str]
    ) -> Optional[Dict[str, Any]]:
        text = raw.strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[1]
            if text.rstrip().endswith("```"):
                text = text.rstrip()[:-3].rstrip()
        text = text.strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return None
        if not isinstance(data, dict):
            return None
        out: Dict[str, Any] = {}
        for h in template_headers:
            cell = self._resolve_batch_cell(data, h)
            out[h] = self._finalize_batch_field(h, cell)
        return out

    def _resolve_batch_cell(self, data: Dict[str, Any], header: str) -> Any:
        if header in data:
            return data[header]
        h_strip = header.strip()
        for k, v in data.items():
            if isinstance(k, str) and k.strip() == h_strip:
                return v
        for k, v in data.items():
            if isinstance(k, str) and (header in k or k in header):
                return v
        return None

    def _coerce_candidate_dict(self, field_name: str, x: Any) -> Optional[Dict[str, Any]]:
        if isinstance(x, str):
            return {
                "field": field_name,
                "value": x.strip() or "NOT_FOUND",
                "confidence": 0.55,
                "source": "",
                "context": "",
            }
        if isinstance(x, dict):
            d = dict(x)
            d.setdefault("field", field_name)
            if "value" not in d and "final_value" in d:
                d["value"] = d.get("final_value")
            d.setdefault("value", "NOT_FOUND")
            d.setdefault("confidence", 0.5)
            d.setdefault("source", "")
            d.setdefault("context", "")
            return d
        return None

    def _finalize_batch_field(self, field_name: str, cell: Any) -> Dict[str, Any]:
        if cell is None:
            return {
                "field": field_name,
                "value": "NOT_FOUND",
                "confidence": 0,
                "source": "N/A",
            }
        if isinstance(cell, list):
            cands = []
            for item in cell:
                c = self._coerce_candidate_dict(field_name, item)
                if c:
                    cands.append(c)
            cands = merge_unique_sources(cands)
            if len(cands) > 1:
                return self._arbitrate_conflict(field_name, cands)
            if len(cands) == 1:
                return cands[0]
            return {
                "field": field_name,
                "value": "NOT_FOUND",
                "confidence": 0,
                "source": "N/A",
            }
        one = self._coerce_candidate_dict(field_name, cell)
        if one:
            return one
        return {
            "field": field_name,
            "value": "NOT_FOUND",
            "confidence": 0,
            "source": "N/A",
        }

    def extract_fields(self, template_headers: List[str], file_names: List[str]) -> Dict[str, Any]:
        """
        主入口：根据表格表头字段列表，从文档中提取所有字段
        """
        results = {}
        all_chunks = self._collect_target_chunks(file_names)

        if not settings.LLM_API_KEY:
            self.context.add_error(
                "未设置 DASHSCOPE_API_KEY，无法调用 LLM。"
                "在 PowerShell 中可先执行: $env:DASHSCOPE_API_KEY=\"你的百炼Key\""
            )
            for field_name in template_headers:
                results[field_name] = {"value": "ERROR", "confidence": 0}
            self._inject_contract_audit_results(template_headers, results, all_chunks)
            self.context.extraction_results = results
            self.context.log("ExtractionAgent", "已跳过 LLM 调用（缺少 API Key）")
            return results

        self._chunk_embeddings = None
        self._ner_once_hint = ""
        try:
            if settings.EXTRACTION_NER_ONCE and not settings.EXTRACTION_SKIP_NER:
                self._ner_once_hint = self._build_ner_hint(all_chunks)

            if settings.EXTRACTION_BATCH_LLM and self._batch_llm_eligible(
                template_headers, all_chunks
            ):
                batch_map = self._extract_all_fields_one_llm(template_headers, all_chunks)
                if batch_map is not None:
                    for field_name in template_headers:
                        results[field_name] = batch_map.get(
                            field_name,
                            {"field": field_name, "value": "NOT_FOUND", "confidence": 0, "source": "N/A"},
                        )
                    self.context.log(
                        "ExtractionAgent",
                        f"批量 LLM：一次请求完成 {len(template_headers)} 个字段（最快路径）",
                    )
                    results = {
                        field_name: results.get(
                            field_name, {"value": "ERROR", "confidence": 0}
                        )
                        for field_name in template_headers
                    }
                    self._inject_contract_audit_results(template_headers, results, all_chunks)
                    self.context.extraction_results = results
                    return results

            use_rag = (
                self.extraction_method in ("hybrid", "rag")
                and len(all_chunks) > 1
                and not self._should_use_fast_path(all_chunks)
            )
            query_embeddings: Dict[str, List[float]] = {}
            if use_rag:
                self._chunk_embeddings = self._embed_batch([c.content for c in all_chunks])
                query_embeddings = dict(zip(template_headers, self._embed_batch(template_headers)))
            elif (
                self.extraction_method in ("hybrid", "rag")
                and len(all_chunks) > 1
            ):
                self.context.log(
                    "ExtractionAgent",
                    "快速路径：块数/总字数低于阈值，已跳过向量检索以减少 Embedding 调用",
                )

            use_parallel = (
                settings.EXTRACTION_PARALLEL_FIELDS
                and len(template_headers) > 1
                and settings.EXTRACTION_PARALLEL_MAX_WORKERS > 1
            )
            if use_parallel:
                max_workers = min(
                    settings.EXTRACTION_PARALLEL_MAX_WORKERS, len(template_headers)
                )
                with ThreadPoolExecutor(max_workers=max_workers) as executor:
                    future_map = {
                        executor.submit(
                            self._extract_field_task,
                            field_name,
                            all_chunks,
                            query_embeddings.get(field_name),
                        ): field_name
                        for field_name in template_headers
                    }
                    for future in as_completed(future_map):
                        field_name, field_result = future.result()
                        results[field_name] = field_result
            else:
                for field_name in template_headers:
                    self.context.log("ExtractionAgent", f"开始提取字段：{field_name}")
                    field_result = self._extract_single_field(
                        field_name,
                        all_chunks,
                        query_embeddings.get(field_name),
                    )
                    results[field_name] = field_result
        finally:
            self._chunk_embeddings = None
            self._ner_once_hint = ""

        results = {field_name: results.get(field_name, {"value": "ERROR", "confidence": 0}) for field_name in template_headers}
        self._inject_contract_audit_results(template_headers, results, all_chunks)
        self.context.extraction_results = results
        self.context.log("ExtractionAgent", f"提取完成，共 {len(results)} 个字段")
        return results

    def _inject_contract_audit_results(
        self,
        template_headers: List[str],
        results: Dict[str, Any],
        chunks: List[TextChunk],
    ) -> None:
        """用确定性合同审计器补齐风险字段，降低隐蔽条款漏报。"""
        if not template_headers or not chunks:
            return

        audit = audit_contract_chunks(chunks)
        for field_name in template_headers:
            rule_result = audit_result_for_header(field_name, audit)
            if not rule_result:
                continue
            current = results.get(field_name)
            current_value = ""
            if isinstance(current, dict):
                current_value = str(current.get("final_value", current.get("value", "")) or "")
            elif current is not None:
                current_value = str(current)

            if (
                not current_value
                or current_value in ("NOT_FOUND", "ERROR", "LLM_ERROR")
                or "未发现" in current_value
                or audit.get("has_legal_risk")
            ):
                results[field_name] = rule_result

        if audit.get("has_legal_risk"):
            self.context.log(
                "ContractAuditor",
                f"触发合同审计风险：{audit.get('risk_level')}，{len(audit.get('risks') or [])} 项",
            )

    def _extract_field_task(
        self,
        field_name: str,
        all_chunks: List[TextChunk],
        query_vec: Optional[List[float]] = None,
    ) -> tuple:
        self.context.log("ExtractionAgent", f"开始提取字段：{field_name}")
        try:
            field_result = self._extract_single_field(field_name, all_chunks, query_vec)
            return field_name, field_result
        except Exception as e:
            self.context.add_error(f"提取字段 '{field_name}' 失败：{str(e)}")
            return field_name, {"value": "ERROR", "confidence": 0}

    def _collect_target_chunks(self, file_names: List[str]) -> List[TextChunk]:
        """根据文件名过滤上下文中的块，便于单文档/多文档两种模式共用。"""
        if not file_names:
            return self.context.get_chunks()
        chunks: List[TextChunk] = []
        for file_name in file_names:
            chunks.extend(self.context.get_chunks(file_name))
        return chunks

    def _extract_single_field(
        self,
        field_name: str,
        all_chunks: List[TextChunk],
        query_vec: Optional[List[float]] = None,
    ) -> Dict[str, Any]:
        """提取单个字段（含冲突检测与仲裁）"""
        # Step 1: 获取所有文本块
        if not all_chunks:
            return {
                "field": field_name,
                "value": "NOT_FOUND",
                "confidence": 0,
                "source": "N/A",
                "reason": "未找到相关文档内容"
            }

        # Step 2: 依据提取策略选取相关 TextChunk（保留来源元数据，支撑跨文档仲裁）
        if self.extraction_method == "direct" or self._should_use_fast_path(all_chunks):
            relevant_objs = all_chunks[: settings.EXTRACTION_MAX_CONTEXT_CHUNKS]
        elif len(all_chunks) > 1:
            retrieved = self._semantic_search(field_name, all_chunks, query_vec=query_vec)
            if self.extraction_method == "hybrid":
                relevant_objs = self._dedupe_chunks(retrieved + all_chunks[:1])
            else:
                relevant_objs = retrieved if retrieved else all_chunks[:3]
        else:
            relevant_objs = all_chunks

        if not relevant_objs:
            relevant_objs = all_chunks[:3]

        labeled_chunks = [self._format_chunk_for_llm(c) for c in relevant_objs]

        # Step 3: LLM 提取候选值
        raw_result = self._call_llm_for_extraction(field_name, labeled_chunks)
        candidates = self._parse_llm_result(raw_result, field_name)

        # Step 4: 如果只有一个候选且置信度够高，直接返回
        if len(candidates) == 1 and candidates[0].get("confidence", 0) >= settings.CONFIDENCE_THRESHOLD:
            return candidates[0]

        # Step 5: 多候选值冲突仲裁
        if len(candidates) > 1:
            return self._arbitrate_conflict(field_name, candidates)

        # Step 6: 低置信度或单候选，直接返回
        return candidates[0] if candidates else {"value": "NOT_FOUND", "confidence": 0}

    @staticmethod
    def _dedupe_chunks(chunks: List[TextChunk]) -> List[TextChunk]:
        seen = set()
        out: List[TextChunk] = []
        for c in chunks:
            key = (c.source_file, c.page_number, c.chunk_index)
            if key in seen:
                continue
            seen.add(key)
            out.append(c)
        return out

    @staticmethod
    def _format_chunk_for_llm(c: TextChunk) -> str:
        return (
            f"【来源文件: {c.source_file} | 第{c.page_number}页 | 块{c.chunk_index}】\n"
            f"{c.content}"
        )

    # ========== RAG 检索（使用 Qwen Embedding API） ==========
    def _get_embedding(self, text: str) -> List[float]:
        """调用 Qwen Embedding API 获取向量"""
        try:
            response = self.client.embeddings.create(
                model=settings.EMBEDDING_MODEL,
                input=text[:2000],  # 限制长度避免超 token
                timeout=settings.API_REQUEST_TIMEOUT_SECONDS,
            )
            return response.data[0].embedding
        except Exception as e:
            # 如果 embedding API 不可用，返回空向量，走降级方案
            self.context.add_error(f"Embedding API 调用失败：{str(e)}")
            return []

    def _semantic_search(
        self,
        query: str,
        chunk_objs: List[TextChunk],
        query_vec: Optional[List[float]] = None,
    ) -> List[TextChunk]:
        """用 Qwen Embedding API 对文本块做语义检索，返回 TextChunk 以便保留文件名/页码。"""
        if not chunk_objs:
            return []

        documents = [c.content for c in chunk_objs]
        query_vec = query_vec or self._get_embedding(query)
        if not query_vec:
            return chunk_objs[: min(3, len(chunk_objs))]

        if (
            self._chunk_embeddings is not None
            and len(self._chunk_embeddings) == len(chunk_objs)
        ):
            doc_vecs = self._chunk_embeddings
        else:
            doc_vecs = []
            for doc in documents:
                vec = self._get_embedding(doc)
                if vec:
                    doc_vecs.append(vec)
                else:
                    doc_vecs.append([0.0] * len(query_vec))

        query_arr = np.array(query_vec)
        doc_arr = np.array(doc_vecs)

        similarities = np.dot(doc_arr, query_arr) / (
            np.linalg.norm(doc_arr, axis=1) * np.linalg.norm(query_arr) + 1e-10
        )

        top_indices = np.argsort(similarities)[-settings.TOP_K_RETRIEVAL:][::-1]
        picked = [chunk_objs[i] for i in top_indices if similarities[i] > 0.1]
        if not picked:
            return chunk_objs[: min(3, len(chunk_objs))]
        return picked

    # ========== LLM 调用 ==========
    def _call_llm_for_extraction(self, field_name: str, chunks: List[str]) -> str:
        """调用 LLM 提取字段值"""
        document_text = "\n\n---\n\n".join(chunks)
        document_text = document_text[: settings.EXTRACTION_MAX_DOC_CHARS]

        if self._ner_once_hint:
            ner_hint = self._ner_once_hint
        elif not settings.EXTRACTION_SKIP_NER:
            from tools.ner_extractor import extract_entities

            ner_result = extract_entities(document_text)
            ner_hint = ""
            if ner_result:
                ner_hint = "\n\n【NER预提取结果（仅供参考）】\n" + str(ner_result)
        else:
            ner_hint = ""

        prompt = EXTRACTION_PROMPT.format(
            field_name=field_name,
            document_chunks=document_text + ner_hint
        )

        try:
            response = self.client.chat.completions.create(
                model=settings.LLM_MODEL,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.1,
                max_tokens=600,
                timeout=settings.API_REQUEST_TIMEOUT_SECONDS,
            )
            return response.choices[0].message.content.strip()
        except Exception as e:
            self.context.add_error(f"LLM 调用失败：{str(e)}")
            return '{"field": "' + field_name + '", "value": "LLM_ERROR", "confidence": 0}'

    def _call_llm_for_arbitration(self, field_name: str, candidates_json: str) -> str:
        """调用 LLM 进行冲突仲裁"""
        prompt = ARBITRATION_PROMPT.format(
            field_name=field_name,
            candidates=candidates_json
        )

        try:
            response = self.client.chat.completions.create(
                model=settings.LLM_MODEL,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.1,
                max_tokens=300,
                timeout=settings.API_REQUEST_TIMEOUT_SECONDS,
            )
            return response.choices[0].message.content.strip()
        except Exception as e:
            self.context.add_error(f"LLM 仲裁调用失败：{str(e)}")
            return ""

    # ========== 结果解析 ==========
    def _parse_llm_result(self, raw: str, field_name: str) -> List[Dict[str, Any]]:
        """解析 LLM 返回的 JSON，兼容单对象和数组"""
        try:
            raw = raw.strip()
            if raw.startswith("```"):
                raw = raw.split("\n", 1)[1]
                if raw.endswith("```"):
                    raw = raw[:-3]

            result = json.loads(raw)

            if isinstance(result, list):
                return result
            elif isinstance(result, dict):
                return [result]
            else:
                return [{"field": field_name, "value": str(result), "confidence": 0.5}]
        except json.JSONDecodeError:
            return [{"field": field_name, "value": raw[:200], "confidence": 0.3,
                     "note": "JSON 解析失败，返回原始文本片段"}]

    # ========== 冲突仲裁 ==========
    def _arbitrate_conflict(self, field_name: str, candidates: List[Dict]) -> Dict[str, Any]:
        """多候选值冲突仲裁"""
        self.context.log("ExtractionAgent",
                         f"字段 '{field_name}' 发现 {len(candidates)} 个候选值，启动仲裁")

        candidates = merge_unique_sources(candidates)
        candidates_json = json.dumps(candidates, ensure_ascii=False, indent=2)
        raw_arbitration = self._call_llm_for_arbitration(field_name, candidates_json)

        if not raw_arbitration:
            return resolve_by_policy(field_name, candidates)

        try:
            if raw_arbitration.startswith("```"):
                raw_arbitration = raw_arbitration.split("\n", 1)[1]
                if raw_arbitration.endswith("```"):
                    raw_arbitration = raw_arbitration[:-3]
            resolved = json.loads(raw_arbitration)
            return self._enrich_arbitration_result(field_name, resolved, candidates)
        except json.JSONDecodeError:
            best = resolve_by_policy(field_name, candidates)
            best.setdefault("arbitration_reason", "仲裁JSON解析失败，按工具策略选择")
            return best

    def _enrich_arbitration_result(
        self,
        field_name: str,
        resolved: Dict[str, Any],
        candidates: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """补齐 LLM 仲裁结果中的来源和值，便于表格批注和结构化追溯。"""
        if not isinstance(resolved, dict):
            return resolve_by_policy(field_name, candidates)

        resolved.setdefault("field", field_name)
        final_value = str(
            resolved.get("final_value", resolved.get("value", resolved.get("merged_value", ""))) or ""
        ).strip()
        if final_value and "value" not in resolved:
            resolved["value"] = final_value

        if not resolved.get("source") and final_value:
            for candidate in candidates:
                if str(candidate.get("value", "") or "").strip() == final_value:
                    resolved["source"] = candidate.get("source", "")
                    if not resolved.get("context"):
                        resolved["context"] = candidate.get("context", "")
                    break

        if not resolved.get("source"):
            source_set = []
            for candidate in candidates:
                src = str(candidate.get("source", "") or "").strip()
                if src and src not in source_set:
                    source_set.append(src)
            if source_set:
                resolved["source"] = "；".join(source_set)
        return resolved

    def merge_multi_values(self, field_name: str, values: List[str]) -> str:
        if len(values) <= 1:
            return values[0] if values else ""
        unique_values = list(set(values))
        if len(unique_values) == 1:
            return unique_values[0]
        return "；".join(unique_values)
