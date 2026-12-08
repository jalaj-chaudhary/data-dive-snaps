"""Synthetic photos for tests: two-colour images whose colours sit in the middle of the
demo extractor's histogram bins, so small noise / JPEG artefacts never change the result."""

import io
import random

import numpy as np
from PIL import Image

BIN_CENTRES = (16, 48, 80, 112, 144, 176, 208, 240)

# Each group uses its own pair of colours, with no histogram bin shared between groups.
GROUPS = {
    "reds": ((240, 16, 16), (208, 16, 16)),
    "greens": ((16, 240, 16), (16, 208, 16)),
    "blues": ((16, 16, 240), (16, 16, 208)),
}


def make_photo(colour_a, colour_b, seed=0, size=(96, 72)) -> Image.Image:
    rng = np.random.default_rng(seed)
    arr = np.zeros((size[1], size[0], 3), dtype=np.int16)
    arr[:, : size[0] // 2] = colour_a
    arr[:, size[0] // 2:] = colour_b
    arr += rng.integers(-5, 6, size=arr.shape)
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")


def to_bytes(image: Image.Image, fmt="JPEG") -> bytes:
    buf = io.BytesIO()
    image.save(buf, fmt, quality=92) if fmt == "JPEG" else image.save(buf, fmt)
    return buf.getvalue()


def group_photo_bytes(group: str, seed: int, fmt="JPEG") -> bytes:
    a, b = GROUPS[group]
    return to_bytes(make_photo(a, b, seed), fmt)


def random_unique_photo(rng: random.Random) -> Image.Image:
    pick = lambda: tuple(rng.choice(BIN_CENTRES) for _ in range(3))
    return make_photo(pick(), pick(), seed=rng.randint(0, 10**6))
