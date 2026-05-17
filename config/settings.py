import os

# ========== 项目根目录 ==========
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ========== LLM 配置（阿里云百炼 免费模型）==========
LLM_MODEL = "qwen3.5-flash"  # 默认偏快；可改为 qwen3.6-plus 等更重模型
LLM_API_KEY = os.environ.get("DASHSCOPE_API_KEY", "")
LLM_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"

# ========== 向量化模型配置 ==========
EMBEDDING_MODEL = "text-embedding-v1"  # 阿里云免费Embedding模型

# ========== 路径配置（改为绝对路径）==========
INPUT_DIR = os.path.join(PROJECT_ROOT, "data", "input")
OUTPUT_DIR = os.path.join(PROJECT_ROOT, "data", "output")
TEMPLATE_DIR = os.path.join(PROJECT_ROOT, "data", "templates")
TEMP_DIR = os.path.join(PROJECT_ROOT, "data", "temp")

# ========== 文本分块配置 ==========
CHUNK_SIZE = 1000
CHUNK_OVERLAP = 200

# ========== OCR 配置 ==========
TESSERACT_PATH = os.environ.get("TESSERACT_PATH", r"C:\Program Files\Tesseract-OCR\tesseract.exe")
OCR_LANG = "chi_sim+eng"

# ========== RAG 检索配置 ==========
TOP_K_RETRIEVAL = 5

# ========== 提取加速（小文档自动走快速路径）==========
# 块数或总字符低于阈值时跳过向量检索，减少 Embedding 与网络往返
EXTRACTION_FAST_MAX_CHUNKS = int(os.environ.get("EXTRACTION_FAST_MAX_CHUNKS", "4"))
EXTRACTION_FAST_MAX_CHARS = int(os.environ.get("EXTRACTION_FAST_MAX_CHARS", "8000"))
# 单次 LLM 提取时最多拼接的上下文字符数，避免 prompt 过大拖慢响应
EXTRACTION_MAX_DOC_CHARS = int(os.environ.get("EXTRACTION_MAX_DOC_CHARS", "8000"))
# 直接路径下保留的最大文本块数，控制 prompt 体积
EXTRACTION_MAX_CONTEXT_CHUNKS = int(os.environ.get("EXTRACTION_MAX_CONTEXT_CHUNKS", "12"))
# 并行提取字段时的最大 worker 数
EXTRACTION_MAX_WORKERS = int(os.environ.get("EXTRACTION_MAX_WORKERS", "4"))
# API 请求超时，防止单次调用拖垮整体耗时
API_REQUEST_TIMEOUT_SECONDS = int(os.environ.get("API_REQUEST_TIMEOUT_SECONDS", "120"))
# 是否对全文只做一次 NER（各字段复用）；false 则保持按字段片段 NER（更慢）
EXTRACTION_NER_ONCE = os.environ.get("EXTRACTION_NER_ONCE", "true").lower() in ("1", "true", "yes")
# 完全跳过 NER 预提示（最快，略降提示质量）
EXTRACTION_SKIP_NER = os.environ.get("EXTRACTION_SKIP_NER", "false").lower() in ("1", "true", "yes")

# ========== 批量 LLM 提取（1 次请求抽完全表，显著提速）==========
EXTRACTION_BATCH_LLM = os.environ.get("EXTRACTION_BATCH_LLM", "true").lower() in ("1", "true", "yes")
EXTRACTION_BATCH_MAX_FIELDS = int(os.environ.get("EXTRACTION_BATCH_MAX_FIELDS", "40"))
# 参与批量提示的原文总长度上限（字符）；超长则不走批量，回退逐字段
EXTRACTION_BATCH_MAX_DOC_CHARS = int(os.environ.get("EXTRACTION_BATCH_MAX_DOC_CHARS", "32000"))
# 批量失败时是否并行逐字段提取（注意 API 并发限额）
EXTRACTION_PARALLEL_FIELDS = os.environ.get("EXTRACTION_PARALLEL_FIELDS", "true").lower() in ("1", "true", "yes")
EXTRACTION_PARALLEL_MAX_WORKERS = int(os.environ.get("EXTRACTION_PARALLEL_MAX_WORKERS", "8"))

# ========== 冲突仲裁配置 ==========
CONFIDENCE_THRESHOLD = 0.6

# ========== NER 配置（模型级：spaCy / HanLP；失败时回退规则）==========
# NER_BACKEND: regex | spacy | hanlp | hybrid（hybrid = 优先 spaCy，否则 HanLP，并与规则结果合并）
NER_BACKEND = os.environ.get("NER_BACKEND", "hybrid").strip().lower()
NER_MAX_CHARS = int(os.environ.get("NER_MAX_CHARS", "8000"))
SPACY_NER_MODEL = os.environ.get("SPACY_NER_MODEL", "zh_core_web_sm")
# HanLP 预训练标识，见 tools/ner_extractor._HANLP_PRETRAINED
HANLP_NER_PRESET = os.environ.get("HANLP_NER_PRESET", "msra_electra_small").strip().lower()