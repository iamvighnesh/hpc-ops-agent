"""Sign-in with any OpenID Connect identity provider (IdP) for the HTTP API.

Sign-in is on when `hpc-ops serve` finds its settings (see config_for). With it on,
every /api endpoint except /api/health and /api/auth/config needs an access token
from the configured IdP: a JWT signed with one of the IdP's published keys, from its
issuer, for this API's audience, and, when one is configured, carrying a required
scope. The web UI gets the token with the authorization code flow and PKCE, so no
client secret is involved.

The IdP comes from HPC_OPS_OIDC_* variables, the same for every IdP, Microsoft Entra
ID included. The API finds the IdP's signing keys through its discovery document,
{issuer}/.well-known/openid-configuration.

The IdP must issue access tokens as JWTs for this API. Entra ID, Okta, Auth0 (with
an API audience), Keycloak and most others do; Google issues opaque access tokens,
which an API cannot check by itself, so it is not supported.
"""

import json
import os
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import jwt

ISSUER_ENV = "HPC_OPS_OIDC_ISSUER"
CLIENT_ENV = "HPC_OPS_OIDC_CLIENT_ID"
AUDIENCE_ENV = "HPC_OPS_OIDC_AUDIENCE"
SCOPES_ENV = "HPC_OPS_OIDC_SCOPES"
REQUIRED_SCOPE_ENV = "HPC_OPS_OIDC_REQUIRED_SCOPE"
SEND_AUDIENCE_ENV = "HPC_OPS_OIDC_SEND_AUDIENCE"
PROVIDER_NAME_ENV = "HPC_OPS_OIDC_PROVIDER_NAME"

OIDC_VARIABLES = (
    ISSUER_ENV,
    CLIENT_ENV,
    AUDIENCE_ENV,
    SCOPES_ENV,
    REQUIRED_SCOPE_ENV,
    SEND_AUDIENCE_ENV,
    PROVIDER_NAME_ENV,
)

# Addresses that only this machine can reach. serve refuses any other with sign-in off.
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

# Microsoft Entra ID's sign-in hosts, global and national clouds (US Government, China
# operated by 21Vianet): its issuers look like https://<host>/<tenant>/v2.0.
ENTRA_HOSTS = frozenset(
    {"login.microsoftonline.com", "login.microsoftonline.us", "login.partner.microsoftonline.cn"}
)

# The variables of the --auth entra preset that PR 58 removed; serve stops if one is set.
RETIRED_PREFIX = "HPC_OPS_ENTRA_"

# The least time between two forced refetches of the IdP's keys, in seconds.
KEY_REFRESH_SECONDS = 60

# Clock skew allowed on exp and nbf, in seconds.
LEEWAY_SECONDS = 60

# Asymmetric algorithms only: a symmetric (HS*) or unsigned token is never accepted.
ALGORITHMS = ["RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512"]

# The scopes every sign-in asks for, before the API's own.
OIDC_SCOPES = ("openid", "profile")


def _required(values: dict[str, str], names: tuple[str, ...], flag: str) -> None:
    missing = [name for name in names if not values[name]]
    if missing:
        raise ValueError(f"--auth {flag} needs {', '.join(missing)}")


def _env(*names: str) -> dict[str, str]:
    return {name: os.environ.get(name, "").strip() for name in names}


