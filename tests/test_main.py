from __future__ import annotations

import asyncio
import importlib

import pytest

from accounts.config import Settings


def set_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    values = {
        'DATABASE_HOST': 'localhost',
        'DATABASE_PORT': '3306',
        'DATABASE_NAME': 'accounts',
        'DATABASE_USER': 'accounts',
        'DATABASE_PASSWORD': 'test-only',
        'WEBAUTHN_RP_ID': 'localhost',
        'WEBAUTHN_ORIGINS': 'https://localhost',
        'LOG_LEVEL': 'INFO',
    }
    for name, value in values.items():
        monkeypatch.setenv(name, value)


@pytest.fixture
def main_module(monkeypatch: pytest.MonkeyPatch):
    set_environment(monkeypatch)
    return importlib.import_module('accounts.main')


def test_application_provider_returns_configured_settings(main_module: object) -> None:
    settings = Settings()

    provider = main_module.ApplicationProvider(settings)

    assert provider.get_settings() is settings


def test_create_app_uses_supplied_settings(monkeypatch: pytest.MonkeyPatch, main_module: object) -> None:
    settings = Settings()
    monkeypatch.setattr(main_module, 'load_settings', lambda: pytest.fail('設定を再読込しない'))

    app = main_module.create_app(settings)

    assert app.title == 'Personal Accounts'
    asyncio.run(app.state.dishka_container.close())


def test_create_app_loads_settings_when_none_is_supplied(monkeypatch: pytest.MonkeyPatch, main_module: object) -> None:
    settings = Settings()
    monkeypatch.setattr(main_module, 'load_settings', lambda: settings)

    app = main_module.create_app()

    assert app.title == 'Personal Accounts'
    asyncio.run(app.state.dishka_container.close())


def test_lifespan_closes_container_after_success_and_exception(main_module: object) -> None:
    app = main_module.create_app(Settings())

    class ContainerStub:
        closed = 0

        async def get(self, dependency: object) -> None:
            assert dependency is main_module.Pool

        async def close(self) -> None:
            self.closed += 1

    container = ContainerStub()
    app.state.dishka_container = container

    async def exercise_lifespan() -> None:
        async with app.router.lifespan_context(app):
            pass
        with pytest.raises(RuntimeError, match='request failed'):
            async with app.router.lifespan_context(app):
                raise RuntimeError('request failed')

    asyncio.run(exercise_lifespan())

    assert container.closed == 2
