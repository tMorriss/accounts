from __future__ import annotations

from dataclasses import dataclass, field
from logging import getLogger
from time import time
from uuid import UUID, uuid7

from accounts.application.ports import CleanupScheduler, SessionRepository, SessionTransaction
from accounts.domain.models import Session, SessionClientMetadata, SessionSummary
from accounts.domain.session_id import SessionId

logger = getLogger(__name__)


@dataclass(frozen=True, slots=True)
class IssuedSession:
    session_id: SessionId = field(repr=False)
    session: Session


class SessionService:
    def __init__(
        self,
        transaction: SessionTransaction,
        absolute_ttl_seconds: int,
        session_id_type: type[SessionId],
        cleanup_scheduler: CleanupScheduler,
    ) -> None:
        self._transaction = transaction
        self._absolute_ttl_seconds = absolute_ttl_seconds
        self._session_id_type = session_id_type
        self._cleanup_scheduler = cleanup_scheduler

    async def issue(self, user_id: UUID, *, metadata: SessionClientMetadata = SessionClientMetadata()) -> IssuedSession:
        async with self._transaction() as repository:
            issued = await self.issue_in_transaction(repository, user_id, metadata=metadata)
        self.schedule_cleanup()
        return issued

    def schedule_cleanup(self) -> None:
        self._cleanup_scheduler(self._cleanup_expired)

    async def _cleanup_expired(self) -> None:
        """発行を確定した後、別トランザクションで期限切れsessionを掃除する。"""
        try:
            async with self._transaction() as repository:
                await repository.delete_expired(int(time()))
        except Exception:
            logger.warning('期限切れsessionの掃除に失敗しました。')

    async def issue_in_transaction(self, repository: SessionRepository, user_id: UUID, *, metadata: SessionClientMetadata) -> IssuedSession:
        """認証成功処理と同じトランザクションに保存し、掃除は呼び出し側がcommit後に行う。"""
        now = int(time())
        session_id = self._session_id_type.generate()
        session = Session(
            session_handle=uuid7(),
            user_id=user_id,
            session_id_hash=session_id.hash(),
            created_at=now,
            expires_at=now + self._absolute_ttl_seconds,
        )
        await repository.insert(session, metadata)
        return IssuedSession(session_id, session)

    async def authenticate(self, session_id: SessionId) -> Session | None:
        session_id_hash = session_id.hash()
        async with self._transaction() as repository:
            return await repository.find_active(session_id_hash, int(time()))

    async def list_active(self, user_id: UUID) -> list[SessionSummary]:
        async with self._transaction() as repository:
            return await repository.list_active(user_id, int(time()))

    async def revoke(self, user_id: UUID, session_handle: UUID) -> bool:
        async with self._transaction() as repository:
            return await repository.delete(user_id, session_handle)

    async def revoke_all(self, user_id: UUID) -> int:
        async with self._transaction() as repository:
            return await repository.delete_all(user_id)
