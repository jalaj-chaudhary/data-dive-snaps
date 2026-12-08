"""Settings, read from environment variables (see .env.example)."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parent.parent

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

# Starting similarity threshold per feature backend.
#   resnet50 : 0.90, the value used in the original notebook (ImageNet features
#              are all non-negative, so unrelated photos still score fairly high).
#   face     : 0.40, a typical same-person cut-off for ArcFace-style embeddings.
# These are starting points. Tune them on your own photos with the slider.
DEFAULT_THRESHOLDS = {"resnet50": 0.90, "face": 0.40, "demo": 0.90}


def _load_dotenv(path: Path) -> None:
    """Read KEY=VALUE lines from a .env file into os.environ (real environment variables win)."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    return int(raw) if raw and raw.strip() else default


def _load_or_create_secret(data_dir: Path) -> str:
    """Secret used to sign share links and login sessions.

    Set DDS_SECRET_KEY in production. For local use a random key is created
    once and kept in data/.secret_key so links keep working after a restart.
    """
    from_env = os.environ.get("DDS_SECRET_KEY")
    if from_env:
        return from_env
    path = data_dir / ".secret_key"
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    data_dir.mkdir(parents=True, exist_ok=True)
    key = secrets.token_urlsafe(48)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    secret_key: str
    backend: str = "resnet50"             # resnet50 | face | demo
    max_upload_bytes: int = 25 * 1024 * 1024
    max_query_bytes: int = 10 * 1024 * 1024
    max_files_per_request: int = 40
    max_results: int = 500
    max_process_side: int = 2000          # photos are shrunk to this before feature extraction
    session_hours: int = 12
    allow_registration: bool = True
    trust_proxy: bool = False             # read the client IP from X-Forwarded-For
    cors_origins: tuple = ()
    frontend_dist: Optional[Path] = None

    def with_overrides(self, **changes) -> "Settings":
        return replace(self, **changes)


def load_settings(**overrides) -> Settings:
    _load_dotenv(REPO_ROOT / ".env")
    data_dir = Path(os.environ.get("DDS_DATA_DIR", REPO_ROOT / "data")).expanduser().resolve()
    cors = tuple(
        o.strip() for o in os.environ.get("DDS_CORS_ORIGINS", "").split(",") if o.strip()
    )
    dist = Path(os.environ.get("DDS_FRONTEND_DIST", REPO_ROOT / "frontend" / "dist"))
    settings = Settings(
        data_dir=data_dir,
        secret_key=_load_or_create_secret(data_dir),
        backend=os.environ.get("DDS_BACKEND", "resnet50").strip().lower(),
        max_upload_bytes=_env_int("DDS_MAX_UPLOAD_MB", 25) * 1024 * 1024,
        max_files_per_request=_env_int("DDS_MAX_FILES_PER_REQUEST", 40),
        session_hours=_env_int("DDS_SESSION_HOURS", 12),
        allow_registration=_env_bool("DDS_ALLOW_REGISTRATION", True),
        trust_proxy=_env_bool("DDS_TRUST_PROXY", False),
        cors_origins=cors,
        frontend_dist=dist,
    )
    return settings.with_overrides(**overrides) if overrides else settings
