from typing import Literal
from uuid import UUID

from accounts.application.ports import CredentialManagementTransaction
from accounts.domain.models import CredentialSummary

type DeletionResult = Literal['deleted', 'missing', 'last']


class CredentialService:
    def __init__(self, transaction: CredentialManagementTransaction) -> None:
        self._transaction = transaction

    async def list_owned(self, user_id: UUID) -> list[CredentialSummary]:
        async with self._transaction() as repository:
            return await repository.list_owned(user_id)

    async def delete_owned(self, user_id: UUID, credential_id: bytes) -> DeletionResult:
        async with self._transaction() as repository:
            owned_ids = await repository.lock_owned_ids(user_id)
            if credential_id not in owned_ids:
                return 'missing'
            if len(owned_ids) == 1:
                return 'last'
            await repository.delete_owned(user_id, credential_id)
        return 'deleted'
