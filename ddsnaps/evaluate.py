"""Honest evaluation helpers.

The original notebook reported precision/recall/F1 = 1.0, but that came from 8
hand-picked pairs that were *all* labelled "similar" (no negatives), so it
measured nothing. Two real checks are provided instead:

``augmentation_recall``  Take photos that are already in the index, distort
    them (rotate, zoom, flip, change brightness) and use the distorted copy as
    the query. A good index should still return the original near the top.
    Needs no labels. It measures robustness to changes in the same photo, not
    "same person in a different photo".

``threshold_sweep``  If you have labels (e.g. one folder per person), search with
    each photo and measure precision / recall / F1 at several thresholds. This
    is the evaluation to use for choosing the similarity threshold.
"""

from __future__ import annotations

import random
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Sequence

import numpy as np
from PIL import Image, ImageEnhance

from .features import Extractor, NoFaceFound, load_rgb
from .index import FeatureIndex


def augment(image: Image.Image, rng: random.Random) -> Image.Image:
    """Random distortions in the same ranges as the original Keras settings
    (rotation 20 deg, zoom 0.2, horizontal flip), plus a brightness change."""
    img = image
    if rng.random() < 0.5:
        img = img.transpose(Image.FLIP_LEFT_RIGHT)
    img = img.rotate(rng.uniform(-20, 20), resample=Image.BILINEAR, fillcolor=(0, 0, 0))
    zoom = rng.uniform(0.8, 1.0)  # keep 80-100% of the frame, then scale back up
    w, h = img.size
    cw, ch = max(1, int(w * zoom)), max(1, int(h * zoom))
    left, top = rng.randint(0, w - cw), rng.randint(0, h - ch)
    img = img.crop((left, top, left + cw, top + ch)).resize((w, h), Image.BILINEAR)
    return ImageEnhance.Brightness(img).enhance(rng.uniform(0.8, 1.2))


def augmentation_recall(
    index: FeatureIndex,
    extractor: Extractor,
    folder,
    n_queries: int = 200,
    ks: Sequence[int] = (1, 5, 10),
    seed: int = 0,
    augment_fn: Callable[[Image.Image, random.Random], Image.Image] = augment,
) -> Dict[str, float]:
    """Recall@k and mean reciprocal rank of the original photo for augmented queries."""
    rng = random.Random(seed)
    folder = Path(folder)
    candidates = index.image_ids
    rng.shuffle(candidates)

    ranks: List[int] = []
    skipped = 0
    for image_id in candidates:
        if len(ranks) >= n_queries:
            break
        try:
            query_image = augment_fn(load_rgb(folder / image_id), rng)
            query = extractor.extract_query(query_image)
        except (NoFaceFound, OSError, ValueError):
            skipped += 1
            continue
        ranked = [h.image_id for h in index.search(query, threshold=-1.0)]
        ranks.append(ranked.index(image_id) + 1 if image_id in ranked else len(ranked) + 1)

    if not ranks:
        raise ValueError("No usable query images were found.")
    arr = np.asarray(ranks)
    result = {f"recall@{k}": float((arr <= k).mean()) for k in ks}
    result["mrr"] = float((1.0 / arr).mean())
    result["queries"] = float(len(ranks))
    result["skipped"] = float(skipped)
    return result


def threshold_sweep(
    index: FeatureIndex,
    labels: Dict[str, str],
    thresholds: Iterable[float] = (0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95),
) -> List[Dict[str, float]]:
    """Leave-one-out precision / recall / F1 for each threshold.

    ``labels`` maps image id -> label (e.g. person name). Each labelled photo is
    used as a query against the rest of the index; a result is correct when it
    has the same label.
    """
    ids = [i for i in index.image_ids if i in labels]
    label_counts: Dict[str, int] = {}
    for i in ids:
        label_counts[labels[i]] = label_counts.get(labels[i], 0) + 1

    rows = []
    for t in thresholds:
        tp = fp = fn = 0
        for image_id in ids:
            relevant = label_counts[labels[image_id]] - 1  # everyone with this label except itself
            found = [h.image_id for h in index.search(index.get(image_id), threshold=t)
                     if h.image_id != image_id and h.image_id in labels]
            hit = sum(1 for f in found if labels[f] == labels[image_id])
            tp += hit
            fp += len(found) - hit
            fn += relevant - hit
        precision = tp / (tp + fp) if (tp + fp) else 0.0
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
        rows.append({"threshold": float(t), "precision": precision, "recall": recall, "f1": f1})
    return rows
