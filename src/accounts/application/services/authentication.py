from time import time
from uuid import UUID

from accounts.application.ports import LoginTransaction
from accounts.application.services.sessions import IssuedSession, SessionService
from accounts.application.services.webauthn import WebAuthnService
from accounts.application.webauthn import AuthenticationCredential, VerifiedAuthentication
from accounts.domain.models import SessionClientMetadata


def _matches(current: AuthenticationCredential, result: VerifiedAuthentication) -> bool:
    original = result.credential
    return (
        current.user_id == original.user_id
        and current.public_key == original.public_key
        and current.backup_eligible in (None, result.backup_eligible)
        and (current.sign_count == result.sign_count == 0 or result.sign_count > current.sign_count)
    )


class AuthenticationService:
    def __init__(self, transaction: LoginTransaction, webauthn: WebAuthnService, sessions: SessionService):
        self._transaction = transaction
        self._webauthn = webauthn
        self._sessions = sessions

    async def _lookup(self, credential_id: bytes) -> AuthenticationCredential | None:
        async with self._transaction() as repositories:
            return await repositories.credentials.find(credential_id)

    async def verify(self, challenge_id: UUID, assertion: str, metadata: SessionClientMetadata) -> IssuedSession | None:
        result = await self._webauthn.verify_authentication(challenge_id, assertion, lookup_credential=self._lookup)
        if result is None:
            return None

        async with self._transaction() as repositories:
            current = await repositories.credentials.find(result.credential.credential_id, for_update=True)
            if current is None or not _matches(current, result):
                return None
            await repositories.credentials.record_use(result, int(time()))
            issued = await self._sessions.issue_in_transaction(repositories.sessions, current.user_id, metadata=metadata)
        self._sessions.schedule_cleanup()
        return issued
