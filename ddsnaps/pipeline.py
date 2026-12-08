"""Folder-level helpers: index a folder of photos, query it. Used by the CLI and the notebook."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, List, Optional, Tuple

from PIL import Image

from .config import IMAGE_EXTENSIONS
from .features import Extractor, load_rgb
from .index import FeatureIndex, Hit


def list_images(folder, recursive: bool = True) -> List[Path]:
    folder = Path(folder)
    pattern = "**/*" if recursive else "*"
    return sorted(
        p for p in folder.glob(pattern) if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    )


def build_index_from_folder(
    folder,
    extractor: Extractor,
    batch_size: int = 32,
    recursive: bool = True,
    max_side: int = 2000,
    progress: Optional[Callable[[int, int], None]] = None,
) -> Tuple[FeatureIndex, List[str]]:
    """Extract features for every image in ``folder``.

    Image ids are paths relative to ``folder`` (with forward slashes).
    Returns ``(index, skipped)`` where ``skipped`` lists unreadable files.
    """
    folder = Path(folder)
    paths = list_images(folder, recursive)
    index = FeatureIndex(extractor.name, extractor.dim)
    skipped: List[str] = []

    for start in range(0, len(paths), batch_size):
        images, ids = [], []
        for path in paths[start:start + batch_size]:
            rel = path.relative_to(folder).as_posix()
            try:
                images.append(load_rgb(path, max_side=max_side))
                ids.append(rel)
            except (OSError, ValueError, Image.DecompressionBombError):
                skipped.append(rel)
        if images:
            for image_id, vectors in zip(ids, extractor.extract_batch(images)):
                index.add(image_id, vectors)
        if progress:
            progress(min(start + batch_size, len(paths)), len(paths))
    return index, skipped


def search_with_image(
    index: FeatureIndex,
    extractor: Extractor,
    query_path,
    threshold: float = 0.9,
    max_results: Optional[int] = None,
) -> List[Hit]:
    query = extractor.extract_query(load_rgb(query_path))
    return index.search(query, threshold=threshold, max_results=max_results)
