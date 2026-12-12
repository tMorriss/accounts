from __future__ import annotations

from ipaddress import ip_address

import pytest
from starlette.datastructures import Headers

from accounts.domain.models import SessionClientMetadata
from accounts.infrastructure.security.client_metadata import get_client_metadata


@pytest.mark.parametrize('host', ['192.0.2.1', '2001:db8::1'])
def test_metadata_keeps_only_allowed_headers_and_the_server_supplied_client_address(host: str) -> None:
    headers = Headers(
        {
            'User-Agent': ' Agent ',
            'Sec-CH-UA': 'Brand',
            'Sec-CH-UA-Mobile': '?0',
            'Sec-CH-UA-Platform': 'OS',
            'Sec-CH-UA-Full-Version-List': 'Brand version',
            'Sec-CH-UA-Platform-Version': 'OS version',
            'Sec-CH-UA-Full-Version': 'Legacy version',
            'X-Forwarded-For': '192.0.2.2',
            'Forwarded': 'for=192.0.2.3',
        }
    )

    assert get_client_metadata(headers, host) == SessionClientMetadata(
        ' Agent ', 'Brand', '?0', 'OS', 'Brand version', 'OS version', 'Legacy version', ip_address(host).packed
    )


@pytest.mark.parametrize('host', [None, 'invalid'])
def test_metadata_omits_invalid_addresses_and_values_that_do_not_fit_the_schema(host: str | None) -> None:
    headers = {'user-agent': 'a' * 2049, 'sec-ch-ua-mobile': '?' * 16, 'x-forwarded-for': '192.0.2.1'}

    assert get_client_metadata(headers, host) == SessionClientMetadata(sec_ch_ua_mobile='?' * 16)
