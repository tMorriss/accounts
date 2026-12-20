from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class WebAuthnOptions:
    challenge_id: UUID
    public_key: dict[str, object] = field(repr=False)


@dataclass(frozen=True, slots=True)
class AuthenticationCredential:
    credential_id: bytes = field(repr=False)
    user_id: UUID
    public_key: bytes = field(repr=False)
    sign_count: int
    backup_eligible: bool | None = None


type CredentialLookup = Callable[[bytes], Awaitable[AuthenticationCredential | None]]


@dataclass(frozen=True, slots=True)
class VerifiedAuthentication:
    credential: AuthenticationCredential
    sign_count: int
    backup_eligible: bool
    backup_state: bool


@dataclass(frozen=True, slots=True)
class VerifiedRegistration:
    credential_id: bytes = field(repr=False)
    public_key: bytes = field(repr=False)
    sign_count: int
    aaguid: UUID
    transports: tuple[str, ...] | None
    backup_eligible: bool
    backup_state: bool


class WebAuthn(Protocol):
    def authentication_options(self, challenge: bytes, timeout_ms: int) -> dict[str, object]: ...
    def registration_options(
        self, challenge: bytes, timeout_ms: int, user_id: UUID, username: str, *, display_name: str | None = None
    ) -> dict[str, object]: ...
    async def authentication_credential_id(self, response: str) -> bytes | None: ...
    async def verify_authentication(
        self, response: str, challenge: bytes, credential: AuthenticationCredential
    ) -> VerifiedAuthentication | None: ...
    async def verify_registration(self, response: str, challenge: bytes) -> VerifiedRegistration | None: ...
