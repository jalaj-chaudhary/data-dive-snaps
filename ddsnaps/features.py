"""Feature extractors: turn a photo into one or more embedding vectors.

Backends
--------
resnet50  Pre-trained ResNet-50 (ImageNet weights, frozen) with global average
          pooling -> one 2048-d vector per photo. This is the original Data
          Dive Snaps approach. No training or fine-tuning is done.
face      Face embeddings (InsightFace, ONNX runtime) -> one 512-d vector per
          detected face. Much better for "find the photos that contain me".
demo      A tiny colour-histogram extractor with no dependencies. It exists
          only so the tests and a first smoke-run work without TensorFlow. It is
          not a real retrieval model.

Heavy libraries are imported lazily, so importing this module is cheap.
"""

from __future__ import annotations

import os
from typing import List

import numpy as np
from PIL import Image, ImageOps

BACKEND_DIMS = {"resnet50": 2048, "face": 512, "demo": 512}


class NoFaceFound(Exception):
    """The query photo has no detectable face (face backend only)."""


def load_rgb(source, max_side: int | None = None) -> Image.Image:
    """Open an image from a path / file object and return a clean RGB image.

    Handles EXIF rotation, palette images with transparency (the warning in the
    original notebook) and, optionally, shrinks very large photos.
    """
    img = Image.open(source)
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[-1])
        img = background
    else:
        img = img.convert("RGB")
    if max_side and max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.LANCZOS)
    return img


class Extractor:
    """Base class. Subclasses return float32 arrays of shape (n_vectors, dim)."""

    name = "base"
    dim = 0

    def extract_batch(self, images: List[Image.Image]) -> List[np.ndarray]:
        raise NotImplementedError

    def extract(self, image: Image.Image) -> np.ndarray:
        return self.extract_batch([image])[0]

    def extract_query(self, image: Image.Image) -> np.ndarray:
        """Vectors for a *query* photo (selfie / upload)."""
        return self.extract(image)


class ResNet50Extractor(Extractor):
    name = "resnet50"
    dim = 2048

    def __init__(self, batch_size: int = 32):
        os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
        # Works with Keras 2.x (TF <= 2.15) and Keras 3 (TF >= 2.16).
        from keras.applications.resnet50 import ResNet50, preprocess_input

        self._preprocess = preprocess_input
        self._model = ResNet50(weights="imagenet", include_top=False, pooling="avg")
        self._batch_size = batch_size

    @staticmethod
    def _to_array(image: Image.Image) -> np.ndarray:
        return np.asarray(image.resize((224, 224), Image.BILINEAR), dtype="float32")

    def extract_batch(self, images: List[Image.Image]) -> List[np.ndarray]:
        out: List[np.ndarray] = []
        for start in range(0, len(images), self._batch_size):
            chunk = images[start:start + self._batch_size]
            batch = self._preprocess(np.stack([self._to_array(im) for im in chunk]))
            feats = self._model.predict(batch, verbose=0)
            out.extend(f.reshape(1, -1).astype("float32") for f in feats)
        return out


class FaceExtractor(Extractor):
    name = "face"
    dim = 512
    _DETECT_MAX_SIDE = 2000

    def __init__(self, model_name: str = "buffalo_l", det_size=(640, 640)):
        from insightface.app import FaceAnalysis

        self._app = FaceAnalysis(name=model_name, providers=["CPUExecutionProvider"])
        self._app.prepare(ctx_id=-1, det_size=det_size)

    def _faces(self, image: Image.Image):
        if max(image.size) > self._DETECT_MAX_SIDE:
            image = image.copy()
            image.thumbnail((self._DETECT_MAX_SIDE, self._DETECT_MAX_SIDE), Image.LANCZOS)
        bgr = np.asarray(image)[:, :, ::-1].copy()  # RGB -> BGR for OpenCV-style models
        return self._app.get(bgr)

    def extract(self, image: Image.Image) -> np.ndarray:
        faces = self._faces(image)
        if not faces:
            return np.zeros((0, self.dim), dtype="float32")
        return np.stack([f.normed_embedding for f in faces]).astype("float32")

    def extract_batch(self, images: List[Image.Image]) -> List[np.ndarray]:
        return [self.extract(im) for im in images]

    def extract_query(self, image: Image.Image) -> np.ndarray:
        faces = self._faces(image)
        if not faces:
            raise NoFaceFound("No face found in this photo. Try a clearer, front-facing one.")
        largest = max(faces, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]))
        return largest.normed_embedding.reshape(1, -1).astype("float32")


class DemoExtractor(Extractor):
    """512-bin RGB colour histogram. For tests and smoke runs only."""

    name = "demo"
    dim = 512

    def extract_batch(self, images: List[Image.Image]) -> List[np.ndarray]:
        out = []
        for image in images:
            small = np.asarray(image.convert("RGB").resize((64, 64)), dtype=np.uint8) >> 5
            idx = (
                (small[..., 0].astype(np.int64) << 6)
                | (small[..., 1].astype(np.int64) << 3)
                | small[..., 2].astype(np.int64)
            )
            hist = np.bincount(idx.ravel(), minlength=512).astype("float32")
            out.append(hist.reshape(1, -1))
        return out


def get_extractor(name: str) -> Extractor:
    name = (name or "").lower()
    if name == "resnet50":
        return ResNet50Extractor()
    if name == "face":
        return FaceExtractor()
    if name == "demo":
        return DemoExtractor()
    raise ValueError(f"Unknown backend {name!r}. Choose resnet50, face or demo.")
