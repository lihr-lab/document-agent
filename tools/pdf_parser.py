"""
PDF 解析工具（独立于 Agent，可单独调用）
"""
import fitz
from typing import List, Tuple


def extract_text_from_pdf(file_path: str) -> Tuple[str, bool]:
    """
    返回：(提取的文字, 是否为扫描件)
    """
    doc = fitz.open(file_path)
    all_text = ""
    for page in doc:
        all_text += page.get_text()

    avg_chars = len(all_text) / max(len(doc), 1)
    is_scanned = avg_chars < 20
    doc.close()

    if is_scanned:
        return "", True
    return all_text, False


def pdf_page_to_image(file_path: str, page_num: int = 0, dpi: int = 300):
    """将 PDF 某页转为 numpy 图片"""
    doc = fitz.open(file_path)
    page = doc[page_num]
    pix = page.get_pixmap(dpi=dpi)
    from PIL import Image
    import numpy as np
    img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
    img_np = np.array(img)
    doc.close()
    return img_np