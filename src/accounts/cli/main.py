import argparse
import asyncio
import getpass
import json
import os
import sys
from contextlib import AsyncExitStack
from uuid import UUID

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

            if args.command == 'status':
                accounts = await users.list_users()
                if not accounts:
                    print('ユーザー未作成')
                for user_id, username in accounts:
                    print(f'{user_id}\t{username}')
                return

            user_id = args.user_id
            await users.check_exists(user_id)
            actor = getattr(os, 'getuid', getpass.getuser)()
            sessions = await scope.get(SessionService)
            async with AsyncExitStack() as cleanup:
                issued = await sessions.issue(user_id, defer_cleanup=cleanup.push_async_callback)
                audit = {'actor': actor, 'user_id': str(user_id), 'operation': 'issue-session', 'time': issued.session.created_at}
                print(json.dumps(audit), file=sys.stderr, flush=True)
                print(issued.session_id.encode(), flush=True)
    finally:
        await container.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='accounts', description='アカウント管理CLI')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('create-user', help='ユーザーを作成').add_argument('username')
    commands.add_parser('status', help='ユーザーのUUIDと名前を表示')
    commands.add_parser('issue-session', help='通常セッションを発行し、秘密のIDを一度だけ表示').add_argument('user_id', type=UUID)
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
