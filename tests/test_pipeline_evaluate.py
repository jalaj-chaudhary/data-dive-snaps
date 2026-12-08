import random

import numpy as np
import pytest
from PIL import Image

from ddsnaps.evaluate import augment, augmentation_recall, threshold_sweep
from ddsnaps.features import DemoExtractor, load_rgb
from ddsnaps.index import FeatureIndex
from ddsnaps.pipeline import build_index_from_folder, list_images, search_with_image
from helpers import make_photo, random_unique_photo


@pytest.fixture
def folder(tmp_path):
    rng = random.Random(1)
    seen = set()
    root = tmp_path / "photos"
    (root / "sub").mkdir(parents=True)
    for i in range(25):
        img = random_unique_photo(rng)
        key = DemoExtractor().extract(img).tobytes()
        if key in seen:
            continue
        seen.add(key)
        img.save(root / ("sub" if i % 2 else ".") / f"p{i}.png")
    (root / "notes.txt").write_text("not an image")
    (root / "broken.jpg").write_bytes(b"this is not a jpeg")
    return root


def test_list_images_filters_by_extension(folder):
    names = {p.name for p in list_images(folder)}
    assert "notes.txt" not in names and "broken.jpg" in names and "p0.png" in names
    assert all(p.parent == folder for p in list_images(folder, recursive=False))


def test_build_index_skips_unreadable_files(folder):
    progress = []
    index, skipped = build_index_from_folder(folder, DemoExtractor(), batch_size=4,
                                             progress=lambda done, total: progress.append((done, total)))
    assert skipped == ["broken.jpg"]
    assert index.image_count == len(list_images(folder)) - 1
    assert progress[-1][0] == progress[-1][1]


def test_search_with_image_finds_itself(folder):
    index, _ = build_index_from_folder(folder, DemoExtractor())
    hits = search_with_image(index, DemoExtractor(), folder / "p4.png", threshold=0.99, max_results=3)
    assert hits and hits[0].image_id == "p4.png" and hits[0].score == pytest.approx(1.0, abs=1e-4)


def test_load_rgb_handles_transparency_and_palette(tmp_path):
    rgba = Image.new("RGBA", (10, 10), (255, 0, 0, 0))     # fully transparent
    rgba.save(tmp_path / "a.png")
    pal = Image.new("P", (10, 10))
    pal.info["transparency"] = 0
    pal.save(tmp_path / "b.png", transparency=0)
    for name in ("a.png", "b.png"):
        img = load_rgb(tmp_path / name)
        assert img.mode == "RGB"
    assert load_rgb(tmp_path / "a.png").getpixel((1, 1)) == (255, 255, 255)  # white, not black
    big = Image.new("RGB", (400, 200))
    big.save(tmp_path / "big.png")
    assert max(load_rgb(tmp_path / "big.png", max_side=100).size) == 100


def test_augment_is_seeded_and_keeps_size():
    img = make_photo((16, 240, 16), (240, 16, 16), seed=1, size=(80, 60))
    a = augment(img, random.Random(7))
    b = augment(img, random.Random(7))
    assert a.size == img.size and a.mode == "RGB"
    assert np.array_equal(np.asarray(a), np.asarray(b))
    assert not np.array_equal(np.asarray(a), np.asarray(img))


def test_augmentation_recall_is_perfect_without_distortion(folder):
    index, _ = build_index_from_folder(folder, DemoExtractor())
    result = augmentation_recall(index, DemoExtractor(), folder, n_queries=10,
                                 augment_fn=lambda img, rng: img)
    assert result["recall@1"] == 1.0 and result["mrr"] == 1.0 and result["queries"] == 10


def test_augmentation_recall_runs_with_real_distortions(folder):
    index, _ = build_index_from_folder(folder, DemoExtractor())
    result = augmentation_recall(index, DemoExtractor(), folder, n_queries=10, seed=3)
    assert 0.0 <= result["recall@10"] <= 1.0 and 0.0 < result["mrr"] <= 1.0


def test_threshold_sweep_precision_recall_tradeoff():
    idx = FeatureIndex("demo", 2)
    labels = {}
    for i, angle in enumerate((0.0, 0.05, 0.10)):          # person A: tight cluster
        idx.add(f"a{i}", [np.cos(angle), np.sin(angle)]); labels[f"a{i}"] = "A"
    for i, angle in enumerate((1.2, 1.25)):                # person B: another cluster
        idx.add(f"b{i}", [np.cos(angle), np.sin(angle)]); labels[f"b{i}"] = "B"
    rows = {r["threshold"]: r for r in threshold_sweep(idx, labels, thresholds=(0.0, 0.9, 0.9999))}
    assert rows[0.9]["precision"] == 1.0 and rows[0.9]["recall"] == 1.0 and rows[0.9]["f1"] == 1.0
    assert rows[0.0]["precision"] < 1.0 and rows[0.0]["recall"] == 1.0   # too loose: wrong people included
    assert rows[0.9999]["recall"] < 1.0                                   # too strict: misses people
