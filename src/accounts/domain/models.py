from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

MAX_CREDENTIAL_ID_BYTES = 1024


@dataclass(frozen=True, slots=True)
class CredentialSummary:
    credential_id: bytes
    display_name: str | None
    created_at: int
    last_used_at: int | None
    aaguid: UUID | None


@dataclass(frozen=True, slots=True)
class Session:
    session_handle: UUID
    user_id: UUID
    session_id_hash: bytes = field(repr=False)
    created_at: int
    expires_at: int


@dataclass(frozen=True, slots=True)
class SessionClientMetadata:
    user_agent: str | None = None
    sec_ch_ua: str | None = None
    sec_ch_ua_mobile: str | None = None
    sec_ch_ua_platform: str | None = None
    sec_ch_ua_full_version_list: str | None = None
    sec_ch_ua_platform_version: str | None = None
    sec_ch_ua_full_version: str | None = None
    ip_address: bytes | None = None


@dataclass(frozen=True, slots=True)
class SessionSummary:
    session_handle: UUID
    created_at: int
    expires_at: int
    metadata: SessionClientMetadata


@dataclass(frozen=True, slots=True)
class ChallengeBinding:
    ceremony_type: Literal['authentication', 'registration']
    user_id: UUID | None
    session_id_hash: bytes | None = field(repr=False)

    @classmethod
    def authentication(cls) -> ChallengeBinding:
        return cls('authentication', None, None)

    @classmethod
    def registration(cls, session: Session) -> ChallengeBinding:
        if session is None:
            raise TypeError('登録用challengeには認証済みsessionが必要です。')
        return cls('registration', session.user_id, session.session_id_hash)


@dataclass(frozen=True, slots=True)
class Challenge:
    challenge_id: UUID
    challenge_value: bytes = field(repr=False)
    binding: ChallengeBinding
    created_at: int
    expires_at: int
