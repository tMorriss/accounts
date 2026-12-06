from __future__ import annotations

import hashlib

import pytest

from accounts.infrastructure.security import session_ids


def test_generate_session_id_uses_32_random_bytes_and_base64url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session_ids.secrets, 'token_bytes', lambda size: b'\x01' * size)

    session_id = session_ids.generate_session_id()

    assert len(session_id) == 43
    assert '=' not in session_id
    assert session_ids.hash_session_id(session_id) == hashlib.sha256(b'\x01' * 32).digest()


def test_hash_session_id_rejects_wrong_length() -> None:
    with pytest.raises(ValueError, match='session IDが不正です'):
        session_ids.hash_session_id('short')


def test_hash_session_id_rejects_non_ascii_input() -> None:
    with pytest.raises(ValueError, match='session IDが不正です'):
        session_ids.hash_session_id('a' * 42 + 'é')


def test_hash_session_id_rejects_invalid_base64url_characters() -> None:
    with pytest.raises(ValueError, match='session IDが不正です'):
        session_ids.hash_session_id('!' + 'a' * 42)


def test_hash_session_id_rejects_decoded_values_with_wrong_length(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session_ids.base64, 'b64decode', lambda *_args, **_kwargs: b'too short')

    with pytest.raises(ValueError, match='session IDが不正です'):
        session_ids.hash_session_id('a' * 43)


def test_hash_session_id_rejects_noncanonical_base64url() -> None:
    with pytest.raises(ValueError, match='session IDが不正です'):
        session_ids.hash_session_id('a' * 42 + 'b')
