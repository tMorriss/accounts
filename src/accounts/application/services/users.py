from time import time
from uuid import UUID, uuid7

from accounts.application.ports import UserTransaction


class UserError(Exception):
    pass


class UserService:
    def __init__(self, transaction: UserTransaction) -> None:
        self._transaction = transaction

    async def create(self, username: str) -> UUID:
        if not username.strip() or len(username) > 100 or not username.isprintable():
            raise UserError('ユーザー名は空白だけを避け、表示可能な100文字以内で指定してください。')
        async with self._transaction() as repository:
            if await repository.find_only() is not None:
                raise UserError('ユーザーは作成済みです。')
            user_id = uuid7()
            await repository.insert(user_id, username, int(time()))
            return user_id

    async def status(self) -> UUID | None:
        async with self._transaction() as repository:
            return await repository.find_only()
