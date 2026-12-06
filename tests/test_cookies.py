from __future__ import annotations

from http.cookies import SimpleCookie

from starlette.responses import Response

from accounts.web.security.cookies import SESSION_COOKIE_NAME, clear_auth_cookie, set_auth_cookie


def test_set_auth_cookie_has_required_attributes_and_host_only_scope() -> None:
    response = Response()

    set_auth_cookie(response, 'random-session-id', max_age_seconds=2_592_000, cookie_domain=None)

    parsed_cookie = SimpleCookie()
    parsed_cookie.load(response.headers['set-cookie'])
    auth_cookie = parsed_cookie[SESSION_COOKIE_NAME]
    assert auth_cookie.value == 'random-session-id'
    assert auth_cookie['max-age'] == '2592000'
    assert auth_cookie['path'] == '/'
    assert auth_cookie['secure']
    assert auth_cookie['httponly']
    assert auth_cookie['samesite'] == 'lax'
    assert auth_cookie['domain'] == ''


def test_set_auth_cookie_uses_configured_domain() -> None:
    response = Response()

    set_auth_cookie(response, 'random-session-id', max_age_seconds=60, cookie_domain='example.test')

    parsed_cookie = SimpleCookie()
    parsed_cookie.load(response.headers['set-cookie'])
    assert parsed_cookie[SESSION_COOKIE_NAME]['domain'] == 'example.test'


def test_clear_auth_cookie_uses_matching_scope_and_security_attributes() -> None:
    response = Response()

    clear_auth_cookie(response, cookie_domain='example.test')

    cookie = response.headers['set-cookie']
    parsed_cookie = SimpleCookie()
    parsed_cookie.load(cookie)
    auth_cookie = parsed_cookie[SESSION_COOKIE_NAME]
    assert auth_cookie.value == ''
    assert auth_cookie['max-age'] == '0'
    assert auth_cookie['expires']
    assert auth_cookie['path'] == '/'
    assert auth_cookie['domain'] == 'example.test'
    assert auth_cookie['secure']
    assert auth_cookie['httponly']
    assert auth_cookie['samesite'] == 'lax'
