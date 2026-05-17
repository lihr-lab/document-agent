"""
Agent 1：文档预处理智能体
职责：将 PDF/DOCX/扫描件 统一转换为结构化文本块
"""
import os
import tempfile
from typing import Any, List

try:
    import fitz  # PyMuPDF
except Exception:
    fitz = None

try:
    import cv2
    import numpy as np
    from PIL import Image
    import pytesseract
except Exception:
    cv2 = None
    np = None
    Image = None
    pytesseract = None

from memory.shared_context import SharedContext, TextChunk
from config import settings


class PreprocessingAgent:
    """文档预处理智能体"""

    def __init__(self, context: SharedContext):
        self.context = context
        if pytesseract is not None:
            pytesseract.pytesseract.tesseract_cmd = settings.TESSERACT_PATH

    def process(self, file_path: str) -> List[TextChunk]:
        """
        主入口：识别文档类型，分发给对应处理方法
        """
        ext = os.path.splitext(file_path)[1].lower()

        if ext == '.pdf':
            chunks = self._process_pdf(file_path)
        elif ext == '.doc':
            chunks = self._process_doc(file_path)
        elif ext in ['.docx']:
            chunks = self._process_docx(file_path)
        elif ext in ['.png', '.jpg', '.jpeg', '.tiff', '.bmp']:
            chunks = self._process_image(file_path)
        else:
            self.context.add_error(f"不支持的文件格式：{ext}")
            return []

        # 存入共享记忆
        self.context.add_chunks(chunks)
        self.context.log("PreprocessingAgent", f"处理完成：{file_path}，共 {len(chunks)} 个文本块")
        return chunks

    # ========== PDF 处理 ==========
    def _process_pdf(self, file_path: str) -> List[TextChunk]:
        if fitz is None:
            self.context.add_error("未安装 PyMuPDF(fitz)，无法解析 PDF")
            return []
        doc = fitz.open(file_path)
        all_text = ""
        for page in doc:
            all_text += page.get_text()

        # 判断是否为扫描件（每页平均字符数 < 20 即判定为扫描件）
        avg_chars_per_page = len(all_text) / max(len(doc), 1)

        if avg_chars_per_page < 20:
            self.context.log("PreprocessingAgent", f"检测到扫描件PDF，启动OCR：{file_path}")
            return self._ocr_pdf(doc, file_path)
        else:
            self.context.log("PreprocessingAgent", f"检测到原生PDF：{file_path}")
            return self._extract_native_pdf(doc, file_path)

    def _extract_native_pdf(self, doc: Any, file_path: str) -> List[TextChunk]:
        """提取原生 PDF 文字"""
        chunks = []
        for page_num, page in enumerate(doc, 1):
            text = page.get_text().strip()
            if not text:
                continue
            page_chunks = self._split_text(text, file_path, page_num)
            chunks.extend(page_chunks)
        doc.close()
        return chunks

    def _ocr_pdf(self, doc: Any, file_path: str) -> List[TextChunk]:
        """对扫描件 PDF 逐页 OCR"""
        if cv2 is None or np is None or Image is None or pytesseract is None:
            self.context.add_error("未安装 OCR 依赖（opencv/numpy/Pillow/pytesseract），无法处理扫描件 PDF")
            return []
        chunks = []
        for page_num, page in enumerate(doc, 1):
            # PDF 页转图片
            pix = page.get_pixmap(dpi=300)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            img_cv = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
            img_processed = self._preprocess_image(img_cv)
            text = pytesseract.image_to_string(img_processed, lang=settings.OCR_LANG).strip()
            if text:
                page_chunks = self._split_text(text, file_path, page_num)
                chunks.extend(page_chunks)
        doc.close()
        return chunks

    # ========== DOCX 处理 ==========
    def _process_doc(self, file_path: str) -> List[TextChunk]:
        """
        旧版 .doc 没有稳定的纯 Python 解析器。Windows 环境下优先调用
        Word COM 转为 .docx，再复用 DOCX 解析；失败时给出明确错误。
        """
        try:
            import win32com.client  # type: ignore
        except Exception:
            self.context.add_error(
                f"无法解析旧版 Word .doc：{os.path.basename(file_path)}。"
                "当前环境未安装 pywin32/Word COM，请安装 Microsoft Word 或先另存为 .docx。"
            )
            return []

        word = None
        tmp_docx = ""
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=".docx") as tmp:
                tmp_docx = tmp.name

            word = win32com.client.Dispatch("Word.Application")
            word.Visible = False
            doc = word.Documents.Open(os.path.abspath(file_path))
            doc.SaveAs(os.path.abspath(tmp_docx), FileFormat=16)
            doc.Close(False)
            chunks = self._process_docx(tmp_docx)
            for chunk in chunks:
                chunk.source_file = os.path.basename(file_path)
            return chunks
        except Exception as exc:
            self.context.add_error(f".doc 转换失败：{os.path.basename(file_path)}，{exc}")
            return []
        finally:
            if word is not None:
                try:
                    word.Quit()
                except Exception:
                    pass
            if tmp_docx and os.path.exists(tmp_docx):
                try:
                    os.unlink(tmp_docx)
                except Exception:
                    pass

    def _process_docx(self, file_path: str) -> List[TextChunk]:
        from docx import Document
        doc = Document(file_path)
        full_text = []
        for para in doc.paragraphs:
            if para.text.strip():
                full_text.append(para.text.strip())
        for table in doc.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells]
                if any(cells):
                    full_text.append("\t".join(cells))

        text = "\n".join(full_text)
        return self._split_text(text, file_path, page_num=1)

    # ========== 图片处理 ==========
    def _process_image(self, file_path: str) -> List[TextChunk]:
        if cv2 is None or pytesseract is None:
            self.context.add_error("未安装 OCR 依赖（opencv/pytesseract），无法处理图片")
            return []
        img_cv = cv2.imread(file_path)
        if img_cv is None:
            self.context.add_error(f"无法读取图片：{file_path}")
            return []
        img_processed = self._preprocess_image(img_cv)
        text = pytesseract.image_to_string(img_processed, lang=settings.OCR_LANG).strip()
        return self._split_text(text, file_path, page_num=1)

    # ========== 图像预处理（OCR 增强） ==========
    def _preprocess_image(self, img: Any) -> Any:
        """灰度化 → 自适应二值化 → 去噪"""
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        binary = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY, 11, 2
        )
        denoised = cv2.fastNlMeansDenoising(binary, h=30)
        return denoised

    # ========== 文本分块 ==========
    def _split_text(self, text: str, source_file: str, page_num: int) -> List[TextChunk]:
        """将长文本切分为带元数据的 Chunk，支持运行时配置的 overlap。"""
        chunks = []
        normalized = "\n".join(p.strip() for p in text.splitlines() if p.strip())
        if not normalized:
            return chunks

        chunk_size = max(1, int(settings.CHUNK_SIZE))
        overlap = max(0, min(int(settings.CHUNK_OVERLAP), chunk_size - 1))
        chunk_index = 0
        start = 0
        text_len = len(normalized)

        while start < text_len:
            end = min(start + chunk_size, text_len)
            if end < text_len:
                natural_break = max(
                    normalized.rfind("\n", start, end),
                    normalized.rfind("。", start, end),
                    normalized.rfind("；", start, end),
                )
                if natural_break > start + chunk_size // 2:
                    end = natural_break + 1

            current_chunk = normalized[start:end].strip()
            if current_chunk:
                chunks.append(TextChunk(
                    content=current_chunk,
                    source_file=os.path.basename(source_file),
                    page_number=page_num,
                    chunk_index=chunk_index,
                    is_table="|" in current_chunk or "\t" in current_chunk
                ))
                chunk_index += 1

            if end >= text_len:
                break
            start = max(end - overlap, start + 1)

        return chunks
