from logging import getLogger
from time import time
from uuid import UUID

from accounts.application.ports import RegistrationTransaction, UserTransaction
from accounts.application.services.webauthn import WebAuthnService
from accounts.application.webauthn import WebAuthnOptions
from accounts.domain.models import Session

logger = getLogger(__name__)


class RegistrationService:
    def __init__(self, transaction: RegistrationTransaction, users: UserTransaction, webauthn: WebAuthnService) -> None:
        self._transaction = transaction
        self._users = users
        self._webauthn = webauthn

    async def options(self, session: Session) -> WebAuthnOptions | None:
        async with self._users() as users:
            username = await users.find_username(session.user_id)
        if username is None:
            return None
        return await self._webauthn.registration_options(session=session, username=username)

    async def verify(self, session: Session, challenge_id: UUID, response: str | None, display_name: str | None) -> bool:
        credential = await self._webauthn.verify_registration(challenge_id, response, session=session)
        if credential is None:
            return False

        async with self._transaction() as repositories:
            active = await repositories.sessions.find_active(session.session_id_hash, int(time()), for_update=True)
            if active != session:
                logger.info('パスキー保存時に登録セッションを確認できませんでした。')
                return False
            now = int(time())
            inserted = await repositories.credentials.insert(session.user_id, credential, display_name, now)
            if not inserted:
                logger.info('登録済みのcredential IDと重複したため、パスキー登録を拒否しました。')
            return inserted
