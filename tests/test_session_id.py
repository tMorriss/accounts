from __future__ import annotations

import hashlib

import pytest

from accounts.domain import session_id


def test_generate_session_id_uses_32_random_bytes_and_base64url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session_id.secrets, 'token_bytes', lambda size: b'\x01' * size)

    generated_id = session_id.SessionId.generate()
    encoded = generated_id.encode()

    assert len(encoded) == 43
    assert '=' not in encoded
    assert session_id.SessionId.from_encoded(encoded) == generated_id
    assert generated_id.hash() == hashlib.sha256(b'\x01' * 32).digest()
    assert repr(b'\x01' * 32) not in repr(generated_id)
    assert encoded not in repr(generated_id)


def test_from_encoded_rejects_wrong_length() -> None:
    with pytest.raises(ValueError, match='session IDが不正です'):
        session_id.SessionId.from_encoded('short')


def test_from_encoded_rejects_non_ascii_input() -> None:
    with pytest.raises(ValueError, match='session IDが不正です'):
        session_id.SessionId.from_encoded('a' * 42 + 'é')


def test_from_encoded_rejects_invalid_base64url_characters() -> None:
    with pytest.raises(ValueError, match='session IDが不正です'):
        session_id.SessionId.from_encoded('!' + 'a' * 42)


def test_from_encoded_rejects_decoded_values_with_wrong_length(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(session_id.base64, 'b64decode', lambda *_args, **_kwargs: b'too short')

    with pytest.raises(ValueError, match='session IDが不正です'):
        session_id.SessionId.from_encoded('a' * 43)


def test_from_encoded_rejects_noncanonical_base64url() -> None:
    with pytest.raises(ValueError, match='session IDが不正です'):
        session_id.SessionId.from_encoded('a' * 42 + 'b')
