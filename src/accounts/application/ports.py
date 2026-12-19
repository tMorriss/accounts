from __future__ import annotations

from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from accounts.application.webauthn import AuthenticationCredential, VerifiedAuthentication
from accounts.domain.models import Challenge, Session, SessionClientMetadata

type Cleanup = Callable[[], Awaitable[None]]
type CleanupScheduler = Callable[[Cleanup], None]


class ChallengeRepository(Protocol):
    async def delete_expired(self, now: int) -> None: ...
    async def insert(self, challenge: Challenge) -> None: ...
    async def find(self, challenge_id: UUID, *, for_update: bool = False) -> Challenge | None: ...
    async def delete(self, challenge_id: UUID) -> None: ...


type ChallengeTransaction = Callable[[], AbstractAsyncContextManager[ChallengeRepository]]


class SessionRepository(Protocol):
    async def delete_expired(self, now: int) -> None: ...
    async def insert(self, session: Session, metadata: SessionClientMetadata) -> None: ...
    async def find_active(self, session_id_hash: bytes, now: int) -> Session | None: ...
    async def delete(self, user_id: UUID, session_handle: UUID) -> bool: ...
    async def delete_all(self, user_id: UUID) -> int: ...


type SessionTransaction = Callable[[], AbstractAsyncContextManager[SessionRepository]]


class AuthenticationCredentialRepository(Protocol):
    async def find(self, credential_id: bytes, *, for_update: bool = False) -> AuthenticationCredential | None: ...
    async def update_usage(self, verified: VerifiedAuthentication, now: int) -> None: ...


@dataclass(frozen=True, slots=True)
class AuthenticationRepositories:
    challenges: ChallengeRepository
    credentials: AuthenticationCredentialRepository
    sessions: SessionRepository


type AuthenticationTransaction = Callable[[], AbstractAsyncContextManager[AuthenticationRepositories]]


class UserRepository(Protocol):
    async def list_users(self) -> list[tuple[UUID, str]]: ...
    async def exists(self, user_id: UUID) -> bool: ...
    async def insert(self, user_id: UUID, username: str, created_at: int) -> bool: ...


type UserTransaction = Callable[[], AbstractAsyncContextManager[UserRepository]]
