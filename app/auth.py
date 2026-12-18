import base64
import hashlib
import secrets
from urllib.parse import urlencode

import httpx
import jwt

from .config import Settings


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


class OIDC:
    def __init__(self, settings: Settings):
        self.settings = settings

    def authorize_url(self, state: str, nonce: str, verifier: str):
        query = urlencode({
            "client_id": self.settings.client_id, "response_type": "code",
            "scope": "openid profile email", "redirect_uri": self.settings.callback_url,
            "state": state, "nonce": nonce, "code_challenge": pkce_challenge(verifier),
            "code_challenge_method": "S256",
        })
        return f"{self.settings.issuer}/protocol/openid-connect/auth?{query}"

    async def exchange(self, code: str, verifier: str):
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                f"{self.settings.internal_issuer}/protocol/openid-connect/token",
                data={"grant_type": "authorization_code", "client_id": self.settings.client_id,
                      "client_secret": self.settings.client_secret, "code": code,
                      "redirect_uri": self.settings.callback_url, "code_verifier": verifier},
            )
            response.raise_for_status()
            token = response.json()["id_token"]
            response = await client.get(f"{self.settings.internal_issuer}/protocol/openid-connect/certs")
            response.raise_for_status()
            claims = self.validate(token, response.json())
            return token, claims

    def validate(self, token: str, jwks: dict):
        # Nunca se acepta el algoritmo o una URL de claves propuesta por el token.
        header = jwt.get_unverified_header(token)
        key_data = next((key for key in jwks["keys"] if key.get("kid") == header.get("kid")), None)
        if key_data is None:
            raise ValueError("Clave de firma desconocida")
        key = jwt.PyJWK.from_dict(key_data, algorithm="RS256")
        return jwt.decode(
            token, key.key, algorithms=["RS256"], audience=self.settings.client_id,
            issuer=self.settings.issuer,
            options={"require": ["exp", "iat", "iss", "aud", "sub", "nonce"]},
        )

    def logout_url(self, id_token: str):
        return f"{self.settings.issuer}/protocol/openid-connect/logout?" + urlencode({
            "id_token_hint": id_token, "post_logout_redirect_uri": self.settings.app_url + "/",
        })


def new_token():
    return secrets.token_urlsafe(32)