@dataclass(frozen=True, slots=True)
class OidcConfig:
    """The IdP, the web UI's client registration, and what the API accepts."""

    issuer: str
    client_id: str
    audience: str
    # Scopes the web UI asks for on top of openid and profile, such as the API's scope.
    scopes: tuple[str, ...] = ()
    # A scope the token must carry in its scp or scope claim; empty checks none.
    required_scope: str = ""
    # Send audience=<audience> on the sign-in request, as Auth0 needs.
    send_audience: bool = False
    provider_name: str = ""

    @property
    def discovery_url(self) -> str:
        return f"{self.issuer.rstrip('/')}/.well-known/openid-configuration"

    @property
    def provider(self) -> str:
        """The kind of IdP: entra for a Microsoft Entra ID issuer (Microsoft's logo), else oidc."""
        return "entra" if urlsplit(self.issuer).hostname in ENTRA_HOSTS else "oidc"

    @property
    def display_name(self) -> str:
        """What the sign-in button names: the configured name, or one from the issuer."""
        if self.provider_name:
            return self.provider_name
        if self.provider == "entra":
            return "Microsoft"
        return urlsplit(self.issuer).hostname or self.issuer

    @property
    def request_scope(self) -> str:
        """The scope string the web UI sends to the IdP."""
        return " ".join((*OIDC_SCOPES, *self.scopes))

    def _asks_for_required_scope(self) -> bool:
        """Whether the scopes the UI asks for include the required one, bare or as a URI."""
        required = self.required_scope
        return any(scope == required or scope.endswith(f"/{required}") for scope in self.scopes)

    def check(self) -> None:
        """Raise ValueError for settings no sign-in can work with.

        Entra ID puts an API's scope in a token only when the sign-in asks for it, as
        api://<api client id>/<scope>, so a required scope missing from the scopes
        could never pass.
        """
        if self.provider == "entra" and self.required_scope and not self._asks_for_required_scope():
            raise ValueError(
                f"tokens must carry the {self.required_scope} scope, but {SCOPES_ENV} never "
                f"asks for it; add api://<API client id>/{self.required_scope}"
            )

    def warnings(self) -> list[str]:
        """Settings that look wrong but can work with some IdPs; serve prints them."""
        found = []
        if self.required_scope and not self._asks_for_required_scope():
            # Keycloak, for one, adds default client scopes without being asked.
            found.append(
                f"{SCOPES_ENV} does not ask for the required scope {self.required_scope}; "
                "sign-in works only if the IdP adds it by itself"
            )
        if self.provider == "entra" and self.audience.startswith("api://"):
            found.append(
                f"{AUDIENCE_ENV} starts with api://, but Entra ID v2.0 tokens carry the API's "
                "bare client id as their audience"
            )
        return found

    @classmethod
    def from_environment(cls) -> "OidcConfig":
        """Read the IdP from HPC_OPS_OIDC_* variables; raise ValueError naming any missing."""
        values = _env(
            ISSUER_ENV,
            CLIENT_ENV,
            AUDIENCE_ENV,
            SCOPES_ENV,
            REQUIRED_SCOPE_ENV,
            SEND_AUDIENCE_ENV,
            PROVIDER_NAME_ENV,
        )
        _required(values, (ISSUER_ENV, CLIENT_ENV, AUDIENCE_ENV), "oidc")
        _check_url(values[ISSUER_ENV], ISSUER_ENV)
        config = cls(
            issuer=values[ISSUER_ENV],
            client_id=values[CLIENT_ENV],
            audience=values[AUDIENCE_ENV],
            scopes=tuple(values[SCOPES_ENV].split()),
            required_scope=values[REQUIRED_SCOPE_ENV],
            send_audience=values[SEND_AUDIENCE_ENV].lower() in ("1", "true", "yes"),
            provider_name=values[PROVIDER_NAME_ENV],
        )
        config.check()
        return config


def config_for(mode: str) -> OidcConfig | None:
    """The sign-in settings for serve's --auth mode; raise ValueError naming what is missing.

    auto turns sign-in on whenever the issuer, client id or audience is set, and leaves
    it off when none is.
    """
    if mode == "off":
        return None
    retired = sorted(name for name in os.environ if name.startswith(RETIRED_PREFIX))
    if retired:
        raise ValueError(
            f"{', '.join(retired)} is no longer read; set the HPC_OPS_OIDC_* settings "
            "instead (docs/sign-in.md)"
        )
    if mode == "oidc" or any(_env(ISSUER_ENV, CLIENT_ENV, AUDIENCE_ENV).values()):
        return OidcConfig.from_environment()
    return None


def _check_url(url: str, name: str) -> None:
    """Allow https, and plain http only for an IdP on this machine (local testing)."""
    parts = urlsplit(url)
    local = parts.hostname in ("localhost", "127.0.0.1", "::1")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise ValueError(f"{name} must be an https URL (http only for localhost): {url!r}")


@dataclass(frozen=True, slots=True)
class User:
    """The signed-in person, from the token's claims."""

    subject: str
    name: str | None
    username: str | None
    # The token's iss: subjects are unique only within one issuer.
    issuer: str


class InvalidToken(Exception):
    """The token is missing, malformed, expired, or not for this API (401)."""


class MissingScope(Exception):
    """The token is valid but does not carry the required scope (403)."""


class KeysUnavailable(Exception):
    """The IdP's discovery document or signing keys could not be fetched."""


# Returns the public key that signed a token; tests pass one that skips the network.
SigningKey = Callable[[str], Any]
# Fetches a URL and returns its JSON; tests pass one that serves a fake IdP.
FetchJson = Callable[[str], Any]


def fetch_json(url: str, timeout: float = 10.0) -> Any:
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.load(response)


