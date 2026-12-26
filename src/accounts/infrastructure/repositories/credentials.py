import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from asyncmy.connection import Connection
from asyncmy.errors import IntegrityError

from accounts.application.ports import LoginRepositories, RegistrationRepositories
from accounts.application.webauthn import AuthenticationCredential, VerifiedAuthentication, VerifiedRegistration
from accounts.domain.models import CredentialSummary
from accounts.infrastructure.database import Database
from accounts.infrastructure.repositories.sessions import MariaDBSessionRepository


class MariaDBCredentialRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def list(self, user_id: UUID) -> list[CredentialSummary]:
        async with self._connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT `credential_id`, `display_name`, `created_at`, `last_used_at`, `aaguid`
                FROM `credential` WHERE `user_id` = UNHEX(%s)
                ORDER BY `created_at`, `credential_id`
                """,
                (user_id.hex,),
            )
            return [
                CredentialSummary(credential_id, display_name, created_at, last_used_at, None if aaguid is None else UUID(bytes=aaguid))
                for credential_id, display_name, created_at, last_used_at, aaguid in await cursor.fetchall()
            ]

    async def lock(self, user_id: UUID) -> set[bytes]:
        async with self._connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT `credential_id` FROM `credential` WHERE `user_id` = UNHEX(%s)
                ORDER BY `credential_id` FOR UPDATE
                """,
                (user_id.hex,),
            )
            return {credential_id for (credential_id,) in await cursor.fetchall()}

    async def delete(self, user_id: UUID, credential_id: bytes) -> None:
        async with self._connection.cursor() as cursor:
            await cursor.execute(
                'DELETE FROM `credential` WHERE `user_id` = UNHEX(%s) AND `credential_id` = UNHEX(%s)',
                (user_id.hex, credential_id.hex()),
            )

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

    async def find_for_update(self, credential_id: bytes) -> AuthenticationCredential | None:
        async with self._connection.cursor() as cursor:
            await cursor.execute(
                """
                SELECT `user_id`, `public_key`, `sign_count`, `backup_eligible`
                FROM `credential` WHERE `credential_id` = UNHEX(%s) FOR UPDATE
                """,
                (credential_id.hex(),),
            )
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
        yield LoginRepositories(MariaDBCredentialRepository(connection), MariaDBSessionRepository(connection))


@asynccontextmanager
async def registration_transaction(database: Database) -> AsyncIterator[RegistrationRepositories]:
    async with database.transaction() as connection:
        yield RegistrationRepositories(MariaDBCredentialRepository(connection), MariaDBSessionRepository(connection))


@asynccontextmanager
async def credential_management_transaction(database: Database) -> AsyncIterator[MariaDBCredentialRepository]:
    async with database.transaction() as connection:
        yield MariaDBCredentialRepository(connection)
