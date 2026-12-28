from __future__ import annotations

from asyncio import Queue, create_task
from collections.abc import AsyncIterator
from functools import partial
from logging import getLogger

from dishka import Provider, Scope, provide

from accounts.application.ports import Cleanup, CleanupScheduler
from accounts.application.services.authentication import AuthenticationService
from accounts.application.services.challenges import ChallengeService
from accounts.application.services.credentials import CredentialService
from accounts.application.services.registration import RegistrationService
from accounts.application.services.sessions import SessionService
from accounts.application.services.users import UserService
from accounts.application.services.webauthn import WebAuthnService
from accounts.application.webauthn import WebAuthn
from accounts.config import SESSION_ABSOLUTE_TTL_SECONDS, Settings
from accounts.domain.session_id import SessionId
from accounts.infrastructure.database import Database, open_database
from accounts.infrastructure.repositories.challenges import challenge_transaction
from accounts.infrastructure.repositories.credentials import credential_management_transaction, login_transaction, registration_transaction
from accounts.infrastructure.repositories.sessions import session_transaction
from accounts.infrastructure.repositories.users import user_transaction
from accounts.infrastructure.webauthn.py_webauthn_adapter import PyWebAuthnAdapter


class ApplicationProvider(Provider):
    def __init__(self, settings: Settings) -> None:
        super().__init__()
        getLogger('accounts').setLevel(settings.log_level)
        self._settings = settings

    @provide(scope=Scope.APP)
    def get_settings(self) -> Settings:
        return self._settings


class DatabaseProvider(Provider):
    @provide(scope=Scope.APP)
    async def get_database(self, settings: Settings) -> AsyncIterator[Database]:
        async with open_database(settings) as database:
            yield database


class CleanupProvider(Provider):
    @provide(scope=Scope.APP)
    async def get_cleanup_scheduler(self, _database: Database) -> AsyncIterator[CleanupScheduler]:
        # DB接続poolの終了前にワーカーを終了するため、Databaseに依存する。
        queue: Queue[Cleanup | None] = Queue()
        pending: set[Cleanup] = set()

        def schedule(cleanup: Cleanup) -> None:
            if cleanup not in pending:
                pending.add(cleanup)
                queue.put_nowait(cleanup)

        async def work() -> None:
            while (cleanup := await queue.get()) is not None:
                pending.remove(cleanup)
                await cleanup()

        worker = create_task(work())
        try:
            yield schedule
        finally:
            queue.put_nowait(None)
            await worker


class SessionProvider(Provider):
    @provide(scope=Scope.APP)
    def get_session_id_type(self) -> type[SessionId]:
        return SessionId

    @provide(scope=Scope.APP)
    def get_session_service(
        self, database: Database, session_id_type: type[SessionId], cleanup_scheduler: CleanupScheduler
    ) -> SessionService:
        return SessionService(partial(session_transaction, database), SESSION_ABSOLUTE_TTL_SECONDS, session_id_type, cleanup_scheduler)


class UserProvider(Provider):
    @provide(scope=Scope.APP)
    def get_user_service(self, database: Database) -> UserService:
        return UserService(partial(user_transaction, database))


class ChallengeProvider(Provider):
    @provide(scope=Scope.APP)
    def get_challenge_service(self, database: Database, cleanup_scheduler: CleanupScheduler) -> ChallengeService:
        return ChallengeService(partial(challenge_transaction, database), cleanup_scheduler)


class CredentialProvider(Provider):
    @provide(scope=Scope.APP)
    def get_credential_service(self, database: Database) -> CredentialService:
        return CredentialService(partial(credential_management_transaction, database))


class WebAuthnProvider(Provider):
    @provide(scope=Scope.APP)
    def get_webauthn(self, settings: Settings) -> WebAuthn:
        return PyWebAuthnAdapter(settings.webauthn_rp_id, settings.webauthn_origins, rp_name=settings.webauthn_rp_name)

    @provide(scope=Scope.APP)
    def get_webauthn_service(self, challenges: ChallengeService, webauthn: WebAuthn) -> WebAuthnService:
        return WebAuthnService(challenges, webauthn)

    @provide(scope=Scope.APP)
    def get_registration_service(self, database: Database, webauthn: WebAuthnService) -> RegistrationService:
        return RegistrationService(partial(registration_transaction, database), partial(user_transaction, database), webauthn)

    @provide(scope=Scope.APP)
    def get_authentication_service(
        self, database: Database, webauthn: WebAuthnService, challenges: ChallengeService, sessions: SessionService
    ) -> AuthenticationService:
        return AuthenticationService(partial(login_transaction, database), webauthn, challenges, sessions)
