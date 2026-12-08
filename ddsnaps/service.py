"""Application logic: accounts, events, photos, indexing, search, downloads.

There is no HTTP code in this file. ``backend/main.py`` is a thin FastAPI layer
on top, so everything here can be tested directly (see tests/test_service.py).
"""

from __future__ import annotations

import io
import logging
import os
import queue
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
import warnings
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from PIL import Image, UnidentifiedImageError

from .config import DEFAULT_THRESHOLDS, Settings
from .features import BACKEND_DIMS, Extractor, NoFaceFound, get_extractor, load_rgb
from .index import FeatureIndex
from .security import (LinkSigner, RateLimiter, SessionSigner, hash_password,
                       verify_password)

log = logging.getLogger("ddsnaps")

MAX_ZIP_IMAGES = 2000
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_FORMAT_TO_EXT = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "BMP": ".bmp"}
_EXT_ALIASES = {".jpg": {".jpg", ".jpeg"}, ".png": {".png"}, ".webp": {".webp"}, ".bmp": {".bmp"}}
_MEDIA_TYPES = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".bmp": "image/bmp"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY,
  email TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  password_hash TEXT NOT NULL,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  id TEXT PRIMARY KEY,
  owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  link_version INTEGER NOT NULL DEFAULT 1,
  backend TEXT NOT NULL,
  default_threshold REAL NOT NULL,
  created_at REAL NOT NULL,
  expires_at REAL
);
CREATE TABLE IF NOT EXISTS images (
  id TEXT PRIMARY KEY,
  event_id TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  original_name TEXT NOT NULL,
  stored_name TEXT NOT NULL,
  size INTEGER NOT NULL,
  width INTEGER NOT NULL,
  height INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  faces INTEGER NOT NULL DEFAULT 0,
  created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_images_event ON images(event_id, status, created_at);
"""


class ServiceError(Exception):
    """An error that should be shown to the user, with an HTTP-style status."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _clean_filename(name: Optional[str]) -> str:
    name = (name or "photo").replace("\\", "/").split("/")[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip().strip(".")
    return name[:120] or "photo"


def _unique_name(name: str, used: set) -> str:
    base, ext = os.path.splitext(name)
    candidate, n = name, 2
    while candidate.lower() in used:
        candidate = f"{base}_{n}{ext}"
        n += 1
    used.add(candidate.lower())
    return candidate


class Service:
    def __init__(self, settings: Settings,
                 extractor_factory: Callable[[str], Extractor] = get_extractor):
        self.s = settings
        self.root = Path(settings.data_dir)
        (self.root / "events").mkdir(parents=True, exist_ok=True)

        self._db_lock = threading.RLock()
        self._db = sqlite3.connect(self.root / "app.db", check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript(_SCHEMA)
        self._db.commit()

        self._links = LinkSigner(settings.secret_key)
        self._sessions = SessionSigner(settings.secret_key)
        self.login_limiter = RateLimiter(max_failures=8, window_seconds=15 * 60)
        self.link_limiter = RateLimiter(max_failures=30, window_seconds=10 * 60)
        self.register_limiter = RateLimiter(max_failures=20, window_seconds=3600)
        self._dummy_hash = hash_password("not-a-real-password")  # evens out login timing

        self._extractor_factory = extractor_factory
        self._extractors: Dict[str, Extractor] = {}
        self._extractor_lock = threading.Lock()
        self._infer_lock = threading.Lock()  # the model runs one request at a time

        self._indexes: Dict[str, FeatureIndex] = {}
        self._index_lock = threading.Lock()
        self._event_locks: Dict[str, threading.RLock] = defaultdict(threading.RLock)
        self._event_locks_guard = threading.Lock()

        self._queue: "queue.Queue[Optional[str]]" = queue.Queue()
        self._worker: Optional[threading.Thread] = None

    # ------------------------------------------------------------------ database
    def _exec(self, sql: str, params: tuple = ()) -> None:
        with self._db_lock:
            self._db.execute(sql, params)
            self._db.commit()

    def _one(self, sql: str, params: tuple = ()):
        with self._db_lock:
            return self._db.execute(sql, params).fetchone()

    def _all(self, sql: str, params: tuple = ()):
        with self._db_lock:
            return self._db.execute(sql, params).fetchall()

    def close(self) -> None:
        self.stop_worker()
        with self._db_lock:
            self._db.close()

    # ------------------------------------------------------------------ accounts
    def register(self, email: str, name: str, password: str, client_key: str = "") -> dict:
        if not self.s.allow_registration:
            raise ServiceError(403, "Registration is closed on this server.")
        if client_key and self.register_limiter.blocked(client_key):
            raise ServiceError(429, "Too many sign-ups from this address. Try again later.")
        email = (email or "").strip().lower()
        name = (name or "").strip()
        if not _EMAIL_RE.match(email) or len(email) > 254:
            raise ServiceError(400, "Enter a valid email address.")
        if not 1 <= len(name) <= 80:
            raise ServiceError(400, "Enter your name (up to 80 characters).")
        if not 8 <= len(password or "") <= 200:
            raise ServiceError(400, "Password must be 8 to 200 characters.")
        user_id = uuid.uuid4().hex
        try:
            self._exec("INSERT INTO users (id, email, name, password_hash, created_at) VALUES (?,?,?,?,?)",
                       (user_id, email, name, hash_password(password), time.time()))
        except sqlite3.IntegrityError:
            raise ServiceError(409, "An account with this email already exists.")
        if client_key:
            self.register_limiter.failure(client_key)  # counts every sign-up from this address
        return self._session_payload({"id": user_id, "email": email, "name": name})

    def login(self, email: str, password: str, client_key: str = "") -> dict:
        key = f"{client_key}|{(email or '').strip().lower()}"
        if self.login_limiter.blocked(key):
            raise ServiceError(429, "Too many failed attempts. Try again in a few minutes.")
        row = self._one("SELECT * FROM users WHERE email = ?", ((email or "").strip().lower(),))
        ok = verify_password(password or "", row["password_hash"] if row else self._dummy_hash)
        if not (row and ok):
            self.login_limiter.failure(key)
            raise ServiceError(401, "Wrong email or password.")
        self.login_limiter.reset(key)
        return self._session_payload({"id": row["id"], "email": row["email"], "name": row["name"]})

    def _session_payload(self, user: dict) -> dict:
        return {"token": self._sessions.make(user["id"], self.s.session_hours * 3600), "user": user}

    def user_from_token(self, token: str) -> Optional[dict]:
        user_id = self._sessions.parse(token or "")
        if not user_id:
            return None
        row = self._one("SELECT id, email, name FROM users WHERE id = ?", (user_id,))
        return dict(row) if row else None

    # ------------------------------------------------------------------ events
    def _event_dir(self, event_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{32}", event_id or ""):
            raise ServiceError(404, "Event not found.")
        return self.root / "events" / event_id

    def _event_lock(self, event_id: str) -> threading.RLock:
        with self._event_locks_guard:
            return self._event_locks[event_id]

    def _owned_event(self, owner_id: str, event_id: str):
        row = None
        if re.fullmatch(r"[0-9a-f]{32}", event_id or ""):
            row = self._one("SELECT * FROM events WHERE id = ? AND owner_id = ?", (event_id, owner_id))
        if not row:
            raise ServiceError(404, "Event not found.")
        return row

    def _counts(self, event_id: str) -> dict:
        rows = self._all("SELECT status, COUNT(*) AS n FROM images WHERE event_id = ? GROUP BY status",
                         (event_id,))
        by = {r["status"]: r["n"] for r in rows}
        return {"photos": sum(by.values()), "indexed": by.get("done", 0),
                "pending": by.get("pending", 0), "failed": by.get("failed", 0)}

    def _owner_view(self, row) -> dict:
        return {
            "id": row["id"], "name": row["name"], "description": row["description"],
            "backend": row["backend"], "default_threshold": row["default_threshold"],
            "created_at": row["created_at"], "expires_at": row["expires_at"],
            "link_token": self._links.make(row["id"], row["link_version"]),
            **self._counts(row["id"]),
        }

    def create_event(self, owner_id: str, name: str, description: str = "",
                     expires_in_days: Optional[int] = None) -> dict:
        name = (name or "").strip()
        if not 1 <= len(name) <= 120:
            raise ServiceError(400, "Give the event a name (up to 120 characters).")
        backend = self.s.backend
        if backend not in BACKEND_DIMS:
            raise ServiceError(500, f"Server is configured with an unknown backend {backend!r}.")
        now = time.time()
        expires = now + expires_in_days * 86400 if expires_in_days else None
        event_id = uuid.uuid4().hex
        self._exec(
            "INSERT INTO events (id, owner_id, name, description, backend, default_threshold,"
            " created_at, expires_at) VALUES (?,?,?,?,?,?,?,?)",
            (event_id, owner_id, name, (description or "").strip()[:1000], backend,
             DEFAULT_THRESHOLDS[backend], now, expires))
        (self._event_dir(event_id) / "originals").mkdir(parents=True, exist_ok=True)
        (self._event_dir(event_id) / "thumbs").mkdir(parents=True, exist_ok=True)
        return self.get_event(owner_id, event_id)

    def list_events(self, owner_id: str) -> List[dict]:
        rows = self._all("SELECT * FROM events WHERE owner_id = ? ORDER BY created_at DESC", (owner_id,))
        return [self._owner_view(r) for r in rows]

    def get_event(self, owner_id: str, event_id: str) -> dict:
        return self._owner_view(self._owned_event(owner_id, event_id))

    def update_event(self, owner_id: str, event_id: str, name: Optional[str] = None,
                     description: Optional[str] = None,
                     default_threshold: Optional[float] = None) -> dict:
        row = self._owned_event(owner_id, event_id)
        new_name = row["name"] if name is None else name.strip()
        if not 1 <= len(new_name) <= 120:
            raise ServiceError(400, "Give the event a name (up to 120 characters).")
        new_desc = row["description"] if description is None else description.strip()[:1000]
        new_thr = row["default_threshold"] if default_threshold is None else min(1.0, max(0.0, default_threshold))
        self._exec("UPDATE events SET name=?, description=?, default_threshold=? WHERE id=?",
                   (new_name, new_desc, new_thr, event_id))
        return self.get_event(owner_id, event_id)

    def rotate_link(self, owner_id: str, event_id: str) -> dict:
        """Invalidate the current share link and issue a new one."""
        self._owned_event(owner_id, event_id)
        self._exec("UPDATE events SET link_version = link_version + 1 WHERE id = ?", (event_id,))
        return self.get_event(owner_id, event_id)

    def delete_event(self, owner_id: str, event_id: str) -> None:
        self._owned_event(owner_id, event_id)
        with self._event_lock(event_id):
            self._exec("DELETE FROM events WHERE id = ?", (event_id,))
            with self._index_lock:
                self._indexes.pop(event_id, None)
            shutil.rmtree(self._event_dir(event_id), ignore_errors=True)

    # ------------------------------------------------------------------ share links
    def resolve_link(self, token: str, client_key: str = "") -> sqlite3.Row:
        """Check a guest's share link. Every kind of failure looks the same on purpose."""
        if client_key and self.link_limiter.blocked(client_key):
            raise ServiceError(429, "Too many attempts. Please wait a few minutes.")
        row = None
        parsed = self._links.parse(token or "")
        if parsed:
            event_id, version = parsed
            row = self._one("SELECT * FROM events WHERE id = ? AND link_version = ?", (event_id, version))
            if row and row["expires_at"] and row["expires_at"] < time.time():
                row = None
        if row is None:
            if client_key:
                self.link_limiter.failure(client_key)
            raise ServiceError(404, "This link is not valid or has expired.")
        return row

    def public_view(self, row) -> dict:
        return {
            "name": row["name"], "description": row["description"],
            "photos": self._counts(row["id"])["indexed"],
            "backend": row["backend"], "default_threshold": row["default_threshold"],
            "expires_at": row["expires_at"],
        }

    # ------------------------------------------------------------------ photos
    def _store_image(self, event_id: str, name: str, data: bytes) -> dict:
        if not data:
            raise ServiceError(400, "The file is empty.")
        if len(data) > self.s.max_upload_bytes:
            raise ServiceError(413, f"Larger than {self.s.max_upload_bytes // (1024 * 1024)} MB.")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                probe = Image.open(io.BytesIO(data))
                fmt = probe.format
                probe.verify()  # checks the file is a real, intact image
                full = load_rgb(io.BytesIO(data))
        except (UnidentifiedImageError, OSError, ValueError, SyntaxError,
                Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise ServiceError(400, "Not a readable image.")
        ext = _FORMAT_TO_EXT.get(fmt or "")
        if not ext:
            raise ServiceError(400, "Unsupported image type (use JPG, PNG, WEBP or BMP).")

        image_id = uuid.uuid4().hex
        edir = self._event_dir(event_id)
        original_path = edir / "originals" / f"{image_id}{ext}"
        thumb_path = edir / "thumbs" / f"{image_id}.jpg"
        width, height = full.size
        full.thumbnail((512, 512), Image.LANCZOS)
        try:
            original_path.write_bytes(data)
            full.save(thumb_path, "JPEG", quality=82, optimize=True)  # no EXIF/GPS in thumbnails
            self._exec(
                "INSERT INTO images (id, event_id, original_name, stored_name, size, width, height,"
                " status, created_at) VALUES (?,?,?,?,?,?,?,'pending',?)",
                (image_id, event_id, name, original_path.name, len(data), width, height, time.time()))
        except Exception:
            original_path.unlink(missing_ok=True)
            thumb_path.unlink(missing_ok=True)
            raise
        return {"id": image_id}

    def add_images(self, owner_id: str, event_id: str, files: List[Tuple[str, bytes]]) -> dict:
        self._owned_event(owner_id, event_id)
        results = []
        for filename, data in files:
            name = _clean_filename(filename)
            try:
                results.append({"name": name, "ok": True, **self._store_image(event_id, name, data)})
            except ServiceError as err:
                results.append({"name": name, "ok": False, "error": err.message})
        accepted = sum(1 for r in results if r["ok"])
        if accepted:
            self.enqueue(event_id)
        return {"accepted": accepted, "rejected": len(results) - accepted, "results": results}

    def list_images(self, owner_id: str, event_id: str, offset: int = 0, limit: int = 60) -> dict:
        self._owned_event(owner_id, event_id)
        limit = max(1, min(int(limit), 200))
        rows = self._all(
            "SELECT id, original_name, width, height, size, status, faces FROM images"
            " WHERE event_id = ? ORDER BY created_at, id LIMIT ? OFFSET ?",
            (event_id, limit, max(0, int(offset))))
        total = self._one("SELECT COUNT(*) AS n FROM images WHERE event_id = ?", (event_id,))["n"]
        return {"total": total, "items": [self._image_view(r) for r in rows]}

    @staticmethod
    def _image_view(row) -> dict:
        return {"id": row["id"], "name": row["original_name"], "width": row["width"],
                "height": row["height"], "size": row["size"], "status": row["status"]}

    def delete_image(self, owner_id: str, event_id: str, image_id: str) -> None:
        self._owned_event(owner_id, event_id)
        row = self._one("SELECT * FROM images WHERE id = ? AND event_id = ?", (image_id, event_id))
        if not row:
            raise ServiceError(404, "Photo not found.")
        edir = self._event_dir(event_id)
        with self._event_lock(event_id):
            self._exec("DELETE FROM images WHERE id = ?", (image_id,))
            (edir / "originals" / row["stored_name"]).unlink(missing_ok=True)
            (edir / "thumbs" / f"{image_id}.jpg").unlink(missing_ok=True)
            index = self._index(event_id, self._one("SELECT backend FROM events WHERE id=?", (event_id,))["backend"])
            index.remove(image_id)
            index.save(edir / "index.npz")

    def image_path(self, event_id: str, image_id: str, kind: str) -> Tuple[Path, str]:
        row = self._one("SELECT stored_name FROM images WHERE id = ? AND event_id = ?", (image_id, event_id))
        if not row or kind not in ("thumb", "full"):
            raise ServiceError(404, "Photo not found.")
        edir = self._event_dir(event_id)
        if kind == "thumb":
            return edir / "thumbs" / f"{image_id}.jpg", "image/jpeg"
        ext = Path(row["stored_name"]).suffix
        return edir / "originals" / row["stored_name"], _MEDIA_TYPES[ext]

    # ------------------------------------------------------------------ indexing
    def _extractor(self, backend: str) -> Extractor:
        with self._extractor_lock:
            if backend not in self._extractors:
                try:
                    self._extractors[backend] = self._extractor_factory(backend)
                except (ImportError, OSError, ValueError) as err:
                    raise ServiceError(503, f"The '{backend}' model is not available on this server: {err}")
            return self._extractors[backend]

    def _index(self, event_id: str, backend: str) -> FeatureIndex:
        with self._index_lock:
            index = self._indexes.get(event_id)
            if index is None:
                path = self._event_dir(event_id) / "index.npz"
                index = (FeatureIndex.load(path) if path.exists()
                         else FeatureIndex(backend, BACKEND_DIMS[backend]))
                self._indexes[event_id] = index
            return index

    def _set_status(self, image_id: str, status: str, faces: int = 0) -> None:
        self._exec("UPDATE images SET status = ?, faces = ? WHERE id = ?", (status, faces, image_id))

    def process_pending(self, event_id: str, chunk: int = 16) -> int:
        """Extract features for every photo of the event that is still 'pending'."""
        event = self._one("SELECT * FROM events WHERE id = ?", (event_id,))
        if not event:
            return 0
        extractor = self._extractor(event["backend"])
        edir = self._event_dir(event_id)
        processed = 0
        with self._event_lock(event_id):
            while True:
                rows = self._all(
                    "SELECT id, stored_name FROM images WHERE event_id = ? AND status = 'pending'"
                    " ORDER BY created_at LIMIT ?", (event_id, chunk))
                if not rows:
                    break
                if not self._one("SELECT 1 FROM events WHERE id = ?", (event_id,)):
                    break  # the event was deleted while we were working
                index = self._index(event_id, event["backend"])
                loaded = []
                for row in rows:
                    try:
                        loaded.append((row["id"], load_rgb(edir / "originals" / row["stored_name"],
                                                           max_side=self.s.max_process_side)))
                    except Exception:
                        log.exception("could not read photo %s", row["id"])
                        self._set_status(row["id"], "failed")
                for image_id, vectors in self._extract(extractor, loaded):
                    if vectors is None:
                        self._set_status(image_id, "failed")
                    else:
                        index.add(image_id, vectors)
                        self._set_status(image_id, "done", faces=int(len(vectors)))
                index.save(edir / "index.npz")
                processed += len(rows)
        return processed

    def _extract(self, extractor: Extractor, loaded: list):
        if not loaded:
            return []
        with self._infer_lock:
            try:
                batch = extractor.extract_batch([img for _, img in loaded])
                return [(iid, vec) for (iid, _), vec in zip(loaded, batch)]
            except Exception:
                log.exception("batch extraction failed; retrying photo by photo")
            out = []
            for iid, img in loaded:
                try:
                    out.append((iid, extractor.extract(img)))
                except Exception:
                    log.exception("feature extraction failed for %s", iid)
                    out.append((iid, None))
            return out

    # background worker -------------------------------------------------------------
    def enqueue(self, event_id: str) -> None:
        self._queue.put(event_id)

    def start_worker(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        self._worker = threading.Thread(target=self._run_worker, name="indexer", daemon=True)
        self._worker.start()
        for row in self._all("SELECT DISTINCT event_id FROM images WHERE status = 'pending'"):
            self.enqueue(row["event_id"])  # pick up work left over from a restart

    def stop_worker(self) -> None:
        if self._worker and self._worker.is_alive():
            self._queue.put(None)
            self._worker.join(timeout=10)
        self._worker = None

    def _run_worker(self) -> None:
        while True:
            event_id = self._queue.get()
            if event_id is None:
                return
            try:
                self.process_pending(event_id)
            except ServiceError as err:
                log.error("indexing paused for event %s: %s", event_id, err.message)
            except Exception:
                log.exception("indexing failed for event %s", event_id)

    # ------------------------------------------------------------------ search / download
    def _images_by_ids(self, event_id: str, ids: List[str]) -> dict:
        found = {}
        for start in range(0, len(ids), 500):
            part = ids[start:start + 500]
            marks = ",".join("?" * len(part))
            for row in self._all(f"SELECT * FROM images WHERE event_id = ? AND id IN ({marks})",
                                 (event_id, *part)):
                found[row["id"]] = row
        return found

    def search(self, event_row, data: bytes, threshold: Optional[float] = None) -> dict:
        if not data:
            raise ServiceError(400, "No photo received.")
        if len(data) > self.s.max_query_bytes:
            raise ServiceError(413, f"Photo is larger than {self.s.max_query_bytes // (1024 * 1024)} MB.")
        try:
            # The query photo is processed in memory and never written to disk.
            image = load_rgb(io.BytesIO(data), max_side=self.s.max_process_side)
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
            raise ServiceError(400, "That file is not a readable image.")

        event_id, backend = event_row["id"], event_row["backend"]
        used = event_row["default_threshold"] if threshold is None else threshold
        used = min(1.0, max(0.0, float(used)))
        extractor = self._extractor(backend)
        with self._infer_lock:
            try:
                query = extractor.extract_query(image)
            except NoFaceFound as err:
                raise ServiceError(422, str(err))
        hits = self._index(event_id, backend).search(query, threshold=used, max_results=self.s.max_results)
        rows = self._images_by_ids(event_id, [h.image_id for h in hits])
        matches = [
            {"id": h.image_id, "score": round(h.score, 4), "name": rows[h.image_id]["original_name"],
             "width": rows[h.image_id]["width"], "height": rows[h.image_id]["height"]}
            for h in hits if h.image_id in rows
        ]
        return {"threshold": used, "count": len(matches), "matches": matches}

    def build_zip(self, event_id: str, image_ids: List[str]):
        """Zip the chosen originals. Returns ``(file_object_at_start, size_in_bytes)``."""
        ids = list(dict.fromkeys(image_ids))[:MAX_ZIP_IMAGES]
        rows = self._images_by_ids(event_id, ids)
        chosen = [rows[i] for i in ids if i in rows]
        if not chosen:
            raise ServiceError(404, "None of those photos were found.")
        edir = self._event_dir(event_id)
        spool = tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024)
        used: set = set()
        with zipfile.ZipFile(spool, "w", zipfile.ZIP_STORED) as zf:  # photos are already compressed
            for row in chosen:
                stored_ext = Path(row["stored_name"]).suffix
                base, ext = os.path.splitext(row["original_name"])
                name = row["original_name"] if ext.lower() in _EXT_ALIASES[stored_ext] else base + stored_ext
                zf.write(edir / "originals" / row["stored_name"], arcname=_unique_name(name, used))
        size = spool.tell()
        spool.seek(0)
        return spool, size
