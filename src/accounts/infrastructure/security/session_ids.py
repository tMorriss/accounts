from __future__ import annotations

import base64
import binascii
import hashlib
import secrets


def generate_session_id() -> str:
    """生の32 byteを生成し、paddingなしBase64URL文字列のsession_idにする。"""
    raw_session_id = secrets.token_bytes(32)
    return _encode_session_id(raw_session_id)


def hash_session_id(session_id: str) -> bytes:
    """Base64URL文字列のsession_idを検証し、元の32 byteをSHA-256でhash化する。"""
    if len(session_id) != 43:
        raise ValueError('session IDが不正です')
    try:
        encoded = session_id.encode('ascii')
        raw_session_id = base64.b64decode(encoded + b'=', altchars=b'-_', validate=True)
    except (UnicodeEncodeError, binascii.Error):
        raise ValueError('session IDが不正です') from None
    if len(raw_session_id) != 32 or _encode_session_id(raw_session_id) != session_id:
        raise ValueError('session IDが不正です')
    return hashlib.sha256(raw_session_id).digest()


def _encode_session_id(raw_session_id: bytes) -> str:
    """生の32 byteをpaddingなしBase64URL文字列へ変換する。"""
    return base64.urlsafe_b64encode(raw_session_id).rstrip(b'=').decode('ascii')
