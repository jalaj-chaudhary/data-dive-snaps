import io
import time
import zipfile

import pytest
from PIL import Image

from ddsnaps.config import Settings
from ddsnaps.features import DemoExtractor
from ddsnaps.service import Service, ServiceError
from helpers import group_photo_bytes, to_bytes, make_photo


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path / "data", secret_key="test-secret", backend="demo")


@pytest.fixture
def svc(settings):
    service = Service(settings, extractor_factory=lambda name: DemoExtractor())
    yield service
    service.close()


@pytest.fixture
def owner(svc):
    return svc.register("photog@example.com", "Photographer", "password123")["user"]


def upload_groups(svc, owner, event_id, per_group=4):
    """Upload photos for three colour groups. Returns {image_id: group}."""
    files, order = [], []
    for group in ("reds", "greens", "blues"):
        for i in range(per_group):
            files.append((f"{group}_{i}.jpg", group_photo_bytes(group, seed=i)))
            order.append(group)
    out = svc.add_images(owner["id"], event_id, files)
    assert out["accepted"] == len(files) and out["rejected"] == 0
    svc.process_pending(event_id)
    return {r["id"]: g for r, g in zip(out["results"], order)}


# -- accounts -------------------------------------------------------------------
def test_register_login_and_wrong_password(svc):
    reg = svc.register("A@Example.com ", "Asha", "password123")
    assert reg["user"]["email"] == "a@example.com"
    assert svc.user_from_token(reg["token"])["name"] == "Asha"
    assert svc.login("a@example.com", "password123")["user"]["id"] == reg["user"]["id"]
    with pytest.raises(ServiceError) as err:
        svc.login("a@example.com", "nope")
    assert err.value.status == 401
    with pytest.raises(ServiceError) as err:
        svc.login("nobody@example.com", "whatever1")
    assert err.value.status == 401 and err.value.message == "Wrong email or password."


def test_register_validation_and_duplicates(svc):
    svc.register("a@example.com", "Asha", "password123")
    for args in (("a@example.com", "Asha", "password123"),   # duplicate
                 ("not-an-email", "Asha", "password123"),
                 ("b@example.com", "", "password123"),
                 ("b@example.com", "Asha", "short")):
        with pytest.raises(ServiceError):
            svc.register(*args)


def test_login_is_rate_limited(svc):
    svc.register("a@example.com", "Asha", "password123")
    for _ in range(8):
        with pytest.raises(ServiceError):
            svc.login("a@example.com", "wrong", client_key="1.2.3.4")
    with pytest.raises(ServiceError) as err:
        svc.login("a@example.com", "password123", client_key="1.2.3.4")  # even the right one
    assert err.value.status == 429


def test_tampered_session_token_is_rejected(svc):
    token = svc.register("a@example.com", "Asha", "password123")["token"]
    assert svc.user_from_token(token + "x") is None
    assert svc.user_from_token("") is None


def test_registration_can_be_closed(settings):
    closed = Service(settings.with_overrides(allow_registration=False),
                     extractor_factory=lambda n: DemoExtractor())
    with pytest.raises(ServiceError) as err:
        closed.register("a@example.com", "Asha", "password123")
    assert err.value.status == 403
    closed.close()


# -- events ---------------------------------------------------------------------
def test_events_are_private_to_their_owner(svc, owner):
    event = svc.create_event(owner["id"], "Wedding")
    other = svc.register("other@example.com", "Other", "password123")["user"]
    for call in (lambda: svc.get_event(other["id"], event["id"]),
                 lambda: svc.rotate_link(other["id"], event["id"]),
                 lambda: svc.delete_event(other["id"], event["id"]),
                 lambda: svc.add_images(other["id"], event["id"], [("a.jpg", b"x")]),
                 lambda: svc.list_images(other["id"], event["id"])):
        with pytest.raises(ServiceError) as err:
            call()
        assert err.value.status == 404
    assert svc.list_events(other["id"]) == []
    assert [e["id"] for e in svc.list_events(owner["id"])] == [event["id"]]


def test_event_name_is_required_and_bad_ids_are_404(svc, owner):
    with pytest.raises(ServiceError):
        svc.create_event(owner["id"], "   ")
    with pytest.raises(ServiceError) as err:
        svc.get_event(owner["id"], "../../etc")
    assert err.value.status == 404


