from __future__ import annotations

import pytest

from accounts import config

VALID_ENVIRONMENT = {
    'DATABASE_HOST': 'localhost',
    'DATABASE_PORT': '3306',
    'DATABASE_NAME': 'accounts',
    'DATABASE_USER': 'accounts',
    'DATABASE_PASSWORD': 'test-only',
    'WEBAUTHN_RP_ID': 'localhost',
    'WEBAUTHN_RP_NAME': 'Test Accounts',
    'WEBAUTHN_ORIGINS': 'https://localhost',
    'LOG_LEVEL': 'INFO',
}


def set_valid_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in VALID_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)


def test_load_settings_splits_and_trims_comma_separated_origins(monkeypatch: pytest.MonkeyPatch) -> None:
    set_valid_environment(monkeypatch)
    monkeypatch.setenv('WEBAUTHN_ORIGINS', ' https://one.example, ,https://two.example, ')

    settings = config.load_settings()

    assert settings.webauthn_origins == ['https://one.example', 'https://two.example']
    assert settings.cookie_domain is None


def test_session_lifetime_is_fixed_even_with_legacy_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    set_valid_environment(monkeypatch)
    monkeypatch.setenv('SESSION_ABSOLUTE_TTL_SECONDS', 'invalid')
    assert 'session_absolute_ttl_seconds' not in config.load_settings().model_dump()
    assert config.SESSION_ABSOLUTE_TTL_SECONDS == 2_592_000


def test_split_webauthn_origins_preserves_a_list() -> None:
    origins = ['https://one.example', 'https://two.example']

    assert config.Settings.split_webauthn_origins(origins) is origins


def test_load_settings_requires_webauthn_rp_name(monkeypatch: pytest.MonkeyPatch) -> None:
    set_valid_environment(monkeypatch)
    monkeypatch.delenv('WEBAUTHN_RP_NAME', raising=False)

    with pytest.raises(RuntimeError, match='WEBAUTHN_RP_NAME'):
        config.load_settings()


@pytest.mark.parametrize('name', ['', ' \t '])
def test_load_settings_rejects_blank_webauthn_rp_name(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    set_valid_environment(monkeypatch)
    monkeypatch.setenv('WEBAUTHN_RP_NAME', name)

    with pytest.raises(RuntimeError, match='WEBAUTHN_RP_NAME'):
        config.load_settings()


def test_load_settings_rejects_empty_origins_without_showing_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    set_valid_environment(monkeypatch)
    monkeypatch.setenv('WEBAUTHN_ORIGINS', ' , , ')

    with pytest.raises(RuntimeError) as error:
        config.load_settings()

    assert 'WEBAUTHN_ORIGINS' in str(error.value)
    assert 'test-only' not in str(error.value)


def test_load_settings_reports_missing_fields_by_name_only(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (*VALID_ENVIRONMENT, 'COOKIE_DOMAIN'):
        monkeypatch.delenv(name, raising=False)

    with pytest.raises(RuntimeError) as error:
        config.load_settings()

    assert 'DATABASE_PASSWORD' in str(error.value)
    assert 'WEBAUTHN_ORIGINS' in str(error.value)
    assert '設定値' not in str(error.value)


def test_load_settings_handles_validation_error_without_locations(monkeypatch: pytest.MonkeyPatch) -> None:
    class EmptyLocationError(Exception):
        def errors(self) -> list[dict[str, object]]:
            return [{}]

    def raise_validation_error() -> None:
        raise EmptyLocationError()

    monkeypatch.setattr(config, 'Settings', raise_validation_error)
    monkeypatch.setattr(config, 'ValidationError', EmptyLocationError)

    with pytest.raises(RuntimeError, match='設定項目を確認してください'):
        config.load_settings()


@pytest.mark.parametrize(
    ('rp_id', 'origin', 'allowed'),
    [
        ('localhost', 'http://localhost:8000', True),
        ('localhost', 'http://localhost:8001', False),
        ('localhost', 'http://localhost:8000.example.org', False),
        ('localhost', 'http://127.0.0.1:8000', False),
        ('accounts.example', 'http://localhost:8000', False),
        ('accounts.example', 'http://accounts.example', False),
    ],
)
def test_local_http_origin_requires_explicit_origin_and_local_rp(rp_id, origin, allowed):
    https = 'https://accounts.example'
    values = {**VALID_ENVIRONMENT, 'WEBAUTHN_RP_ID': rp_id}
    assert config.Settings(**values).webauthn_origins == ['https://localhost']
    values['WEBAUTHN_ORIGINS'] = f'{https},{origin}'
    settings = config.Settings(**values)
    assert settings.webauthn_origins == ([https, origin] if allowed else [https])
