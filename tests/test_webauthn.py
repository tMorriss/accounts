from __future__ import annotations

import asyncio
from base64 import urlsafe_b64decode, urlsafe_b64encode
from contextlib import asynccontextmanager
from dataclasses import replace
from hashlib import sha256
from json import dumps
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from cbor2 import dumps as cbor
from cbor2 import loads as decode_cbor
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, rsa

from accounts.application.ports import ChallengeRepository
from accounts.application.services import challenges
from accounts.application.services.challenges import ChallengeService
from accounts.application.services.webauthn import WebAuthnService
from accounts.application.webauthn import AuthenticationCredential
from accounts.domain.models import Session
from accounts.infrastructure.webauthn.py_webauthn_adapter import PyWebAuthnAdapter

RP_ID = 'accounts.example.test'
ORIGIN = f'https://{RP_ID}'
SESSION = Session(UUID(int=1), UUID(int=2), b's' * 32, 10, 1000)
CREDENTIAL_ID = b'test-credential'


def encode(data):
    return urlsafe_b64encode(data).decode().rstrip('=')


def decode(data):
    return urlsafe_b64decode(data + '=' * (-len(data) % 4))


def client_data(ceremony, challenge, origin=ORIGIN, cross_origin=False):
    return dumps({'type': f'webauthn.{ceremony}', 'challenge': encode(challenge), 'origin': origin, 'crossOrigin': cross_origin}).encode()


def authenticator_data(rp_id, flags, count):
    return sha256(rp_id.encode()).digest() + bytes([flags]) + count.to_bytes(4, 'big')


def credential_json(response, *, raw_id=CREDENTIAL_ID, encoded_id=None):
    return dumps(
        {'id': encode(raw_id) if encoded_id is None else encoded_id, 'rawId': encode(raw_id), 'type': 'public-key', 'response': response}
    )


@pytest.fixture
def private_key():
    return ec.generate_private_key(ec.SECP256R1())


@pytest.fixture
def public_key(private_key):
    numbers = private_key.public_key().public_numbers()
    return cbor({1: 2, 3: -7, -1: 1, -2: numbers.x.to_bytes(32, 'big'), -3: numbers.y.to_bytes(32, 'big')})


