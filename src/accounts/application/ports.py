from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from accounts.application.webauthn import AuthenticationCredential, VerifiedAuthentication, VerifiedRegistration
from accounts.domain.models import Challenge, CredentialSummary, Session, SessionClientMetadata, SessionSummary

type Cleanup = Callable[[], Awaitable[None]]
type CleanupScheduler = Callable[[Cleanup], None]


class ChallengeRepository(Protocol):
    async def delete_expired(self, now: int) -> None: ...
    async def insert(self, challenge: Challenge) -> None: ...
    async def find_active_for_update(self, challenge_id: UUID, now: int) -> Challenge | None: ...
    async def delete(self, challenge_id: UUID) -> None: ...


type ChallengeTransaction = Callable[[], AbstractAsyncContextManager[ChallengeRepository]]


class SessionRepository(Protocol):
    async def delete_expired(self, now: int) -> None: ...
    async def insert(self, session: Session, metadata: SessionClientMetadata) -> None: ...
    async def find_active(self, session_id_hash: bytes, now: int, *, for_update: bool = False) -> Session | None: ...
    async def list_active(self, user_id: UUID, now: int) -> list[SessionSummary]: ...
    async def delete(self, user_id: UUID, session_handle: UUID) -> bool: ...
    async def delete_all(self, user_id: UUID) -> int: ...


type SessionTransaction = Callable[[], AbstractAsyncContextManager[SessionRepository]]


class UserRepository(Protocol):
    async def list_users(self) -> list[tuple[UUID, str]]: ...
    async def find_username(self, user_id: UUID) -> str | None: ...
    async def exists(self, user_id: UUID) -> bool: ...
    async def insert(self, user_id: UUID, username: str, created_at: int) -> bool: ...


type UserTransaction = Callable[[], AbstractAsyncContextManager[UserRepository]]


class CredentialRepository(Protocol):
    async def find_for_update(self, credential_id: bytes) -> AuthenticationCredential | None: ...
    async def record_use(self, result: VerifiedAuthentication, now: int) -> None: ...


@dataclass(frozen=True, slots=True)
class LoginRepositories:
    credentials: CredentialRepository
    sessions: SessionRepository


type LoginTransaction = Callable[[], AbstractAsyncContextManager[LoginRepositories]]


class RegistrationCredentialRepository(Protocol):
    async def insert(self, user_id: UUID, credential: VerifiedRegistration, display_name: str | None, now: int) -> bool: ...


@dataclass(frozen=True, slots=True)
class RegistrationRepositories:
    credentials: RegistrationCredentialRepository
    sessions: SessionRepository


type RegistrationTransaction = Callable[[], AbstractAsyncContextManager[RegistrationRepositories]]


class CredentialManagementRepository(Protocol):
    async def list(self, user_id: UUID) -> list[CredentialSummary]: ...
    async def lock(self, user_id: UUID) -> set[bytes]: ...
    async def delete(self, user_id: UUID, credential_id: bytes) -> None: ...


type CredentialManagementTransaction = Callable[[], AbstractAsyncContextManager[CredentialManagementRepository]]
