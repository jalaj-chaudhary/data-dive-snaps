import random

import pytest

from ddsnaps.cli import main
from helpers import random_unique_photo


def test_index_search_evaluate_roundtrip(tmp_path, capsys):
    photos = tmp_path / "photos"
    photos.mkdir()
    rng = random.Random(4)
    for i in range(12):
        random_unique_photo(rng).save(photos / f"p{i}.png")
    index_path = tmp_path / "index.npz"

    assert main(["index", "--images", str(photos), "--out", str(index_path), "--backend", "demo"]) == 0
    assert index_path.exists()

    assert main(["search", "--index", str(index_path), "--query", str(photos / "p3.png"),
                 "--threshold", "0.99", "--top", "3"]) == 0
    out = capsys.readouterr().out
    assert "p3.png" in out and "1.0000" in out

    assert main(["evaluate", "--index", str(index_path), "--images", str(photos), "--n", "5"]) == 0
    assert "recall@1" in capsys.readouterr().out


def test_unknown_backend_is_rejected(tmp_path):
    with pytest.raises(SystemExit):
        main(["index", "--images", str(tmp_path), "--backend", "nope"])
