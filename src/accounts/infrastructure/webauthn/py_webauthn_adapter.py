from __future__ import annotations

from asyncio import to_thread
from logging import getLogger
from uuid import UUID

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import (
    bytes_to_base64url,
    decode_credential_public_key,
    decoded_public_key_to_cryptography,
    options_to_json_dict,
    parse_authentication_credential_json,
    parse_cbor,
    parse_client_data_json,
    parse_registration_credential_json,
)
from webauthn.helpers.cose import COSEKTY, COSEKey
from webauthn.helpers.structs import (
    AttestationConveyancePreference,
    AuthenticatorSelectionCriteria,
    CredentialDeviceType,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from accounts.application.webauthn import AuthenticationCredential, VerifiedAuthentication, VerifiedRegistration, WebAuthn
from accounts.domain.models import MAX_CREDENTIAL_ID_BYTES

logger = getLogger(__name__)

# credentialPublicKeyに許される必須項目だけを保存し、秘密鍵成分などの混入を拒否する。
_PUBLIC_KEY_PARAMETERS = {
    COSEKTY.EC2: {COSEKey.KTY, COSEKey.ALG, COSEKey.CRV, COSEKey.X, COSEKey.Y},
    COSEKTY.OKP: {COSEKey.KTY, COSEKey.ALG, COSEKey.CRV, COSEKey.X},
    COSEKTY.RSA: {COSEKey.KTY, COSEKey.ALG, COSEKey.N, COSEKey.E},
    COSEKTY.ML_DSA: {COSEKey.KTY, COSEKey.ALG, COSEKey.PUB},
}


class PyWebAuthnAdapter(WebAuthn):
    def __init__(self, rp_id: str, origins: list[str], *, rp_name: str) -> None:
        self._rp_id = rp_id
        self._rp_name = rp_name
        self._origins = origins

    def authentication_options(self, challenge: bytes, timeout_ms: int) -> dict[str, object]:
        options = generate_authentication_options(
            rp_id=self._rp_id, challenge=challenge, timeout=timeout_ms, user_verification=UserVerificationRequirement.REQUIRED
        )
        return options_to_json_dict(options)

    def registration_options(self, challenge: bytes, timeout_ms: int, user_id: UUID, username: str) -> dict[str, object]:
        options = generate_registration_options(
            rp_id=self._rp_id,
            rp_name=self._rp_name,
            user_id=user_id.bytes,
            user_name=username,
            user_display_name=username,
            challenge=challenge,
            timeout=timeout_ms,
            attestation=AttestationConveyancePreference.NONE,
            authenticator_selection=AuthenticatorSelectionCriteria(
                resident_key=ResidentKeyRequirement.REQUIRED, user_verification=UserVerificationRequirement.REQUIRED
            ),
        )
        return options_to_json_dict(options)

    async def authentication_credential_id(self, response: str) -> bytes | None:
        return await to_thread(self._authentication_credential_id, response)

    @staticmethod
    def _authentication_credential_id(response: str) -> bytes | None:
        try:
            assertion = parse_authentication_credential_json(response)
        except Exception as error:
            logger.info('認証応答の解析に失敗しました。 exception_type=%s', type(error).__name__)
            # ライブラリの応答解析例外には受信内容が含まれ得る。
            return None
        if not 1 <= len(assertion.raw_id) <= MAX_CREDENTIAL_ID_BYTES or assertion.id != bytes_to_base64url(assertion.raw_id):
            logger.info('認証応答のcredential IDが不正です。')
            return None
        return assertion.raw_id

    async def verify_authentication(
        self, response: str, challenge: bytes, credential: AuthenticationCredential
    ) -> VerifiedAuthentication | None:
        return await to_thread(self._verify_authentication, response, challenge, credential)

    def _verify_authentication(
        self, response: str, challenge: bytes, credential: AuthenticationCredential
    ) -> VerifiedAuthentication | None:
        try:
            assertion = parse_authentication_credential_json(response)
            if assertion.raw_id != credential.credential_id or assertion.response.user_handle != credential.user_id.bytes:
                logger.info('認証応答のcredential IDまたはuser handleが一致しません。')
                return None
            if parse_client_data_json(assertion.response.client_data_json).cross_origin:
                logger.info('クロスオリジンの認証応答を拒否しました。')
                return None
            verified = verify_authentication_response(
                credential=assertion,
                expected_challenge=challenge,
                expected_rp_id=self._rp_id,
                expected_origin=self._origins,
                credential_public_key=credential.public_key,
                credential_current_sign_count=credential.sign_count,
                require_user_verification=True,
            )
        except Exception as error:
            logger.info('WebAuthn認証応答の検証に失敗しました。 exception_type=%s', type(error).__name__)
            return None

        backup_eligible = verified.credential_device_type == CredentialDeviceType.MULTI_DEVICE
        if credential.backup_eligible is not None and credential.backup_eligible != backup_eligible:
            logger.info('認証応答のbackup eligibilityが一致しません。')
            return None
        return VerifiedAuthentication(credential, verified.new_sign_count, backup_eligible, verified.credential_backed_up)

    async def verify_registration(self, response: str, challenge: bytes) -> VerifiedRegistration | None:
        return await to_thread(self._verify_registration, response, challenge)

    def _verify_registration(self, response: str, challenge: bytes) -> VerifiedRegistration | None:
        try:
            attestation = parse_registration_credential_json(response)
            if parse_client_data_json(attestation.response.client_data_json).cross_origin:
                logger.info('クロスオリジンの登録応答を拒否しました。')
                return None
            verified = verify_registration_response(
                credential=attestation,
                expected_challenge=challenge,
                expected_rp_id=self._rp_id,
                expected_origin=self._origins,
                require_user_presence=True,
                require_user_verification=True,
            )
            # 自己申告のIDを保存せず、公開鍵が認証時に使える形式か確かめる。
            if verified.credential_id != attestation.raw_id or not 1 <= len(verified.credential_id) <= MAX_CREDENTIAL_ID_BYTES:
                logger.info('登録応答のcredential IDが不正です。')
                return None
            public_key = decode_credential_public_key(verified.credential_public_key)
            if parse_cbor(verified.credential_public_key).keys() != _PUBLIC_KEY_PARAMETERS.get(public_key.kty):
                logger.info('登録応答のcredential公開鍵パラメーターが不正です。')
                return None
            decoded_public_key_to_cryptography(public_key)
        except Exception as error:
            logger.info('WebAuthn登録応答の検証に失敗しました。 exception_type=%s', type(error).__name__)
            return None

        transports = attestation.response.transports
        return VerifiedRegistration(
            credential_id=verified.credential_id,
            public_key=verified.credential_public_key,
            sign_count=verified.sign_count,
            aaguid=UUID(verified.aaguid),
            transports=tuple(transport.value for transport in transports) if transports is not None else None,
            backup_eligible=verified.credential_device_type == CredentialDeviceType.MULTI_DEVICE,
            backup_state=verified.credential_backed_up,
        )