# -- share links ----------------------------------------------------------------
def test_share_link_valid_tampered_rotated_expired(svc, owner):
    event = svc.create_event(owner["id"], "Sangeet", expires_in_days=7)
    token = event["link_token"]
    assert svc.resolve_link(token)["id"] == event["id"]
    assert svc.public_view(svc.resolve_link(token))["name"] == "Sangeet"

    for bad in (token[:-2] + "xx", "garbage", "", token.split(".")[0]):
        with pytest.raises(ServiceError) as err:
            svc.resolve_link(bad)
        assert err.value.status == 404

    rotated = svc.rotate_link(owner["id"], event["id"])
    assert rotated["link_token"] != token
    with pytest.raises(ServiceError):
        svc.resolve_link(token)                      # old link is dead
    assert svc.resolve_link(rotated["link_token"])   # new one works

    svc._exec("UPDATE events SET expires_at = ? WHERE id = ?", (time.time() - 5, event["id"]))
    with pytest.raises(ServiceError) as err:
        svc.resolve_link(rotated["link_token"])
    assert err.value.status == 404


def test_guessing_links_gets_blocked(svc):
    for _ in range(30):
        with pytest.raises(ServiceError) as err:
            svc.resolve_link("guess", client_key="9.9.9.9")
        assert err.value.status == 404
    with pytest.raises(ServiceError) as err:
        svc.resolve_link("guess", client_key="9.9.9.9")
    assert err.value.status == 429


# -- photos, indexing, search -----------------------------------------------------------
def test_upload_index_and_search(svc, owner):
    event = svc.create_event(owner["id"], "Reception")
    groups = upload_groups(svc, owner, event["id"])
    assert svc.get_event(owner["id"], event["id"])["indexed"] == 12

    row = svc.resolve_link(event["link_token"])
    result = svc.search(row, group_photo_bytes("greens", seed=99), threshold=0.9)
    found = {m["id"] for m in result["matches"]}
    assert found == {i for i, g in groups.items() if g == "greens"}
    assert all(m["score"] >= 0.9 for m in result["matches"])
    assert result["count"] == 4 and result["threshold"] == 0.9

    # a strict-enough threshold is still a valid request, and a PNG query works too
    png_query = group_photo_bytes("reds", seed=5, fmt="PNG")
    assert {m["id"] for m in svc.search(row, png_query, 0.99)["matches"]} <= \
           {i for i, g in groups.items() if g == "reds"}


def test_search_uses_event_default_threshold_and_clamps(svc, owner):
    event = svc.create_event(owner["id"], "Haldi")
    upload_groups(svc, owner, event["id"], per_group=2)
    svc.update_event(owner["id"], event["id"], default_threshold=0.5)
    row = svc.resolve_link(svc.get_event(owner["id"], event["id"])["link_token"])
    assert svc.search(row, group_photo_bytes("reds", 3))["threshold"] == 0.5
    assert svc.search(row, group_photo_bytes("reds", 3), threshold=7)["threshold"] == 1.0
    assert svc.search(row, group_photo_bytes("reds", 3), threshold=-3)["threshold"] == 0.0


def test_bad_uploads_are_rejected_and_names_are_sanitised(svc, owner):
    event = svc.create_event(owner["id"], "Mehendi")
    good = group_photo_bytes("reds", 1)
    out = svc.add_images(owner["id"], event["id"], [
        ("../../etc/passwd.jpg", good),
        ("notes.txt", b"hello"),
        ("empty.jpg", b""),
        ("fake.jpg", b"<html>not an image</html>"),
        ("big.jpg", good + b"0" * (svc.s.max_upload_bytes + 1)),
    ])
    by_name = {r["name"]: r for r in out["results"]}
    assert by_name["passwd.jpg"]["ok"]
    assert out["accepted"] == 1 and out["rejected"] == 4
    assert all(not r["ok"] for n, r in by_name.items() if n != "passwd.jpg")
    # nothing escaped the event folder
    assert not (svc.root.parent / "etc").exists()
    listing = svc.list_images(owner["id"], event["id"])
    assert [i["name"] for i in listing["items"]] == ["passwd.jpg"]


def test_stored_type_comes_from_content_not_filename(svc, owner):
    event = svc.create_event(owner["id"], "Pooja")
    png = to_bytes(make_photo((16, 16, 240), (16, 16, 208)), "PNG")
    iid = svc.add_images(owner["id"], event["id"], [("sneaky.html", png)])["results"][0]["id"]
    path, media = svc.image_path(event["id"], iid, "full")
    assert path.suffix == ".png" and media == "image/png"
    assert svc.image_path(event["id"], iid, "thumb")[1] == "image/jpeg"
    with pytest.raises(ServiceError):
        svc.image_path(event["id"], iid, "../secret")
    with pytest.raises(ServiceError):
        svc.image_path(event["id"], "0" * 32, "thumb")


