from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from asyncmy.connection import Connection

from accounts.application.ports import LoginRepositories
from accounts.application.webauthn import AuthenticationCredential, VerifiedAuthentication
from accounts.infrastructure.database import Database
from accounts.infrastructure.repositories.challenges import MariaDBChallengeRepository
from accounts.infrastructure.repositories.sessions import MariaDBSessionRepository


class MariaDBCredentialRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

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
