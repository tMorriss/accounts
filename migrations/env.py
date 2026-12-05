from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool
from sqlalchemy.engine import URL


config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = None


def _database_url() -> URL:
    required = (
        'DATABASE_HOST',
        'DATABASE_PORT',
        'DATABASE_NAME',
        'DATABASE_USER',
        'DATABASE_PASSWORD',
    )
    missing = [name for name in required if not os.environ.get(name)]
    if missing:
        names = ', '.join(missing)
        raise RuntimeError(f'migrationに必要な環境変数がありません: {names}')

    try:
        port = int(os.environ['DATABASE_PORT'])
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise RuntimeError('DATABASE_PORTは1から65535の整数で指定してください。') from None

    return URL.create(
        drivername='mysql+pymysql',
        username=os.environ['DATABASE_USER'],
        password=os.environ['DATABASE_PASSWORD'],
        host=os.environ['DATABASE_HOST'],
        port=port,
        database=os.environ['DATABASE_NAME'],
        query={'charset': 'utf8mb4'},
    )


def run_migrations_offline() -> None:
    context.configure(
        url=_database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={'paramstyle': 'named'},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(_database_url(), poolclass=pool.NullPool)
    try:
        with connectable.connect() as connection:
            context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
