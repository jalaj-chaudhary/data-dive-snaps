import numpy as np
import pytest

from ddsnaps.index import FeatureIndex, l2_normalize


def make_index(dim=8, n=20, seed=0):
    rng = np.random.default_rng(seed)
    idx = FeatureIndex("demo", dim)
    vecs = rng.normal(size=(n, dim)).astype("float32")
    for i, v in enumerate(vecs):
        idx.add(f"img{i}", v)
    return idx, vecs


def test_cosine_matches_sklearn():
    cosine_similarity = pytest.importorskip("sklearn.metrics.pairwise").cosine_similarity
    idx, vecs = make_index()
    query = np.random.default_rng(1).normal(size=(1, 8)).astype("float32")
    expected = cosine_similarity(query, vecs)[0]
    hits = idx.search(query, threshold=-1.0)
    got = {h.image_id: h.score for h in hits}
    for i, want in enumerate(expected):
        assert got[f"img{i}"] == pytest.approx(want, abs=1e-5)
    # best first
    assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)


def test_threshold_and_max_results():
    idx, vecs = make_index()
    hits = idx.search(vecs[3], threshold=0.999)
    assert [h.image_id for h in hits] == ["img3"]
    assert len(idx.search(vecs[3], threshold=-1.0, max_results=5)) == 5


def test_one_image_with_several_vectors_scores_by_best_vector():
    idx = FeatureIndex("face", 3)
    idx.add("group_photo", np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype="float32"))
    idx.add("other", np.array([[0.6, 0.8, 0]], dtype="float32"))
    hits = idx.search(np.array([[0, 0, 1]], dtype="float32"), threshold=0.9)
    assert [h.image_id for h in hits] == ["group_photo"]  # appears once, best vector wins
    assert idx.image_count == 2 and len(idx) == 4


def test_remove_and_get():
    idx, vecs = make_index()
    idx.remove("img3")
    assert "img3" not in idx
    assert idx.search(vecs[3], threshold=0.999) == []
    assert idx.get("img4").shape == (1, 8)
    idx.remove("does-not-exist")  # no error


def test_save_load_roundtrip(tmp_path):
    idx, vecs = make_index()
    path = tmp_path / "sub" / "index.npz"
    idx.save(path)
    assert not list(tmp_path.glob("**/*.tmp"))
    loaded = FeatureIndex.load(path)  # loads with allow_pickle=False
    assert loaded.backend == "demo" and loaded.dim == 8 and len(loaded) == 20
    assert [h.image_id for h in loaded.search(vecs[7], 0.999)] == ["img7"]


def test_empty_index_roundtrip_and_search(tmp_path):
    idx = FeatureIndex("demo", 4)
    assert idx.search(np.ones(4), 0.5) == []
    idx.save(tmp_path / "e.npz")
    assert len(FeatureIndex.load(tmp_path / "e.npz")) == 0


def test_dimension_mismatch_is_rejected():
    idx, _ = make_index(dim=8)
    with pytest.raises(ValueError):
        idx.add("bad", np.ones(5))
    with pytest.raises(ValueError):
        idx.search(np.ones(5), 0.5)


def test_zero_vector_does_not_crash():
    assert np.all(np.isfinite(l2_normalize(np.zeros((2, 4)))))
