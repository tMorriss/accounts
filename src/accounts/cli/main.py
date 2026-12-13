import argparse
import asyncio
import getpass
import json
import os
import sys

from dishka import make_async_container

from accounts.application.services.sessions import SessionService
from accounts.application.services.users import UserError, UserService
from accounts.config import load_settings
from accounts.infrastructure.di import ApplicationProvider, DatabaseProvider, SessionProvider, UserProvider


async def run(args: argparse.Namespace) -> None:
    container = make_async_container(ApplicationProvider(load_settings()), DatabaseProvider(), SessionProvider(), UserProvider())
    try:
        async with container() as scope:
            users = await scope.get(UserService)
            if args.command == 'create-user':
                print(f'ユーザーを作成しました: {await users.create(args.username)}')
                return

            user_id = await users.status()
            if args.command == 'status':
                print(f'ユーザーID: {user_id}' if user_id else 'ユーザー未作成')
                return
            if user_id is None:
                raise UserError('先にユーザーを作成してください。')

            actor = getattr(os, 'getuid', getpass.getuser)()
            sessions = await scope.get(SessionService)
            issued = await sessions.issue(user_id)
            audit = {'actor': actor, 'user_id': str(user_id), 'operation': 'issue-session', 'time': issued.session.created_at}
            print(json.dumps(audit), file=sys.stderr, flush=True)
            print(issued.session_id.encode(), flush=True)
    finally:
        await container.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='accounts', description='アカウント管理CLI')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('create-user', help='初回ユーザーを作成').add_argument('username')
    commands.add_parser('status', help='ユーザーの作成状態を表示')
    commands.add_parser('issue-session', help='通常セッションを発行し、秘密のIDを一度だけ表示')
    args = parser.parse_args(argv)
    try:
        asyncio.run(run(args))
    except UserError as error:
        print(error, file=sys.stderr)
        return 1
    except Exception:
        print('管理操作に失敗しました。設定とDBの状態を確認してください。', file=sys.stderr)
        return 1
    return 0
