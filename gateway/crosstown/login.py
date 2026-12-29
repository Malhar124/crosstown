"""Login with Google: OpenID Connect, the code flow with PKCE.

https://developers.google.com/identity/openid-connect/openid-connect
"""

import base64
import hashlib
import hmac
import secrets
import time
from typing import Literal

import httpx
from pydantic import BaseModel, Field

AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
EXCHANGE = "https://oauth2.googleapis.com/token"
MAX_AGE = 600  # seconds from the start of a login to the reply


class LoginError(Exception):
    """The text is for the log. It has no personal data and no secret."""


class Identity(BaseModel):
    iss: Literal["https://accounts.google.com", "accounts.google.com"]
    aud: str
    nonce: str
    exp: float
    sub: str = Field(min_length=1, max_length=255)  # the account number: an email can change
    email: str = Field(min_length=1, max_length=320)


def derive(name: str, cookie: str) -> str:
    return hmac.new(cookie.encode(), name.encode(), hashlib.sha256).hexdigest()


def same(one: str, two: str) -> bool:
    return hmac.compare_digest(one.encode(), two.encode())


def base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class Google:
    def __init__(
        self, client_id: str, secret: str, site: str, transport: httpx.AsyncBaseTransport | None = None
    ):
        self.client_id = client_id
        self.secret = secret
        self.callback = f"{site}/api/login/callback"
        self.transport = transport

    def start(self) -> tuple[str, str]:
        """The address at Google, and a cookie for this browser. State, nonce, and PKCE value come from the
        cookie, so the gateway stores nothing, and only this browser can complete the login."""
        cookie = f"{int(time.time())}.{secrets.token_urlsafe(32)}"
        challenge = hashlib.sha256(derive("verifier", cookie).encode()).digest()
        query = {
            "client_id": self.client_id,
            "redirect_uri": self.callback,
            "response_type": "code",
            "scope": "openid email",
            "state": derive("state", cookie),
            "nonce": derive("nonce", cookie),
            "code_challenge": base64url(challenge),
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
        return str(httpx.URL(AUTHORIZE, params=query)), cookie

    async def finish(self, cookie: str, state: str, code: str) -> Identity:
        """Google accepts each code one time.
        shortcut: no limit for the number of logins. Add one if somebody uses it to send many calls to Google."""
        if not cookie or not same(derive("state", cookie), state):
            raise LoginError("this browser did not start this login")
        try:
            age = time.time() - int(cookie.split(".")[0])
        except ValueError:
            raise LoginError("the cookie is not correct") from None
        if not 0 <= age <= MAX_AGE:
            raise LoginError("the reply is too old")
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": derive("verifier", cookie),
            "redirect_uri": self.callback,
            "client_id": self.client_id,
            "client_secret": self.secret,
        }
        try:
            async with httpx.AsyncClient(timeout=10, transport=self.transport) as client:
                response = (await client.post(EXCHANGE, data=form)).raise_for_status()
            # The token comes directly from Google over HTTPS, so its signature needs no check.
            claims = response.json()["id_token"].split(".")[1]
            person = Identity.model_validate_json(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))
        except (httpx.HTTPError, ValueError, LookupError, TypeError, AttributeError) as error:
            raise LoginError(f"no identity from Google: {type(error).__name__}") from None
        if person.aud != self.client_id or not same(person.nonce, derive("nonce", cookie)):
            raise LoginError("the identity is for a different login")
        if person.exp <= time.time():
            raise LoginError("the identity is too old")
        return person