def test_query_photo_is_never_stored(svc, owner):
    event = svc.create_event(owner["id"], "Reception")
    upload_groups(svc, owner, event["id"], per_group=2)
    before = sorted(p.name for p in svc.root.rglob("*") if p.is_file())
    svc.search(svc.resolve_link(event["link_token"]), group_photo_bytes("blues", 42), 0.5)
    assert sorted(p.name for p in svc.root.rglob("*") if p.is_file()) == before


def test_search_rejects_non_images(svc, owner):
    event = svc.create_event(owner["id"], "Reception")
    row = svc.resolve_link(event["link_token"])
    for data in (b"", b"not an image"):
        with pytest.raises(ServiceError) as err:
            svc.search(row, data, 0.9)
        assert err.value.status == 400


def test_delete_photo_removes_it_from_search_and_disk(svc, owner):
    event = svc.create_event(owner["id"], "Reception")
    groups = upload_groups(svc, owner, event["id"], per_group=3)
    victim = next(i for i, g in groups.items() if g == "reds")
    path, _ = svc.image_path(event["id"], victim, "full")
    thumb, _ = svc.image_path(event["id"], victim, "thumb")
    svc.delete_image(owner["id"], event["id"], victim)
    assert not path.exists() and not thumb.exists()
    result = svc.search(svc.resolve_link(event["link_token"]), group_photo_bytes("reds", 7), 0.9)
    assert victim not in {m["id"] for m in result["matches"]} and result["count"] == 2


def test_delete_event_removes_everything(svc, owner):
    event = svc.create_event(owner["id"], "Reception")
    upload_groups(svc, owner, event["id"], per_group=2)
    folder = svc.root / "events" / event["id"]
    assert folder.exists()
    svc.delete_event(owner["id"], event["id"])
    assert not folder.exists()
    assert svc._one("SELECT COUNT(*) AS n FROM images")["n"] == 0
    with pytest.raises(ServiceError):
        svc.resolve_link(event["link_token"])


def test_zip_download_contains_chosen_originals_with_unique_names(svc, owner):
    event = svc.create_event(owner["id"], "Reception")
    photo = group_photo_bytes("reds", 1)
    out = svc.add_images(owner["id"], event["id"],
                         [("IMG_1.JPG", photo), ("IMG_1.JPG", photo), ("shot.png", photo)])
    ids = [r["id"] for r in out["results"]]
    fileobj, size = svc.build_zip(event["id"], ids + ["0" * 32])  # unknown ids are ignored
    with zipfile.ZipFile(fileobj) as zf:
        assert sorted(zf.namelist()) == ["IMG_1.JPG", "IMG_1_2.JPG", "shot.jpg"]
        assert zf.read("IMG_1.JPG") == photo           # untouched original bytes
    assert size > 0
    with pytest.raises(ServiceError) as err:
        svc.build_zip(event["id"], ["0" * 32])
    assert err.value.status == 404


def test_zip_never_includes_another_events_photos(svc, owner):
    first = svc.create_event(owner["id"], "One")
    second = svc.create_event(owner["id"], "Two")
    secret = svc.add_images(owner["id"], second["id"], [("secret.jpg", group_photo_bytes("reds", 1))])
    with pytest.raises(ServiceError):
        svc.build_zip(first["id"], [secret["results"][0]["id"]])


# -- background worker -------------------------------------------------------------------
def test_worker_indexes_leftover_photos_after_restart(settings, owner_email="o@example.com"):
    factory = lambda name: DemoExtractor()
    first = Service(settings, extractor_factory=factory)
    user = first.register(owner_email, "Owner", "password123")["user"]
    event = first.create_event(user["id"], "Reception")
    first.add_images(user["id"], event["id"], [("a.jpg", group_photo_bytes("reds", 1))])
    assert first.get_event(user["id"], event["id"])["pending"] == 1
    first.close()                                  # "server stopped" before indexing finished

    second = Service(settings, extractor_factory=factory)
    second.start_worker()                          # picks up the pending photo
    try:
        for _ in range(100):
            if second.get_event(user["id"], event["id"])["pending"] == 0:
                break
            time.sleep(0.05)
        assert second.get_event(user["id"], event["id"])["indexed"] == 1
    finally:
        second.close()


def test_unavailable_model_gives_a_clear_error(settings, tmp_path):
    def broken(name):
        raise ImportError("No module named 'tensorflow'")

    svc = Service(settings, extractor_factory=broken)
    user = svc.register("o@example.com", "Owner", "password123")["user"]
    event = svc.create_event(user["id"], "Reception")
    with pytest.raises(ServiceError) as err:
        svc.search(svc.resolve_link(event["link_token"]), group_photo_bytes("reds", 1), 0.9)
    assert err.value.status == 503 and "tensorflow" in err.value.message
    svc.close()
