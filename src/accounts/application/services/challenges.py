from __future__ import annotations

from secrets import token_bytes
from time import time
from uuid import UUID, uuid7

from accounts.application.ports import ChallengeRepository, ChallengeTransaction
from accounts.domain.models import Challenge, ChallengeBinding, Session

CHALLENGE_TTL_SECONDS = 60


class ChallengeService:
    def __init__(self, transaction: ChallengeTransaction) -> None:
        self._transaction = transaction

    async def issue(self, *, session: Session | None = None) -> Challenge:
        """ログイン用、または認証済みsessionに紐付けた登録用challengeを発行する。"""
        async with self._transaction() as repository:
            now = int(time())
            challenge = Challenge(uuid7(), token_bytes(32), ChallengeBinding.for_session(session), now, now + CHALLENGE_TTL_SECONDS)
            await repository.delete_expired(now)
            await repository.insert(challenge)
        return challenge

    async def find_pending(self, challenge_id: UUID, *, session: Session | None = None) -> Challenge | None:
        """トランザクション外で行うWebAuthn検証に必要なchallengeを取得する。"""
        async with self._transaction() as repository:
            return await self._find_pending(repository, challenge_id, session=session, for_update=False)

    async def consume(self, challenge_id: UUID, *, session: Session | None = None) -> Challenge | None:
        """無効なWebAuthn応答に使われたchallengeも独立したトランザクションで消費する。"""
        async with self._transaction() as repository:
            return await self.consume_in_transaction(repository, challenge_id, session=session)

    async def consume_in_transaction(
        self, repository: ChallengeRepository, challenge_id: UUID, *, session: Session | None = None
    ) -> Challenge | None:
        """WebAuthn検証に成功した場合のDB更新と同じトランザクションで消費する。"""
        challenge = await self._find_pending(repository, challenge_id, session=session, for_update=True)
        if challenge is not None:
            await repository.delete(challenge_id)
        return challenge

    async def _find_pending(
        self, repository: ChallengeRepository, challenge_id: UUID, *, session: Session | None, for_update: bool
    ) -> Challenge | None:
        challenge = await repository.find(challenge_id, for_update=for_update)
        if challenge is None:
            return None
        # 行ロックを待つ間に有効期限を過ぎる場合がある。
        now = int(time())
        if not challenge.created_at <= now < challenge.expires_at:
            return None
        if challenge.binding != ChallengeBinding.for_session(session):
            return None
        return challenge
