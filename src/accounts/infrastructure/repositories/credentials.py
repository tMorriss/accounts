import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from asyncmy.connection import Connection
from asyncmy.errors import IntegrityError

from accounts.application.ports import LoginRepositories, RegistrationRepositories
from accounts.application.webauthn import AuthenticationCredential, VerifiedAuthentication, VerifiedRegistration
from accounts.infrastructure.database import Database
from accounts.infrastructure.repositories.challenges import MariaDBChallengeRepository
from accounts.infrastructure.repositories.sessions import MariaDBSessionRepository


class MariaDBCredentialRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def insert(self, user_id: UUID, credential: VerifiedRegistration, display_name: str | None, now: int) -> bool:
        transports = None if credential.transports is None else json.dumps(credential.transports)
        async with self._connection.cursor() as cursor:
            try:
                await cursor.execute(
                    """
                    INSERT INTO `credential` (
                        `credential_id`, `user_id`, `public_key`, `sign_count`, `transports`, `aaguid`,
                        `backup_eligible`, `backup_state`, `display_name`, `created_at`
                    ) VALUES (UNHEX(%s), UNHEX(%s), UNHEX(%s), %s, %s, UNHEX(%s), %s, %s, %s, %s)
                    """,
                    (
                        credential.credential_id.hex(),
                        user_id.hex,
                        credential.public_key.hex(),
                        credential.sign_count,
                        transports,
                        credential.aaguid.hex,
                        credential.backup_eligible,
                        credential.backup_state,
                        display_name,
                        now,
                    ),
                )
            except IntegrityError as error:
                if error.args[0] == 1062:
                    return False
                raise
        return True

    async def find(self, credential_id: bytes, *, for_update: bool = False) -> AuthenticationCredential | None:
        query = """
            SELECT `user_id`, `public_key`, `sign_count`, `backup_eligible`
            FROM `credential` WHERE `credential_id` = UNHEX(%s)
        """
        if for_update:
            query += ' FOR UPDATE'
        async with self._connection.cursor() as cursor:
            await cursor.execute(query, (credential_id.hex(),))
            row = await cursor.fetchone()
        if row is None:
            return None
        user_id, public_key, sign_count, eligible = row
        return AuthenticationCredential(
            credential_id, UUID(bytes=user_id), public_key, sign_count, None if eligible is None else bool(eligible)
        )

    async def record_use(self, result: VerifiedAuthentication, now: int) -> None:
        async with self._connection.cursor() as cursor:
            await cursor.execute(
                """
                UPDATE `credential` SET `backup_state` = %s, `sign_count` = %s, `last_used_at` = %s
                WHERE `credential_id` = UNHEX(%s)
                """,
                (result.backup_state, result.sign_count, now, result.credential.credential_id.hex()),
            )


@asynccontextmanager
async def login_transaction(database: Database) -> AsyncIterator[LoginRepositories]:
    async with database.transaction() as connection:
        yield LoginRepositories(
            MariaDBChallengeRepository(connection), MariaDBCredentialRepository(connection), MariaDBSessionRepository(connection)
        )


@asynccontextmanager
async def registration_transaction(database: Database) -> AsyncIterator[RegistrationRepositories]:
    async with database.transaction() as connection:
        yield RegistrationRepositories(
            MariaDBChallengeRepository(connection), MariaDBCredentialRepository(connection), MariaDBSessionRepository(connection)
        )
