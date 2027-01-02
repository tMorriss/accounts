from logging import getLogger
from time import time
from uuid import UUID

from accounts.application.ports import LoginTransaction
from accounts.application.services.challenges import ChallengeService
from accounts.application.services.sessions import IssuedSession, SessionService
from accounts.application.services.webauthn import WebAuthnService
from accounts.domain.models import ChallengeBinding, SessionClientMetadata

logger = getLogger(__name__)


class AuthenticationService:
    def __init__(self, transaction: LoginTransaction, webauthn: WebAuthnService, challenges: ChallengeService, sessions: SessionService):
        self._transaction = transaction
        self._webauthn = webauthn
        self._challenges = challenges
        self._sessions = sessions

    async def verify(self, challenge_id: UUID, assertion: str | None, metadata: SessionClientMetadata) -> IssuedSession | None:
        challenge = await self._challenges.consume(challenge_id, binding=ChallengeBinding.authentication())
        if challenge is None or assertion is None:
            logger.info(
                '認証応答を拒否しました。 challenge_available=%s assertion_available=%s', challenge is not None, assertion is not None
            )
            return None

        async with self._transaction() as repositories:
            result = await self._webauthn.verify_authentication(
                assertion, challenge.challenge_value, lookup_credential=repositories.credentials.find_for_update
            )
            if result is None:
                return None
            await repositories.credentials.record_use(result, int(time()))
            issued = await self._sessions.issue_in_transaction(repositories.sessions, result.credential.user_id, metadata=metadata)
        self._sessions.schedule_cleanup()
        return issued
