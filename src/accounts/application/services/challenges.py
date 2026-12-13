from __future__ import annotations

from logging import getLogger
from secrets import token_bytes
from time import time
from uuid import UUID, uuid7

from accounts.application.ports import ChallengeRepository, ChallengeTransaction, CleanupScheduler
from accounts.domain.models import Challenge, ChallengeBinding

CHALLENGE_TTL_SECONDS = 60
logger = getLogger(__name__)


class ChallengeService:
    def __init__(self, transaction: ChallengeTransaction) -> None:
        self._transaction = transaction

    async def issue(self, *, binding: ChallengeBinding, defer_cleanup: CleanupScheduler | None = None) -> Challenge:
        """明示された用途と紐付けでchallengeを発行する。"""
        async with self._transaction() as repository:
            now = int(time())
            challenge = Challenge(uuid7(), token_bytes(32), binding, now, now + CHALLENGE_TTL_SECONDS)
            await repository.insert(challenge)
        if defer_cleanup is None:
            await self.cleanup_expired()
        else:
            defer_cleanup(self.cleanup_expired)
        return challenge

    async def cleanup_expired(self) -> None:
        """発行を確定した後、別トランザクションで期限切れchallengeを掃除する。"""
        try:
            async with self._transaction() as repository:
                await repository.delete_expired(int(time()))
        except Exception:
            logger.warning('期限切れchallengeの掃除に失敗しました。')

    async def find_pending(self, challenge_id: UUID, *, binding: ChallengeBinding) -> Challenge | None:
        """トランザクション外で行うWebAuthn検証に必要なchallengeを取得する。"""
        async with self._transaction() as repository:
            return await self._find_pending(repository, challenge_id, binding=binding, for_update=False)

    async def consume(self, challenge_id: UUID, *, binding: ChallengeBinding) -> Challenge | None:
        """無効なWebAuthn応答に使われたchallengeも独立したトランザクションで消費する。"""
        async with self._transaction() as repository:
            return await self.consume_in_transaction(repository, challenge_id, binding=binding)

    async def consume_in_transaction(
        self, repository: ChallengeRepository, challenge_id: UUID, *, binding: ChallengeBinding
    ) -> Challenge | None:
        """WebAuthn検証に成功した場合のDB更新と同じトランザクションで消費する。"""
        challenge = await self._find_pending(repository, challenge_id, binding=binding, for_update=True)
        if challenge is not None:
            await repository.delete(challenge_id)
        return challenge

    async def _find_pending(
        self, repository: ChallengeRepository, challenge_id: UUID, *, binding: ChallengeBinding, for_update: bool
    ) -> Challenge | None:
        challenge = await repository.find(challenge_id, for_update=for_update)
        if challenge is None:
            return None
        # 行ロックを待つ間に有効期限を過ぎる場合がある。
        now = int(time())
        if not challenge.created_at <= now < challenge.expires_at:
            return None
        if challenge.binding != binding:
            return None
        return challenge
