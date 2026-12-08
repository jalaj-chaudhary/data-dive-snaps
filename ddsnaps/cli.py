"""Command line: build an index of a photo folder, search it, evaluate it.

    python -m ddsnaps index    --images photos/ --out index.npz --backend resnet50
    python -m ddsnaps search   --index index.npz --query me.jpg
    python -m ddsnaps evaluate --index index.npz --images photos/
"""

from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from .config import DEFAULT_THRESHOLDS
from .features import BACKEND_DIMS, get_extractor
from .index import FeatureIndex
from .pipeline import build_index_from_folder, search_with_image


def _progress(done: int, total: int) -> None:
    print(f"\r  indexed {done}/{total}", end="", file=sys.stderr, flush=True)
    if done == total:
        print(file=sys.stderr)


def cmd_index(args) -> int:
    extractor = get_extractor(args.backend)
    index, skipped = build_index_from_folder(args.images, extractor, batch_size=args.batch_size,
                                             progress=_progress)
    index.save(args.out)
    print(f"Saved {index.image_count} photos ({len(index)} vectors, {index.backend}) to {args.out}")
    if skipped:
        print(f"Skipped {len(skipped)} unreadable file(s): {', '.join(skipped[:5])}"
              + (" ..." if len(skipped) > 5 else ""))
    return 0


def cmd_search(args) -> int:
    index = FeatureIndex.load(args.index)
    extractor = get_extractor(index.backend)
    threshold = DEFAULT_THRESHOLDS[index.backend] if args.threshold is None else args.threshold
    hits = search_with_image(index, extractor, args.query, threshold=threshold, max_results=args.top)
    print(f"{len(hits)} photo(s) with similarity >= {threshold:.2f} ({index.backend})")
    for hit in hits:
        print(f"  {hit.score:.4f}  {hit.image_id}")
    return 0


def cmd_evaluate(args) -> int:
    from .evaluate import augmentation_recall

    index = FeatureIndex.load(args.index)
    extractor = get_extractor(index.backend)
    result = augmentation_recall(index, extractor, args.images, n_queries=args.n, seed=args.seed)
    print("Augmentation robustness (distorted copy of a photo used as the query):")
    for key, value in result.items():
        print(f"  {key:10s} {value:.3f}" if key not in ("queries", "skipped") else f"  {key:10s} {int(value)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m ddsnaps", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("index", help="extract features for a folder of photos")
    p.add_argument("--images", required=True, help="folder of photos (searched recursively)")
    p.add_argument("--out", default="index.npz")
    p.add_argument("--backend", default="resnet50", choices=sorted(BACKEND_DIMS))
    p.add_argument("--batch-size", type=int, default=32)
    p.set_defaults(func=cmd_index)

    p = sub.add_parser("search", help="find photos similar to a query photo")
    p.add_argument("--index", required=True)
    p.add_argument("--query", required=True, help="the photo to look for")
    p.add_argument("--threshold", type=float, default=None,
                   help="minimum cosine similarity, 0 to 1 (default depends on the backend)")
    p.add_argument("--top", type=int, default=None, help="maximum number of results")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("evaluate", help="check robustness with augmented queries")
    p.add_argument("--index", required=True)
    p.add_argument("--images", required=True, help="the folder the index was built from")
    p.add_argument("--n", type=int, default=200, help="number of queries")
    p.add_argument("--seed", type=int, default=0)
    p.set_defaults(func=cmd_evaluate)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
