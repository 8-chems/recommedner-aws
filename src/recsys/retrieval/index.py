"""Exact inner-product retrieval with FAISS (cosine, as vectors are normalised)."""
import faiss
import numpy as np


class ItemIndex:
    def __init__(self, vectors: np.ndarray):
        """vectors[0] is the padding item and is not indexed."""
        data = np.ascontiguousarray(vectors[1:], dtype=np.float32)
        self.index = faiss.IndexIDMap(faiss.IndexFlatIP(data.shape[1]))
        self.index.add_with_ids(data, np.arange(1, len(vectors), dtype=np.int64))

    def search(self, query: np.ndarray, n: int):
        scores, ids = self.index.search(np.asarray(query, np.float32).reshape(1, -1),
                                        min(n, self.index.ntotal))
        return ids[0].tolist(), scores[0].tolist()
