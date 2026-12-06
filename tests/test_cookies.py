from __future__ import annotations

from http.cookies import SimpleCookie

from starlette.responses import Response

from accounts.web.security.cookies import SESSION_COOKIE_NAME, clear_auth_cookie, set_auth_cookie


def test_set_auth_cookie_has_required_attributes_and_host_only_scope() -> None:
    response = Response()

    set_auth_cookie(response, 'random-session-id', max_age_seconds=2_592_000, cookie_domain=None)

    cookie = response.headers['set-cookie']
    assert cookie.startswith(f'{SESSION_COOKIE_NAME}=random-session-id;')
    assert 'Max-Age=2592000' in cookie
    assert 'Path=/' in cookie
    assert 'Secure' in cookie
    assert 'HttpOnly' in cookie
    assert 'SameSite=lax' in cookie
    assert 'Domain=' not in cookie


def test_set_auth_cookie_uses_configured_domain() -> None:
    response = Response()

    set_auth_cookie(response, 'random-session-id', max_age_seconds=60, cookie_domain='example.test')

    assert 'Domain=example.test' in response.headers['set-cookie']


def test_clear_auth_cookie_uses_matching_scope_and_security_attributes() -> None:
    response = Response()

    clear_auth_cookie(response, cookie_domain='example.test')

    cookie = response.headers['set-cookie']
    parsed_cookie = SimpleCookie()
    parsed_cookie.load(cookie)
    assert parsed_cookie[SESSION_COOKIE_NAME].value == ''
    assert 'Max-Age=0' in cookie
    assert 'expires=' in cookie.lower()
    assert 'Path=/' in cookie
    assert 'Domain=example.test' in cookie
    assert 'Secure' in cookie
    assert 'HttpOnly' in cookie
    assert 'SameSite=lax' in cookie
