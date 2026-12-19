from __future__ import annotations

import asyncio
from base64 import urlsafe_b64decode, urlsafe_b64encode
from contextlib import asynccontextmanager
from dataclasses import replace
from functools import partial
from hashlib import sha256
from json import dumps
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from cbor2 import dumps as cbor
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

from accounts.application.ports import ChallengeRepository
from accounts.application.services import challenges
from accounts.application.services.challenges import ChallengeService
from accounts.application.services.sessions import SessionService
from accounts.application.services.webauthn import WebAuthnService
from accounts.application.webauthn import AuthenticationCredential
from accounts.domain.models import ChallengeBinding, Session
from accounts.domain.session_id import SessionId
from accounts.infrastructure.database import Database
from accounts.infrastructure.repositories.challenges import challenge_transaction
from accounts.infrastructure.repositories.credentials import authentication_transaction
from accounts.infrastructure.repositories.sessions import session_transaction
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

    async def find(challenge_id, *, for_update=False):
        events.append('lock' if for_update else 'read')
        return rows.get(challenge_id)

    async def delete(challenge_id):
        del rows[challenge_id]

    @asynccontextmanager
    async def transaction():
        events.append('begin')
        yield repository
        events.append('commit')

    repository.insert.side_effect = insert
    repository.find.side_effect = find
    repository.delete.side_effect = delete
    challenge_service = ChallengeService(transaction, cleanups.append)
    adapter = PyWebAuthnAdapter(RP_ID, [f'http://{RP_ID}', ORIGIN, f'{ORIGIN}:444'], rp_name='Test Accounts')
    service = WebAuthnService(challenge_service, adapter, MagicMock(spec=SessionService), MagicMock())
    return service, challenge_service, transaction, rows, cleanups, events, now


def test_options_and_verified_results_use_pr06_transactions(setup, private_key, public_key):
    service, challenges, transaction, rows, cleanups, events, _ = setup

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
        assert registration.challenge_id in rows

        async with transaction() as repository:
            assert await challenges.consume_in_transaction(
                repository, registration.challenge_id, binding=ChallengeBinding.registration(SESSION)
            )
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
            assert events[-2:] == ['read', 'commit']
            assert credential_id == CREDENTIAL_ID
            return credential

        response = assertion(private_key, nonce, origin=f'{ORIGIN}:444', count=7)
        verified = await service.verify_authentication(authentication.challenge_id, response, lookup_credential=lookup)
        assert verified.credential is credential
        assert verified.sign_count == 7 and verified.backup_eligible and verified.backup_state
        async with transaction() as repository:
            binding = ChallengeBinding.authentication()
            assert await challenges.consume_in_transaction(repository, authentication.challenge_id, binding=binding)
        assert await service.verify_authentication(authentication.challenge_id, response, lookup_credential=lookup) is None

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
def test_failed_authentication_consumes_challenge(setup, private_key, public_key, change, caplog):
    service, _, _, rows, _, events, _ = setup

    async def exercise():
        options = await service.authentication_options()
        params = {'challenge': decode(options.public_key['challenge']), **change}
        malformed = params.pop('malformed', False)
        unknown = params.pop('unknown_credential', False)
        stored_count = params.pop('stored_count', 0)
        response = '秘密の入力' if malformed else assertion(private_key, **params)
        credential = (
            None if unknown else AuthenticationCredential(CREDENTIAL_ID, SESSION.user_id, public_key, stored_count, backup_eligible=True)
        )
        lookup = AsyncMock(return_value=credential)

        assert await service.verify_authentication(options.challenge_id, response, lookup_credential=lookup) is None
        assert options.challenge_id not in rows
        assert events[-3:] == ['begin', 'lock', 'commit']
        assert await service.verify_authentication(options.challenge_id, response, lookup_credential=lookup) is None
        assert caplog.messages == []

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
    service, _, _, rows, _, _, _ = setup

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


def test_mismatched_or_expired_challenge_cannot_be_consumed(setup, public_key):
    service, _, _, rows, _, _, now = setup

    async def exercise():
        options = await service.registration_options(session=SESSION, username='owner')
        response = attestation(public_key, decode(options.public_key['challenge']))
        for session in (replace(SESSION, user_id=UUID(int=4)), replace(SESSION, session_id_hash=b'd' * 32)):
            assert await service.verify_registration(options.challenge_id, response, session=session) is None
        lookup = AsyncMock()
        assert await service.verify_authentication(options.challenge_id, response, lookup_credential=lookup) is None
        lookup.assert_not_awaited()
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