def _scopes(claims: dict[str, Any]) -> set[str]:
    """Scopes from scp (Entra, Okta) or scope (Auth0, Keycloak), as a string or a list."""
    found: set[str] = set()
    for name in ("scp", "scope"):
        value = claims.get(name)
        if isinstance(value, str):
            found.update(value.split())
        elif isinstance(value, list):
            found.update(str(item) for item in value)
    return found


class TokenVerifier:
    """Checks access tokens from the configured IdP."""

    def __init__(
        self,
        config: OidcConfig,
        signing_key: SigningKey | None = None,
        fetch: FetchJson = fetch_json,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config
        self._fetch = fetch
        self._clock = clock
        self._local = signing_key is not None
        self._signing_key = signing_key
        self._client: jwt.PyJWKClient | None = None
        self._last_refresh: float | None = None
        self._refresh_lock = threading.Lock()

    def load_keys(self) -> int:
        """Read the IdP's discovery document, fetch its signing keys, and count them.

        `serve` calls this before it listens, so a wrong issuer or no route to the IdP
        stops the server at start instead of failing every request. A verifier built
        with a local signing key has nothing to fetch and returns 0.
        """
        if self._local:
            return 0
        url = self._config.discovery_url
        try:
            document = self._fetch(url)
        except (OSError, ValueError) as err:
            raise KeysUnavailable(f"cannot read {url}: {err}") from err
        if not isinstance(document, dict):
            raise KeysUnavailable(f"{url} is not a discovery document")
        # OpenID Connect Discovery: the document's issuer must equal the one configured.
        if document.get("issuer") != self._config.issuer:
            raise KeysUnavailable(
                f"{url} names issuer {document.get('issuer')!r}, expected {self._config.issuer!r}"
            )
        jwks_uri = document.get("jwks_uri")
        if not isinstance(jwks_uri, str):
            raise KeysUnavailable(f"{url} has no jwks_uri")
        try:
            _check_url(jwks_uri, "jwks_uri")
        except ValueError as err:
            raise KeysUnavailable(str(err)) from err
        # PyJWKClient keeps the key set for 5 minutes and refetches early when a token
        # names a key id it does not have. Its per-key cache never expires, so it stays off.
        client = jwt.PyJWKClient(jwks_uri)
        try:
            count = len(client.get_signing_keys())
        except jwt.PyJWKClientError as err:
            raise KeysUnavailable(f"cannot fetch signing keys from {jwks_uri}: {err}") from err
        self._client = client
        self._last_refresh = self._clock()
        self._signing_key = lambda token: client.get_signing_key_from_jwt(token).key
        return count

    def _refresh_keys(self) -> bool:
        """Refetch the IdP's keys, at most once a minute; return whether it did.

        A key id the IdP reused for a new key (a restarted test IdP, say) fails the
        signature check against the kept key set. The limit stops forged tokens from
        making the API fetch the keys on every request.
        """
        if self._client is None:
            return False
        with self._refresh_lock:
            now = self._clock()
            if self._last_refresh is not None and now - self._last_refresh < KEY_REFRESH_SECONDS:
                return False
            self._last_refresh = now
            try:
                self._client.get_signing_keys(refresh=True)
            except jwt.PyJWKClientError:
                return False
            return True

    def _decode(self, token: str) -> dict[str, Any]:
        assert self._signing_key is not None
        claims: dict[str, Any] = jwt.decode(
            token,
            self._signing_key(token),
            algorithms=ALGORITHMS,
            audience=self._config.audience,
            issuer=self._config.issuer,
            leeway=LEEWAY_SECONDS,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
        return claims

    def verify(self, token: str) -> User:
        """Return the user a valid token belongs to; raise InvalidToken or MissingScope.

        Raises KeysUnavailable when the keys were never loaded and still cannot be.
        """
        if self._signing_key is None:
            self.load_keys()
        try:
            try:
                claims = self._decode(token)
            except jwt.InvalidSignatureError:
                if not self._refresh_keys():
                    raise
                claims = self._decode(token)
        except jwt.PyJWTError as err:
            raise InvalidToken(str(err)) from err
        required = self._config.required_scope
        if required and required not in _scopes(claims):
            raise MissingScope(f"token lacks the {required} scope")
        return User(
            # Entra's oid is the same for a person across apps; sub is per app there.
            subject=str(claims.get("oid") or claims["sub"]),
            name=claims.get("name"),
            username=claims.get("preferred_username") or claims.get("email"),
            issuer=str(claims["iss"]),
        )
