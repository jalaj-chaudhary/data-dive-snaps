import time
import uuid

from ddsnaps.security import (LinkSigner, RateLimiter, SessionSigner, hash_password,
                              verify_password)


def test_password_roundtrip():
    stored = hash_password("correct horse")
    assert stored.startswith("scrypt$") and "correct horse" not in stored
    assert verify_password("correct horse", stored)
    assert not verify_password("wrong", stored)
    assert hash_password("correct horse") != stored  # fresh salt every time


def test_malformed_hash_is_just_false():
    for bad in ("", "x", "scrypt$1$2", "md5$1$2$3$4$5", "scrypt$a$b$c$d$e"):
        assert verify_password("pw", bad) is False


def test_link_roundtrip_and_version():
    signer = LinkSigner("secret")
    event_id = uuid.uuid4().hex
    token = signer.make(event_id, 3)
    assert signer.parse(token) == (event_id, 3)


def test_link_tampering_and_other_secret_fail():
    signer = LinkSigner("secret")
    event_id = uuid.uuid4().hex
    token = signer.make(event_id, 1)
    payload, sig = token.split(".")
    flipped = payload[:-1] + ("A" if payload[-1] != "A" else "B")
    assert signer.parse(f"{flipped}.{sig}") is None
    assert signer.parse(f"{payload}.{sig[:-1]}{'A' if sig[-1] != 'A' else 'B'}") is None
    assert LinkSigner("another secret").parse(token) is None
    for junk in ("", "abc", "a.b", "a.b.c", ".", "ünï.cödé"):
        assert signer.parse(junk) is None


def test_no_alternative_spelling_of_a_token_is_accepted():
    """Changing ANY single character of a token must invalidate it, including the last character
    of each part, whose spare base64 bits used to be ignored."""
    import string
    alphabet = string.ascii_letters + string.digits + "-_"
    signer = LinkSigner("secret")
    for _ in range(25):                      # many random tokens, so every last-character case is covered
        token = signer.make(uuid.uuid4().hex, 1)
        assert signer.parse(token) is not None
        payload, sig = token.split(".")
        for i in (0, len(payload) // 2, len(payload) - 1):
            for ch in alphabet:
                if ch != payload[i]:
                    assert signer.parse(f"{payload[:i]}{ch}{payload[i + 1:]}.{sig}") is None
        for i in (0, len(sig) // 2, len(sig) - 1):
            for ch in alphabet:
                if ch != sig[i]:
                    assert signer.parse(f"{payload}.{sig[:i]}{ch}{sig[i + 1:]}") is None


def test_link_and_session_keys_are_separate():
    secret = "secret"
    token = SessionSigner(secret).make("user1", 60)
    assert LinkSigner(secret).parse(token) is None


def test_session_roundtrip_expiry_and_tamper():
    signer = SessionSigner("secret")
    token = signer.make("user-1", 60)
    assert signer.parse(token) == "user-1"
    assert signer.parse(signer.make("user-1", -1)) is None
    body, sig = token.split(".")
    assert signer.parse(f"{body}x.{sig}") is None
    assert SessionSigner("other").parse(token) is None


def test_rate_limiter_blocks_then_recovers():
    limiter = RateLimiter(max_failures=3, window_seconds=0.2)
    assert not limiter.blocked("ip")
    for _ in range(3):
        limiter.failure("ip")
    assert limiter.blocked("ip")
    assert not limiter.blocked("other-ip")
    time.sleep(0.25)
    assert not limiter.blocked("ip")  # window passed
    for _ in range(3):
        limiter.failure("ip")
    limiter.reset("ip")
    assert not limiter.blocked("ip")
