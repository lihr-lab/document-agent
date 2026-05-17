"""
RAG 检索工具（独立于 Agent，可单独调用）
"""
from typing import List
import numpy as np


class RAGRetriever:
    """基于向量相似度的文本检索器"""

    def __init__(self, embedder_model: str = "shibing624/text2vec-base-chinese"):
        from sentence_transformers import SentenceTransformer
        self.embedder = SentenceTransformer(embedder_model)
        self.documents: List[str] = []
        self.doc_vectors = None

    def index_documents(self, documents: List[str]):
        """构建文档向量索引"""
        self.documents = documents
        if documents:
            self.doc_vectors = self.embedder.encode(documents)

    def search(self, query: str, top_k: int = 5, min_score: float = 0.1) -> List[str]:
        """语义搜索"""
        if not self.documents or self.doc_vectors is None:
            return []

        query_vec = self.embedder.encode([query])
        similarities = np.dot(self.doc_vectors, query_vec.T).flatten()
        top_indices = np.argsort(similarities)[-top_k:][::-1]

        results = []
        for idx in top_indices:
            if similarities[idx] >= min_score:
                results.append(self.documents[idx])
        return results