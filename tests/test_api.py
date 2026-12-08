"""HTTP-level tests. They are skipped automatically unless fastapi and httpx are installed
(pip install -r requirements-dev.txt)."""

import io
import time
import zipfile

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
from fastapi.testclient import TestClient  # noqa: E402

from backend.main import create_app  # noqa: E402
from ddsnaps.config import Settings  # noqa: E402
from ddsnaps.features import DemoExtractor  # noqa: E402
from ddsnaps.service import Service  # noqa: E402
from helpers import group_photo_bytes  # noqa: E402


@pytest.fixture
def client(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", secret_key="test-secret", backend="demo",
                        frontend_dist=None)
    service = Service(settings, extractor_factory=lambda name: DemoExtractor())
    with TestClient(create_app(settings, service)) as test_client:  # `with` starts the indexing worker
        yield test_client
    service.close()


def signup(client, email="photog@example.com"):
    res = client.post("/api/auth/register", json={"email": email, "name": "Photog", "password": "password123"})
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['token']}"}


def test_full_photographer_and_guest_flow(client):
    auth = signup(client)

    created = client.post("/api/events", json={"name": "Priya and Rahul"}, headers=auth)
    assert created.status_code == 201
    event = created.json()

    files = [("files", (f"{g}_{i}.jpg", group_photo_bytes(g, i), "image/jpeg"))
             for g in ("reds", "greens") for i in range(3)]
    up = client.post(f"/api/events/{event['id']}/images", files=files, headers=auth)
    assert up.status_code == 202 and up.json()["accepted"] == 6

    for _ in range(100):  # wait for the background indexer
        state = client.get(f"/api/events/{event['id']}", headers=auth).json()
        if state["pending"] == 0:
            break
        time.sleep(0.05)
    assert state["indexed"] == 6

    token = event["link_token"]
    info = client.get(f"/api/public/{token}")
    assert info.status_code == 200 and info.json()["name"] == "Priya and Rahul"
    assert info.headers["referrer-policy"] == "no-referrer"

    search = client.post(f"/api/public/{token}/search", data={"threshold": "0.9"},
                         files={"file": ("me.jpg", group_photo_bytes("greens", 50), "image/jpeg")})
    assert search.status_code == 200
    matches = search.json()["matches"]
    assert len(matches) == 3 and all(m["name"].startswith("greens") for m in matches)

    thumb = client.get(f"/api/public/{token}/images/{matches[0]['id']}/thumb")
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg"

    download = client.post(f"/api/public/{token}/download", json={"image_ids": [m["id"] for m in matches]})
    assert download.status_code == 200 and download.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(download.content)) as zf:
        assert len(zf.namelist()) == 3


def test_access_control(client):
    auth = signup(client)
    other = signup(client, "other@example.com")
    event = client.post("/api/events", json={"name": "Private"}, headers=auth).json()

    assert client.get("/api/events").status_code == 401                              # no login
    assert client.get(f"/api/events/{event['id']}", headers=other).status_code == 404  # someone else's
    assert client.get("/api/public/not-a-real-token").status_code == 404
    forged = event["link_token"][:-3] + "AAA"
    assert client.get(f"/api/public/{forged}").status_code == 404

    rotated = client.post(f"/api/events/{event['id']}/rotate-link", headers=auth).json()
    assert client.get(f"/api/public/{event['link_token']}").status_code == 404        # old link dead
    assert client.get(f"/api/public/{rotated['link_token']}").status_code == 200


def test_bad_inputs_get_clear_errors(client):
    auth = signup(client)
    event = client.post("/api/events", json={"name": "E"}, headers=auth).json()
    token = event["link_token"]
    not_image = client.post(f"/api/public/{token}/search",
                            files={"file": ("x.jpg", b"nope", "image/jpeg")})
    assert not_image.status_code == 400
    bad_upload = client.post(f"/api/events/{event['id']}/images",
                             files=[("files", ("x.txt", b"hello", "text/plain"))], headers=auth)
    assert bad_upload.status_code == 202 and bad_upload.json()["rejected"] == 1
    assert client.post("/api/auth/login", json={"email": "photog@example.com", "password": "wrong"}
                       ).status_code == 401
