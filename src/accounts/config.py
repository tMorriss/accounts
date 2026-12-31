from __future__ import annotations

from typing import Annotated, Final, Literal

from pydantic import Field, SecretStr, ValidationError, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

SESSION_ABSOLUTE_TTL_SECONDS: Final = 30 * 24 * 60 * 60


def allowed_origins(rp_id: str, origins: list[str]) -> list[str]:
    """公開環境はHTTPSに限定し、開発用のlocalhostだけHTTPを許可する。"""
    return [origin for origin in origins if origin.startswith('https://') or (rp_id == 'localhost' and origin == 'http://localhost:8000')]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        case_sensitive=True,
        env_file=None,
        extra='ignore',
        hide_input_in_errors=True,
    )

    database_host: str = Field(validation_alias='DATABASE_HOST', min_length=1)
    database_port: int = Field(validation_alias='DATABASE_PORT', ge=1, le=65535)
    database_name: str = Field(validation_alias='DATABASE_NAME', min_length=1)
    database_user: str = Field(validation_alias='DATABASE_USER', min_length=1)
    database_password: SecretStr = Field(validation_alias='DATABASE_PASSWORD', min_length=1)
    webauthn_rp_id: str = Field(validation_alias='WEBAUTHN_RP_ID', min_length=1)
    webauthn_rp_name: str = Field(validation_alias='WEBAUTHN_RP_NAME', pattern=r'\S')
    webauthn_origins: Annotated[list[str], NoDecode] = Field(
        validation_alias='WEBAUTHN_ORIGINS',
        min_length=1,
    )
    cookie_domain: str | None = Field(default=None, validation_alias='COOKIE_DOMAIN')
    log_level: Literal['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'] = Field(
        default='INFO',
        validation_alias='LOG_LEVEL',
    )

    @field_validator('webauthn_origins', mode='before')
    @classmethod
    def split_webauthn_origins(cls, value: str | list[str]) -> list[str]:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(',') if origin.strip()]
        return value

    @field_validator('webauthn_origins')
    @classmethod
    def filter_webauthn_origins(cls, origins: list[str], info: ValidationInfo) -> list[str]:
        return allowed_origins(info.data.get('webauthn_rp_id', ''), origins)


def load_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as error:
        # Pydanticのエラー本文には入力値が含まれ得るため、項目名だけを返す。
        names = sorted({str(item['loc'][0]) for item in error.errors() if item.get('loc')})
        if names:
            detail = ', '.join(names)
            raise RuntimeError(f'環境設定が不足または不正です。項目名を確認してください: {detail}') from None
        raise RuntimeError('環境設定が不足または不正です。設定項目を確認してください。') from None
