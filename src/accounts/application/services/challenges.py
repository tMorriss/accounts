from __future__ import annotations

from logging import getLogger
from secrets import token_bytes
from time import time
from uuid import UUID, uuid7

from accounts.application.ports import ChallengeTransaction, CleanupScheduler
from accounts.domain.models import Challenge, ChallengeBinding

CHALLENGE_TTL_SECONDS = 60
logger = getLogger(__name__)


class ChallengeService:
    def __init__(self, transaction: ChallengeTransaction, cleanup_scheduler: CleanupScheduler) -> None:
        self._transaction = transaction
        self._cleanup_scheduler = cleanup_scheduler

    async def issue(self, *, binding: ChallengeBinding) -> Challenge:
        """明示された用途と紐付けでchallengeを発行する。"""
        async with self._transaction() as repository:
            now = int(time())
            challenge = Challenge(uuid7(), token_bytes(32), binding, now, now + CHALLENGE_TTL_SECONDS)
            await repository.insert(challenge)
        self._cleanup_scheduler(self._cleanup_expired)
        return challenge

    async def _cleanup_expired(self) -> None:
        """発行を確定した後、別トランザクションで期限切れchallengeを掃除する。"""
        try:
            async with self._transaction() as repository:
                await repository.delete_expired(int(time()))
        except Exception:
            logger.warning('期限切れchallengeの掃除に失敗しました。')

    async def consume(self, challenge_id: UUID, *, binding: ChallengeBinding) -> Challenge | None:
        """期限と紐付けを確認し、削除を確定してからchallengeを返す。"""
        async with self._transaction() as repository:
            challenge = await repository.find_for_update(challenge_id)
            if challenge is None:
                return None
            # 行ロックを待つ間に有効期限を過ぎる場合がある。
            now = int(time())
            if not challenge.created_at <= now < challenge.expires_at or challenge.binding != binding:
                return None
            await repository.delete(challenge_id)
        return challenge
