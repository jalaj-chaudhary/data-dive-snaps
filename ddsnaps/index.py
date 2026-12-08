"""In-memory vector index with cosine-similarity search.

All stored vectors are L2-normalised, so cosine similarity is just a dot
product. That gives the same numbers as sklearn's ``cosine_similarity`` used in
the original notebook, without the extra dependency.

One image can own several vectors (the face backend stores one per face). A
search scores each image by its best-matching vector.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import numpy as np


def l2_normalize(x, eps: float = 1e-12) -> np.ndarray:
    x = np.asarray(x, dtype=np.float32)
    if x.ndim == 1:
        x = x[None, :]
    norms = np.linalg.norm(x, axis=1, keepdims=True)
    return x / np.maximum(norms, eps)


@dataclass(frozen=True)
class Hit:
    image_id: str
    score: float


class FeatureIndex:
    def __init__(self, backend: str, dim: int):
        self.backend = backend
        self.dim = int(dim)
        self._emb = np.zeros((0, self.dim), dtype=np.float32)
        self._ids: List[str] = []
        self._cache: Optional[tuple] = None  # (unique ids, inverse) for searching
        self._lock = threading.RLock()       # the indexing worker and searches run in different threads

    # -- bookkeeping -----------------------------------------------------------
    def __len__(self) -> int:
        return len(self._ids)

    @property
    def image_ids(self) -> List[str]:
        return list(dict.fromkeys(self._ids))

    @property
    def image_count(self) -> int:
        return len(set(self._ids))

    def __contains__(self, image_id: str) -> bool:
        return image_id in self._ids

    # -- editing ----------------------------------------------------------------
    def add(self, image_id: str, embeddings) -> int:
        """Add the vectors of one image. Returns how many vectors were stored."""
        emb = l2_normalize(embeddings)
        if emb.shape[0] == 0:
            return 0
        if emb.shape[1] != self.dim:
            raise ValueError(f"expected vectors of length {self.dim}, got {emb.shape[1]}")
        with self._lock:
            self._emb = np.vstack([self._emb, emb])
            self._ids.extend([image_id] * emb.shape[0])
            self._cache = None
        return int(emb.shape[0])

    def remove(self, image_id: str) -> None:
        with self._lock:
            keep = np.array([i != image_id for i in self._ids], dtype=bool)
            if keep.all():
                return
            self._emb = self._emb[keep]
            self._ids = [i for i, k in zip(self._ids, keep) if k]
            self._cache = None

    def get(self, image_id: str) -> np.ndarray:
        with self._lock:
            rows = np.array([i == image_id for i in self._ids], dtype=bool)
            return self._emb[rows].copy()

    # -- search -----------------------------------------------------------------
    def search(self, query, threshold: float = 0.9, max_results: Optional[int] = None) -> List[Hit]:
        """Images whose best cosine similarity to ``query`` is >= ``threshold``.

        ``query`` is one or more vectors. Results are sorted best first.
        """
        q = l2_normalize(query)
        with self._lock:
            if not self._ids:
                return []
            if q.shape[1] != self.dim:
                raise ValueError(f"query has {q.shape[1]} dims, index has {self.dim}")
            row_best = (self._emb @ q.T).max(axis=1)

            if self._cache is None:
                uniq, inverse = np.unique(np.asarray(self._ids), return_inverse=True)
                self._cache = (uniq, inverse.reshape(-1))
            uniq, inverse = self._cache
        best = np.full(len(uniq), -np.inf, dtype=np.float32)
        np.maximum.at(best, inverse, row_best)

        hits: List[Hit] = []
        for j in np.argsort(-best, kind="stable"):
            score = float(min(best[j], 1.0))
            if score < threshold:
                break
            hits.append(Hit(str(uniq[j]), score))
            if max_results and len(hits) >= max_results:
                break
        return hits

    # -- persistence ------------------------------------------------------------
    def save(self, path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        with self._lock:
            emb = self._emb.copy()
            ids = np.asarray(self._ids, dtype=str) if self._ids else np.array([], dtype="U1")
        with open(tmp, "wb") as fh:
            np.savez_compressed(
                fh,
                emb=emb,
                ids=ids,
                backend=np.asarray(self.backend),
                dim=np.asarray(self.dim),
            )
        os.replace(tmp, path)  # atomic: a crash never leaves a half-written index

    @classmethod
    def load(cls, path) -> "FeatureIndex":
        with np.load(path, allow_pickle=False) as data:
            index = cls(str(data["backend"]), int(data["dim"]))
            index._emb = data["emb"].astype(np.float32)
            index._ids = [str(i) for i in data["ids"]]
        return index
