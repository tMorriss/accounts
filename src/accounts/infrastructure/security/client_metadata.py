from __future__ import annotations

from collections.abc import Mapping
from ipaddress import ip_address

from accounts.domain.models import SessionClientMetadata


def get_client_metadata(headers: Mapping[str, str], client_host: str | None) -> SessionClientMetadata:
    """接続元はASGIサーバーの接続情報から渡す。転送ヘッダーはここでは参照しない。"""
    try:
        packed_address = ip_address(client_host).packed if client_host is not None else None
    except ValueError:
        packed_address = None

    return SessionClientMetadata(
        user_agent=_header(headers, 'user-agent', 2048),
        sec_ch_ua=_header(headers, 'sec-ch-ua', 512),
        sec_ch_ua_mobile=_header(headers, 'sec-ch-ua-mobile', 16),
        sec_ch_ua_platform=_header(headers, 'sec-ch-ua-platform', 128),
        sec_ch_ua_full_version_list=_header(headers, 'sec-ch-ua-full-version-list', 1024),
        sec_ch_ua_platform_version=_header(headers, 'sec-ch-ua-platform-version', 128),
        sec_ch_ua_full_version=_header(headers, 'sec-ch-ua-full-version', 128),
        ip_address=packed_address,
    )


def _header(headers: Mapping[str, str], name: str, max_length: int) -> str | None:
    value = headers.get(name)
    return value if value is not None and len(value) <= max_length else None
