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
            user_id = uuid7()
            if not await repository.insert(user_id, username, int(time())):
                raise UserError('ユーザーが既に存在します。')
            return user_id

    async def list_users(self) -> list[tuple[UUID, str]]:
        async with self._transaction() as repository:
            return await repository.list_users()

    async def check_exists(self, user_id: UUID) -> None:
        """指定したユーザーが存在しない場合はUserErrorを送出する。"""
        async with self._transaction() as repository:
            if not await repository.exists(user_id):
                raise UserError('指定したユーザーが存在しません。')
