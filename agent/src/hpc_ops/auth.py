"""Microsoft Entra ID sign-in for the HTTP API.

Auth is off unless `hpc-ops serve --auth entra` is given. With it on, every /api
endpoint except /api/health and /api/auth/config needs an Entra access token for
this API: a v2.0 token from the configured tenant, with this API's client id as
its audience and the access_as_user scope. The web UI gets the token with MSAL.

No client secret is involved: the browser signs in with the authorization code
flow and PKCE, and the API only checks token signatures against the tenant's
published keys.
"""

import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import jwt

TENANT_ENV = "HPC_OPS_ENTRA_TENANT_ID"
API_CLIENT_ENV = "HPC_OPS_ENTRA_API_CLIENT_ID"
SPA_CLIENT_ENV = "HPC_OPS_ENTRA_SPA_CLIENT_ID"

# The delegated scope the API exposes; the web UI asks for api://<api client id>/<SCOPE>.
SCOPE = "access_as_user"

# Clock skew allowed on exp and nbf, in seconds.
LEEWAY_SECONDS = 60

AUTHORITY = "https://login.microsoftonline.com"


@dataclass(frozen=True, slots=True)
class EntraConfig:
    """The tenant and the two app registrations: the API and the web UI (SPA)."""

    tenant_id: str
    api_client_id: str
    spa_client_id: str

    @property
    def issuer(self) -> str:
        return f"{AUTHORITY}/{self.tenant_id}/v2.0"

    @property
    def jwks_uri(self) -> str:
        return f"{AUTHORITY}/{self.tenant_id}/discovery/v2.0/keys"

    @property
    def api_scope(self) -> str:
        """The full scope the web UI requests; needs the App ID URI api://<api client id>."""
        return f"api://{self.api_client_id}/{SCOPE}"

    @classmethod
    def from_environment(cls) -> "EntraConfig":
        """Read the three ids from the environment; raise ValueError naming any missing."""
        names = (TENANT_ENV, API_CLIENT_ENV, SPA_CLIENT_ENV)
        values = {name: os.environ.get(name, "").strip() for name in names}
        missing = [name for name, value in values.items() if not value]
        if missing:
            raise ValueError(f"--auth entra needs {', '.join(missing)}")
        return cls(values[TENANT_ENV], values[API_CLIENT_ENV], values[SPA_CLIENT_ENV])


@dataclass(frozen=True, slots=True)
class User:
    """The signed-in person, from the token's claims."""

    object_id: str
    name: str | None
    username: str | None


class InvalidToken(Exception):
    """The token is missing, malformed, expired, or not for this API (401)."""


class MissingScope(Exception):
    """The token is valid but does not carry access_as_user (403)."""


class KeysUnavailable(Exception):
    """The tenant's signing keys could not be fetched, so no token can be checked."""


# Returns the public key that signed a token; tests pass one that skips the network.
SigningKey = Callable[[str], Any]


class TokenVerifier:
    """Checks Entra access tokens for this API."""

    def __init__(self, config: EntraConfig, signing_key: SigningKey | None = None) -> None:
        self._config = config
        self._client: jwt.PyJWKClient | None = None
        if signing_key is None:
            # PyJWKClient caches the tenant's keys and refetches when a token names a new key id.
            client = jwt.PyJWKClient(config.jwks_uri, cache_keys=True)
            self._client = client
            signing_key = lambda token: client.get_signing_key_from_jwt(token).key  # noqa: E731
        self._signing_key = signing_key

    def load_keys(self) -> int:
        """Fetch the tenant's signing keys now and return how many there are.

        `serve --auth entra` calls this before it listens, so a wrong tenant id or no
        route to Entra ID stops the server at start instead of failing every request.
        A verifier built with a local signing key has nothing to fetch and returns 0.
        """
        if self._client is None:
            return 0
        try:
            return len(self._client.get_signing_keys())
        except jwt.PyJWKClientError as err:
            raise KeysUnavailable(
                f"cannot fetch signing keys from {self._config.jwks_uri}: {err}"
            ) from err

    def verify(self, token: str) -> User:
        """Return the user a valid token belongs to; raise InvalidToken or MissingScope."""
        try:
            claims = jwt.decode(
                token,
                self._signing_key(token),
                algorithms=["RS256"],
                audience=self._config.api_client_id,
                issuer=self._config.issuer,
                leeway=LEEWAY_SECONDS,
                options={"require": ["exp", "nbf", "iat", "aud", "iss", "oid"]},
            )
        except jwt.PyJWTError as err:
            raise InvalidToken(str(err)) from err
        if claims.get("tid") != self._config.tenant_id:
            raise InvalidToken("token is from another tenant")
        if SCOPE not in str(claims.get("scp", "")).split():
            raise MissingScope(f"token lacks the {SCOPE} scope")
        return User(
            object_id=str(claims["oid"]),
            name=claims.get("name"),
            username=claims.get("preferred_username"),
        )
