import os

from ddsnaps import config
 	


def test_dotenv_is_read_and_real_env_wins(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text('# comment\nDDS_BACKEND=face\nDDS_SESSION_HOURS="3"\nDDS_MAX_UPLOAD_MB=7\n\nnot a pair\n')
    monkeypatch.delenv("DDS_BACKEND", raising=False)
    monkeypatch.delenv("DDS_SESSION_HOURS", raising=False)
    monkeypatch.setenv("DDS_MAX_UPLOAD_MB", "9")          # already set: must not be overwritten
    config._load_dotenv(env_file)
    import os
    assert os.environ["DDS_BACKEND"] == "face"
    assert os.environ["DDS_SESSION_HOURS"] == "3"
    assert os.environ["DDS_MAX_UPLOAD_MB"] == "9"
    for k in ("DDS_BACKEND", "DDS_SESSION_HOURS"):
        monkeypatch.delenv(k, raising=False)


def test_load_settings_creates_a_private_secret_once(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "_load_dotenv", lambda path: None)   # ignore any real .env on this machine
    monkeypatch.setenv("DDS_DATA_DIR", str(tmp_path / "d"))
    monkeypatch.delenv("DDS_SECRET_KEY", raising=False)
    first = config.load_settings()
    second = config.load_settings()
    assert first.secret_key == second.secret_key and len(first.secret_key) >= 40
    if os.name != "nt":  # Windows has no Unix permission bits, so only check this on Linux/macOS
        assert ((tmp_path / "d" / ".secret_key").stat().st_mode & 0o077) == 0   # owner-only file
    monkeypatch.setenv("DDS_SECRET_KEY", "from-env")
    assert config.load_settings().secret_key == "from-env"