@pytest.fixture
def authentication_database(monkeypatch):
    monkeypatch.setattr(challenges, 'time', lambda: 100)
    cleanups, events = [], []
    connection = MagicMock()
    cursor = connection.cursor.return_value.__aenter__.return_value
    cursor.fetchone = AsyncMock()
    connection.begin = AsyncMock(side_effect=lambda: events.append('begin'))
    connection.commit = AsyncMock(side_effect=lambda: events.append('commit'))
    connection.rollback = AsyncMock(side_effect=lambda: events.append('rollback'))
    pool = MagicMock()
    pool.acquire.return_value.__aenter__.return_value = connection
    database = Database(pool)
    challenge_service = ChallengeService(partial(challenge_transaction, database), cleanups.append)
    sessions = SessionService(partial(session_transaction, database), 2_592_000, SessionId, cleanups.append)
    adapter = PyWebAuthnAdapter(RP_ID, [ORIGIN], rp_name='Test Accounts')
    service = WebAuthnService(challenge_service, adapter, sessions, partial(authentication_transaction, database))
    return service, cursor, cleanups, events


@pytest.mark.parametrize(('flags', 'count', 'backup_state', 'eligibility'), [(0x1D, 7, True, 1), (0x0D, 0, False, None)])
@pytest.mark.parametrize('session_fails', [False, True])
def test_authentication_saves_verified_backup_state_atomically(
    authentication_database, private_key, public_key, flags, count, backup_state, eligibility, session_fails
):
    service, cursor, cleanups, events = authentication_database
    nonce = b'test nonce'
    challenge_row = (nonce, 'authentication', None, None, 100, 160)
    credential_row = (SESSION.user_id.bytes, public_key, 0, eligibility)
    cursor.fetchone.side_effect = [challenge_row, credential_row, challenge_row, credential_row]

    async def execute(query, params):
        query = query.strip()
        if query.startswith('DELETE'):
            events.append('consume')
        if query.startswith('UPDATE'):
            assert '`backup_state` = %s' in query
            assert params[:2] == (count, backup_state)
            assert params[-1] == CREDENTIAL_ID.hex()
            events.append('update')
        if query.startswith('INSERT'):
            assert 'INTO `session`' in query
            assert params[2] == SESSION.user_id.hex
            events.append('issue')
            if session_fails:
                raise RuntimeError('session書き込み失敗')

    cursor.execute = AsyncMock(side_effect=execute)
    response = assertion(private_key, nonce, flags=flags, count=count)
    if session_fails:
        with pytest.raises(RuntimeError, match='session書き込み失敗'):
            asyncio.run(service.authenticate(UUID(int=9), response))
        assert events[-5:] == ['begin', 'consume', 'update', 'issue', 'rollback']
        assert not cleanups
    else:
        issued = asyncio.run(service.authenticate(UUID(int=9), response))
        assert issued.session.user_id == SESSION.user_id
        assert events[-5:] == ['begin', 'consume', 'update', 'issue', 'commit']
        assert len(cleanups) == 1

    credential_reads = [call.args[0] for call in cursor.execute.await_args_list if 'FROM `credential`' in call.args[0]]
    assert len(credential_reads) == 2
    assert 'FOR UPDATE' not in credential_reads[0]
    assert 'FOR UPDATE' in credential_reads[1]


@pytest.mark.parametrize('change', ['used', 'removed', 'owner', 'key', 'eligibility', 'counter', 'signature'])
def test_authentication_skips_backup_update_on_rejection(authentication_database, private_key, public_key, change):
    service, cursor, cleanups, _ = authentication_database
    nonce = b'test nonce'
    challenge_row = (nonce, 'authentication', None, None, 100, 160)
    credential_row = (SESSION.user_id.bytes, public_key, 0, 1)
    latest_rows = {
        'used': [None],
        'removed': [challenge_row, None],
        'owner': [challenge_row, (UUID(int=9).bytes, public_key, 0, 1)],
        'key': [challenge_row, (SESSION.user_id.bytes, b'changed key', 0, 1)],
        'eligibility': [challenge_row, (SESSION.user_id.bytes, public_key, 0, 0)],
        'counter': [challenge_row, (SESSION.user_id.bytes, public_key, 7, 1)],
        'signature': [challenge_row],
    }
    cursor.fetchone.side_effect = [challenge_row, credential_row, *latest_rows[change]]
    cursor.execute = AsyncMock()

    response = assertion(private_key, nonce, count=7, bad_signature=change == 'signature')
    assert asyncio.run(service.authenticate(UUID(int=9), response)) is None

    operations = [call.args[0].split()[0] for call in cursor.execute.await_args_list]
    assert 'UPDATE' not in operations
    assert 'INSERT' not in operations
    assert operations.count('DELETE') == (0 if change == 'used' else 1)
    assert not cleanups