def assertion(
    private_key,
    challenge,
    *,
    origin=ORIGIN,
    rp_id=RP_ID,
    user_handle=SESSION.user_id.bytes,
    flags=0x1D,
    count=0,
    cross_origin=False,
    bad_signature=False,
    raw_id=CREDENTIAL_ID,
    encoded_id=None,
):
    client = client_data('get', challenge, origin, cross_origin)
    auth = authenticator_data(rp_id, flags, count)
    signature = b'invalid' if bad_signature else private_key.sign(auth + sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
    return credential_json(
        {
            'clientDataJSON': encode(client),
            'authenticatorData': encode(auth),
            'signature': encode(signature),
            'userHandle': encode(user_handle) if user_handle is not None else None,
        },
        raw_id=raw_id,
        encoded_id=encoded_id,
    )


def attestation(
    public_key,
    challenge,
    *,
    credential_id=CREDENTIAL_ID,
    raw_id=CREDENTIAL_ID,
    transports=None,
    origin=ORIGIN,
    rp_id=RP_ID,
    flags=0x5D,
    cross_origin=False,
):
    auth = authenticator_data(rp_id, flags, 0) + UUID(int=3).bytes + len(credential_id).to_bytes(2, 'big') + credential_id + public_key
    return credential_json(
        {
            'clientDataJSON': encode(client_data('create', challenge, origin, cross_origin)),
            'attestationObject': encode(cbor({'fmt': 'none', 'authData': auth, 'attStmt': {}})),
            'transports': transports,
        },
        raw_id=raw_id,
    )


@pytest.fixture
def setup(monkeypatch):
    now = [100]
    monkeypatch.setattr(challenges, 'time', lambda: now[0])
    rows, cleanups, events = {}, [], []
    repository = AsyncMock(spec=ChallengeRepository)

    async def insert(challenge):
        rows[challenge.challenge_id] = challenge

    async def find_active_for_update(challenge_id, requested_now):
        events.append('lock')
        challenge = rows.get(challenge_id)
        if challenge is None or not challenge.created_at <= requested_now < challenge.expires_at:
            return None
        return challenge

    async def delete(challenge_id):
        del rows[challenge_id]

    @asynccontextmanager
    async def transaction():
        events.append('begin')
        yield repository
        events.append('commit')

    repository.insert.side_effect = insert
    repository.find_active_for_update.side_effect = find_active_for_update
    repository.delete.side_effect = delete
    challenge_service = ChallengeService(transaction, cleanups.append)
    adapter = PyWebAuthnAdapter(RP_ID, [ORIGIN, f'{ORIGIN}:444'], rp_name='Test Accounts')
    return WebAuthnService(challenge_service, adapter), rows, cleanups, events, now


def test_options_and_verified_results_use_consumed_challenges(setup, private_key, public_key):
    service, rows, cleanups, events, _ = setup

    async def exercise():
        registration = await service.registration_options(session=SESSION, username='owner')
        register = registration.public_key
        assert register['user'] == {'id': encode(SESSION.user_id.bytes), 'name': 'owner', 'displayName': 'owner'}
        assert register['rp']['id'] == RP_ID
        assert register['attestation'] == 'none'
        assert register['authenticatorSelection'] == {'residentKey': 'required', 'requireResidentKey': True, 'userVerification': 'required'}
        assert register['timeout'] == 60_000
        assert events == ['begin', 'commit']
        assert len(cleanups) == 1
        nonce = decode(register['challenge'])
        assert nonce == rows[registration.challenge_id].challenge_value
        assert SESSION.session_id_hash.hex() not in dumps(register)

        result = await service.verify_registration(
            registration.challenge_id, attestation(public_key, nonce, transports=['internal']), session=SESSION
        )
        assert result.credential_id == CREDENTIAL_ID
        assert result.public_key == public_key
        assert result.aaguid == UUID(int=3)
        assert result.sign_count == 0 and result.backup_eligible and result.backup_state
        assert result.transports == ('internal',)
        assert registration.challenge_id not in rows
        assert await service.verify_registration(registration.challenge_id, '', session=SESSION) is None

        authentication = await service.authentication_options()
        request = authentication.public_key
        assert request['allowCredentials'] == []
        assert request['userVerification'] == 'required'
        assert request['rpId'] == RP_ID
        assert request['timeout'] == 60_000
        nonce = decode(request['challenge'])
        assert nonce == rows[authentication.challenge_id].challenge_value
        credential = AuthenticationCredential(
            result.credential_id, SESSION.user_id, result.public_key, sign_count=result.sign_count, backup_eligible=result.backup_eligible
        )

        async def lookup(credential_id):
            assert credential_id == CREDENTIAL_ID
            return credential

        response = assertion(private_key, nonce, origin=f'{ORIGIN}:444', count=7)
        verified = await service.verify_authentication(response, nonce, lookup_credential=lookup)
        assert verified.credential is credential
        assert verified.sign_count == 7 and verified.backup_eligible and verified.backup_state

    asyncio.run(exercise())


@pytest.mark.parametrize(
    'change',
    [
        {'origin': f'http://{RP_ID}'},
        {'origin': f'{ORIGIN}:443'},
        {'rp_id': 'other.example.test'},
        {'challenge': b'other'},
        {'flags': 0x18},
        {'flags': 0x19},
        {'flags': 0x05},
        {'bad_signature': True},
        {'cross_origin': True},
        {'user_handle': None},
        {'user_handle': UUID(int=99).bytes},
        {'raw_id': b'other'},
        {'raw_id': b'x' * 1025},
        {'encoded_id': 'mismatch'},
        {'malformed': True},
        {'unknown_credential': True},
        {'stored_count': 7, 'count': 7},
        {'stored_count': 7, 'count': 6},
        {'stored_count': 7, 'count': 0},
    ],
)
def test_failed_authentication_logs_reason_without_response(setup, private_key, public_key, change, caplog):
    service, _, _, _, _ = setup
    caplog.set_level('INFO', logger='accounts')

    async def exercise():
        nonce = b'nonce'
        params = {'challenge': nonce, **change}
        malformed = params.pop('malformed', False)
        unknown = params.pop('unknown_credential', False)
        stored_count = params.pop('stored_count', 0)
        response = '秘密の入力' if malformed else assertion(private_key, **params)
        credential = (
            None if unknown else AuthenticationCredential(CREDENTIAL_ID, SESSION.user_id, public_key, stored_count, backup_eligible=True)
        )
        lookup = AsyncMock(return_value=credential)

        assert await service.verify_authentication(response, nonce, lookup_credential=lookup) is None
        assert caplog.records
        assert all(record.levelname == 'INFO' for record in caplog.records)
        assert response not in caplog.text

    asyncio.run(exercise())


@pytest.mark.parametrize(
    'change',
    [
        {'origin': f'https://other.{RP_ID}'},
        {'rp_id': 'other.example.test'},
        {'challenge': b'other'},
        {'flags': 0x58},
        {'flags': 0x59},
        {'cross_origin': True},
        {'raw_id': b'other'},
        {'malformed': True},
        {'oversize': True},
    ],
)
def test_failed_registration_consumes_challenge(setup, public_key, change):
    service, rows, _, _, _ = setup

    async def exercise():
        options = await service.registration_options(session=SESSION, username='owner')
        params = {'challenge': decode(options.public_key['challenge']), **change}
        malformed = params.pop('malformed', False)
        if params.pop('oversize', False):
            params.update(credential_id=b'x' * 1025, raw_id=b'x' * 1025)
        response = '{' if malformed else attestation(public_key, **params)
        assert await service.verify_registration(options.challenge_id, response, session=SESSION) is None
        assert options.challenge_id not in rows

    asyncio.run(exercise())


@pytest.mark.parametrize('extra_label', [-4, 2])
def test_registration_rejects_unexpected_key_parameters(setup, public_key, extra_label):
    service, rows, _, _, _ = setup
    key = cbor({**decode_cbor(public_key), extra_label: b'unexpected'})

    async def exercise():
        options = await service.registration_options(session=SESSION, username='owner')
        response = attestation(key, decode(options.public_key['challenge']))
        assert await service.verify_registration(options.challenge_id, response, session=SESSION) is None
        assert options.challenge_id not in rows

    asyncio.run(exercise())


def test_registration_accepts_public_okp_and_rsa_parameters():
    adapter = PyWebAuthnAdapter(RP_ID, [ORIGIN], rp_name='Test Accounts')
    okp = ed25519.Ed25519PrivateKey.generate().public_key()
    rsa_numbers = rsa.generate_private_key(public_exponent=65537, key_size=2048).public_key().public_numbers()
    for key in (
        cbor({1: 1, 3: -8, -1: 6, -2: okp.public_bytes_raw()}),
        cbor({1: 3, 3: -257, -1: rsa_numbers.n.to_bytes(256), -2: rsa_numbers.e.to_bytes(3)}),
    ):
        result = asyncio.run(adapter.verify_registration(attestation(key, b'nonce'), b'nonce'))
        assert result.public_key == key


def test_mismatched_or_expired_challenge_cannot_be_consumed(setup, public_key):
    service, rows, _, _, now = setup

    async def exercise():
        options = await service.registration_options(session=SESSION, username='owner')
        response = attestation(public_key, decode(options.public_key['challenge']))
        for session in (replace(SESSION, user_id=UUID(int=4)), replace(SESSION, session_id_hash=b'd' * 32)):
            assert await service.verify_registration(options.challenge_id, response, session=session) is None
        assert options.challenge_id in rows
        now[0] += 60
        assert await service.verify_registration(options.challenge_id, response, session=SESSION) is None
        assert options.challenge_id in rows

    asyncio.run(exercise())


@pytest.mark.parametrize(('stored_count', 'response_count'), [(0, 0), (5, 7)])
def test_valid_counter_and_missing_metadata_are_supported(private_key, public_key, stored_count, response_count):
    adapter = PyWebAuthnAdapter(RP_ID, [ORIGIN], rp_name='Test Accounts')
    credential = AuthenticationCredential(CREDENTIAL_ID, SESSION.user_id, public_key, sign_count=stored_count)
    nonce = b'nonce'
    verified = asyncio.run(adapter.verify_authentication(assertion(private_key, nonce, count=response_count), nonce, credential))
    assert verified.sign_count == response_count
    assert asyncio.run(adapter.verify_authentication('{', nonce, credential)) is None
    registration = asyncio.run(adapter.verify_registration(attestation(public_key, nonce), nonce))
    assert registration.transports is None
