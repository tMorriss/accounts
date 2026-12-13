from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Protocol
from uuid import UUID

from accounts.domain.models import Session, SessionClientMetadata


class SessionRepository(Protocol):
    async def delete_expired(self, now: int) -> None: ...
    async def insert(self, session: Session, metadata: SessionClientMetadata) -> None: ...
    async def find_active(self, session_id_hash: bytes, now: int) -> Session | None: ...
    async def delete(self, user_id: UUID, session_handle: UUID) -> bool: ...
    async def delete_all(self, user_id: UUID) -> int: ...


type SessionTransaction = Callable[[], AbstractAsyncContextManager[SessionRepository]]


class UserRepository(Protocol):
    async def list_users(self) -> list[tuple[UUID, str]]: ...
    async def exists(self, user_id: UUID) -> bool: ...
    async def insert(self, user_id: UUID, username: str, created_at: int) -> bool: ...


type UserTransaction = Callable[[], AbstractAsyncContextManager[UserRepository]]
