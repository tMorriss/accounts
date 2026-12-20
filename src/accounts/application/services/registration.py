from time import time
from uuid import UUID

from accounts.application.ports import RegistrationTransaction, UserTransaction
from accounts.application.services.challenges import ChallengeService
from accounts.application.services.webauthn import WebAuthnService
from accounts.application.webauthn import WebAuthnOptions
from accounts.domain.models import ChallengeBinding, Session


class RegistrationService:
    def __init__(
        self, transaction: RegistrationTransaction, users: UserTransaction, webauthn: WebAuthnService, challenges: ChallengeService
    ) -> None:
        self._transaction = transaction
        self._users = users
        self._webauthn = webauthn
        self._challenges = challenges

    async def options(self, session: Session, *, display_name: str | None = None) -> WebAuthnOptions | None:
        async with self._users() as users:
            username = await users.find_username(session.user_id)
        if username is None:
            return None
        return await self._webauthn.registration_options(session=session, username=username, display_name=display_name)

    async def verify(self, session: Session, challenge_id: UUID, response: str | None, display_name: str | None) -> bool:
        binding = ChallengeBinding.registration(session)
        if response is None:
            await self._challenges.consume(challenge_id, binding=binding)
            return False
        credential = await self._webauthn.verify_registration(challenge_id, response, session=session)
        if credential is None:
            return False

        async with self._transaction() as repositories:
            # 失効操作と同じ順でsessionを先にロックし、challengeの連鎖削除と競合させない。
            active = await repositories.sessions.find_active(session.session_id_hash, int(time()), for_update=True)
            if active != session:
                return False
            challenge = await self._challenges.consume_in_transaction(repositories.challenges, challenge_id, binding=binding)
            now = int(time())
            if challenge is None or not session.created_at <= now < session.expires_at:
                return False
            return await repositories.credentials.insert(session.user_id, credential, display_name, now)
