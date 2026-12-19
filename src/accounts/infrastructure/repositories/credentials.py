from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from asyncmy.connection import Connection

from accounts.application.ports import AuthenticationCredentialRepository, AuthenticationRepositories
from accounts.application.webauthn import AuthenticationCredential, VerifiedAuthentication
from accounts.infrastructure.database import Database
from accounts.infrastructure.repositories.challenges import MariaDBChallengeRepository
from accounts.infrastructure.repositories.sessions import MariaDBSessionRepository


class MariaDBAuthenticationCredentialRepository(AuthenticationCredentialRepository):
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
        user_id, public_key, sign_count, backup_eligible = row
        return AuthenticationCredential(
            credential_id, UUID(bytes=user_id), public_key, sign_count, None if backup_eligible is None else bool(backup_eligible)
        )

    async def update_usage(self, verified: VerifiedAuthentication, now: int) -> None:
        async with self._connection.cursor() as cursor:
            await cursor.execute(
                """
                UPDATE `credential` SET `sign_count` = %s, `backup_state` = %s, `last_used_at` = %s
                WHERE `credential_id` = UNHEX(%s)
                """,
                (verified.sign_count, verified.backup_state, now, verified.credential.credential_id.hex()),
            )


@asynccontextmanager
async def authentication_transaction(database: Database) -> AsyncIterator[AuthenticationRepositories]:
    async with database.transaction() as connection:
        yield AuthenticationRepositories(
            MariaDBChallengeRepository(connection),
            MariaDBAuthenticationCredentialRepository(connection),
            MariaDBSessionRepository(connection),
        )
