from __future__ import annotations

import base64
import binascii
import hashlib
import secrets
from dataclasses import dataclass, field
from typing import Self


@dataclass(frozen=True, slots=True)
class SessionId:
    _raw_session_id: bytes = field(repr=False)

    def __post_init__(self) -> None:
        if len(self._raw_session_id) != 32:
            raise ValueError('session IDが不正です')

    @staticmethod
    def generate() -> SessionId:
        """暗号学的乱数から新しいセッションIDを生成する。"""
        return SessionId(secrets.token_bytes(32))

    @classmethod
    def from_encoded(cls, encoded_session_id: str) -> Self:
        """Cookieに使う正規形式のBase64URL文字列を検証して復元する。"""
        if len(encoded_session_id) != 43:
            raise ValueError('session IDが不正です')
        try:
            encoded = encoded_session_id.encode('ascii')
            raw_session_id = base64.b64decode(encoded + b'=', altchars=b'-_', validate=True)
        except UnicodeEncodeError, binascii.Error:
            raise ValueError('session IDが不正です') from None
        session_id = cls(raw_session_id)
        if session_id.encode() != encoded_session_id:
            raise ValueError('session IDが不正です')
        return session_id

    def encode(self) -> str:
        """生の32 byteをpaddingなしBase64URL文字列に変換する。"""
        return base64.urlsafe_b64encode(self._raw_session_id).rstrip(b'=').decode('ascii')

    def hash(self) -> bytes:
        """生の32 byteからDB保存用のSHA-256 hashを作る。"""
        return hashlib.sha256(self._raw_session_id).digest()
