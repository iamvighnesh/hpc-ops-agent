import json
import time
from pathlib import Path
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from hpc_ops.api import create_app
from hpc_ops.auth import (
    AUDIENCE_ENV,
    CLIENT_ENV,
    ISSUER_ENV,
    KEY_REFRESH_SECONDS,
    REQUIRED_SCOPE_ENV,
    SCOPES_ENV,
    SEND_AUDIENCE_ENV,
    InvalidToken,
    KeysUnavailable,
    MissingScope,
    OidcConfig,
    TokenVerifier,
    User,
)
from hpc_ops.messages import AssistantMessage, Usage
from hpc_ops.model import FakeModel
from hpc_ops.run_record import RunSettings, user_id, user_key
from hpc_ops.runs import JsonlRunStore
from hpc_ops.service import AskConfig

TENANT = "11111111-1111-1111-1111-111111111111"
API_CLIENT = "22222222-2222-2222-2222-222222222222"
SPA_CLIENT = "33333333-3333-3333-3333-333333333333"


def entra_config() -> OidcConfig:
    """Microsoft Entra ID set up as docs/sign-in.md describes, read from the environment."""
    with pytest.MonkeyPatch.context() as env:
        env.setenv(ISSUER_ENV, f"https://login.microsoftonline.com/{TENANT}/v2.0")
        env.setenv(CLIENT_ENV, SPA_CLIENT)
        env.setenv(AUDIENCE_ENV, API_CLIENT)
        env.setenv(SCOPES_ENV, f"offline_access api://{API_CLIENT}/access_as_user")
        env.setenv(REQUIRED_SCOPE_ENV, "access_as_user")
        return OidcConfig.from_environment()


ENTRA = entra_config()
# An IdP like Keycloak or Auth0: its own issuer and audience, scopes in a "scope" claim.
GENERIC = OidcConfig(
    issuer="https://idp.example/realms/hpc",
    client_id="hpc-ops-web",
    audience="hpc-ops-api",
    scopes=("hpc-ops",),
    required_scope="hpc-ops",
)
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC_JWK = jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True)


def token(key: Any = KEY, algorithm: str = "RS256", **changes: Any) -> str:
    """A v2.0 access token as Entra issues one for this API, with any claim changed or removed."""
    now = int(time.time())
    claims: dict[str, Any] = {
        "aud": API_CLIENT,
        "iss": ENTRA.issuer,
        "tid": TENANT,
        "oid": "44444444-4444-4444-4444-444444444444",
        "sub": "per-app-subject",
        "name": "Ada Lovelace",
        "preferred_username": "ada@example.com",
        "scp": "access_as_user",
        "iat": now,
        "nbf": now,
        "exp": now + 3600,
        "ver": "2.0",
    }
    claims.update(changes)
    claims = {name: value for name, value in claims.items() if value is not None}
    return jwt.encode(claims, key, algorithm=algorithm, headers={"kid": "test"})


def generic_token(**changes: Any) -> str:
    """An access token as a Keycloak-style IdP issues one: no oid or scp, scope instead."""
    defaults: dict[str, Any] = {
        "aud": GENERIC.audience,
        "iss": GENERIC.issuer,
        "sub": "f1e2d3",
        "email": "grace@example.com",
        "preferred_username": None,
        "scope": "openid profile hpc-ops",
        "tid": None,
        "oid": None,
        "scp": None,
        "nbf": None,
    }
    return token(**{**defaults, **changes})


def local(config: OidcConfig) -> TokenVerifier:
    return TokenVerifier(config, signing_key=lambda _token: KEY.public_key())


VERIFIER = local(ENTRA)


def test_an_entra_issuer_is_named_microsoft() -> None:
    assert ENTRA.provider == "entra"
    assert ENTRA.display_name == "Microsoft"
    assert ENTRA.request_scope == (
        f"openid profile offline_access api://{API_CLIENT}/access_as_user"
    )
    assert GENERIC.provider == "oidc"
    assert GENERIC.display_name == "idp.example"


@pytest.mark.parametrize(
    "host",
    ["login.microsoftonline.com", "login.microsoftonline.us", "login.partner.microsoftonline.cn"],
    ids=["global", "us-government", "china"],
)
def test_entra_national_clouds_are_named_microsoft(host: str) -> None:
    config = OidcConfig(f"https://{host}/{TENANT}/v2.0", SPA_CLIENT, API_CLIENT)
    assert (config.provider, config.display_name) == ("entra", "Microsoft")


def _entra_env(monkeypatch: pytest.MonkeyPatch, scopes: str, audience: str = API_CLIENT) -> None:
    monkeypatch.setenv(ISSUER_ENV, ENTRA.issuer)
    monkeypatch.setenv(CLIENT_ENV, SPA_CLIENT)
    monkeypatch.setenv(AUDIENCE_ENV, audience)
    monkeypatch.setenv(SCOPES_ENV, scopes)
    monkeypatch.setenv(REQUIRED_SCOPE_ENV, "access_as_user")


@pytest.mark.parametrize(
    "scopes",
    ["offline_access", "offline_access api://other/read", "access_as_users"],
    ids=["no api scope", "another scope", "near miss"],
)
def test_entra_must_ask_for_the_required_scope(
    scopes: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _entra_env(monkeypatch, scopes)
    with pytest.raises(
        ValueError, match=r"never asks for it; add api://<API client id>/access_as_user"
    ):
        OidcConfig.from_environment()


def test_entra_warns_about_an_api_uri_audience(monkeypatch: pytest.MonkeyPatch) -> None:
    _entra_env(monkeypatch, f"api://{API_CLIENT}/access_as_user", audience=f"api://{API_CLIENT}")
    (warning,) = OidcConfig.from_environment().warnings()
    assert "bare client id" in warning
    assert ENTRA.warnings() == []


def test_other_idps_only_warn_when_the_required_scope_is_not_asked_for() -> None:
    # Keycloak can add a default client scope the sign-in never asked for.
    keycloak = OidcConfig(GENERIC.issuer, "web", "api", required_scope="hpc-ops")
    (warning,) = keycloak.warnings()
    assert "does not ask for the required scope hpc-ops" in warning
    assert GENERIC.warnings() == []


def test_a_valid_token_names_the_user() -> None:
    assert VERIFIER.verify(token()) == User(
        subject="44444444-4444-4444-4444-444444444444",
        name="Ada Lovelace",
        username="ada@example.com",
        issuer=ENTRA.issuer,
    )


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(token(OTHER_KEY), id="signed by another key"),
        pytest.param(token("a-shared-secret-of-32-bytes-long", "HS256"), id="symmetric"),
        pytest.param(token(aud="api://" + API_CLIENT), id="v1.0 audience"),
        pytest.param(token(aud=SPA_CLIENT), id="token for the web UI"),
        pytest.param(token(iss=f"https://sts.windows.net/{TENANT}/"), id="v1.0 issuer"),
        pytest.param(
            token(iss="https://login.microsoftonline.com/other-tenant/v2.0"), id="other tenant"
        ),
        pytest.param(token(exp=int(time.time()) - 120), id="expired"),
        pytest.param(token(sub=None), id="no subject"),
        pytest.param("not-a-jwt", id="malformed"),
    ],
)
def test_tokens_not_for_this_api_are_rejected(bad: str) -> None:
    with pytest.raises(InvalidToken):
        VERIFIER.verify(bad)


def test_a_token_without_the_scope_is_rejected() -> None:
    with pytest.raises(MissingScope):
        VERIFIER.verify(token(scp="User.Read"))


def test_none_algorithm_is_rejected() -> None:
    unsigned = jwt.encode(jwt.decode(token(), options={"verify_signature": False}), "", "none")
    with pytest.raises(InvalidToken):
        VERIFIER.verify(unsigned)


@pytest.mark.parametrize("scope", ["openid hpc-ops", ["openid", "hpc-ops"]], ids=["string", "list"])
def test_other_idps_put_scopes_in_a_scope_claim(scope: str | list[str]) -> None:
    user = local(GENERIC).verify(generic_token(scope=scope))
    assert user == User(
        subject="f1e2d3", name="Ada Lovelace", username="grace@example.com", issuer=GENERIC.issuer
    )
    with pytest.raises(MissingScope):
        local(GENERIC).verify(generic_token(scope="openid"))


def test_without_a_required_scope_any_token_for_the_audience_passes() -> None:
    open_scope = OidcConfig(issuer=GENERIC.issuer, client_id="web", audience=GENERIC.audience)
    assert local(open_scope).verify(generic_token(scope=None)).subject == "f1e2d3"


class FakeIdp:
    """Serves a discovery document and a key set, and records what was fetched."""

    def __init__(self, config: OidcConfig, **document: Any) -> None:
        self.fetched: list[str] = []
        self.document = {"issuer": config.issuer, "jwks_uri": "https://idp.example/keys"}
        self.document.update(document)

    def fetch(self, url: str) -> Any:
        self.fetched.append(url)
        return self.document

    def fetch_keys(self, client: jwt.PyJWKClient) -> dict[str, Any]:
        self.fetched.append(client.uri)
        return {"keys": [{**PUBLIC_JWK, "kid": "test", "use": "sig"}]}


def test_load_keys_reads_the_discovery_document_then_the_keys_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    idp = FakeIdp(ENTRA)
    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", lambda client: idp.fetch_keys(client))
    verifier = TokenVerifier(ENTRA, fetch=idp.fetch)

    assert verifier.load_keys() == 1
    expected = [
        f"https://login.microsoftonline.com/{TENANT}/v2.0/.well-known/openid-configuration",
        "https://idp.example/keys",
    ]
    assert idp.fetched == expected
    # The first request reuses the keys fetched at start.
    assert verifier.verify(token()).subject
    assert idp.fetched == expected


def test_verify_loads_the_keys_when_start_did_not(monkeypatch: pytest.MonkeyPatch) -> None:
    idp = FakeIdp(ENTRA)
    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", lambda client: idp.fetch_keys(client))

    assert TokenVerifier(ENTRA, fetch=idp.fetch).verify(token()).name == "Ada Lovelace"


@pytest.mark.parametrize(
    ("document", "message"),
    [
        pytest.param({"issuer": "https://evil.example/"}, "names issuer", id="other issuer"),
        pytest.param({"jwks_uri": None}, "has no jwks_uri", id="no key set"),
        pytest.param({"jwks_uri": "http://idp.example/keys"}, "https URL", id="plain http"),
    ],
)
def test_load_keys_rejects_a_bad_discovery_document(document: dict[str, Any], message: str) -> None:
    idp = FakeIdp(ENTRA, **document)
    with pytest.raises(KeysUnavailable, match=message):
        TokenVerifier(ENTRA, fetch=idp.fetch).load_keys()


def test_load_keys_says_when_the_idp_cannot_be_reached(monkeypatch: pytest.MonkeyPatch) -> None:
    def unreachable(_url: str) -> Any:
        raise OSError("connection refused")

    with pytest.raises(KeysUnavailable, match=r"cannot read .*: connection refused"):
        TokenVerifier(ENTRA, fetch=unreachable).load_keys()

    def no_keys(_client: jwt.PyJWKClient) -> dict[str, Any]:
        raise jwt.PyJWKClientConnectionError("timed out")

    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", no_keys)
    with pytest.raises(KeysUnavailable, match="keys: timed out"):
        TokenVerifier(ENTRA, fetch=FakeIdp(ENTRA).fetch).load_keys()


def test_a_reused_key_id_refetches_the_keys_at_most_once_a_minute(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    idp = FakeIdp(ENTRA)
    keys = [PUBLIC_JWK]
    fetches: list[int] = []

    def fetch_keys(_client: jwt.PyJWKClient) -> dict[str, Any]:
        fetches.append(1)
        return {"keys": [{**keys[0], "kid": "test", "use": "sig"}]}

    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", fetch_keys)
    now = [1000.0]
    verifier = TokenVerifier(ENTRA, fetch=idp.fetch, clock=lambda: now[0])
    verifier.load_keys()

    # The IdP restarts with a new key under the same key id.
    keys[0] = jwt.algorithms.RSAAlgorithm.to_jwk(OTHER_KEY.public_key(), as_dict=True)
    now[0] += KEY_REFRESH_SECONDS
    assert verifier.verify(token(OTHER_KEY)).subject
    assert len(fetches) == 2

    # A forged token right after gets no refetch, so it cannot make the API hammer the IdP.
    with pytest.raises(InvalidToken, match="Signature verification failed"):
        verifier.verify(token())
    assert len(fetches) == 2


def test_load_keys_has_nothing_to_fetch_with_a_local_key() -> None:
    assert VERIFIER.load_keys() == 0


def test_config_names_every_missing_environment_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ISSUER_ENV, "https://idp.example")
    monkeypatch.delenv(CLIENT_ENV, raising=False)
    monkeypatch.setenv(AUDIENCE_ENV, " ")
    with pytest.raises(ValueError, match=f"oidc needs {CLIENT_ENV}, {AUDIENCE_ENV}"):
        OidcConfig.from_environment()


def test_generic_config_reads_the_optional_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ISSUER_ENV, "https://tenant.auth0.example/")
    monkeypatch.setenv(CLIENT_ENV, "web")
    monkeypatch.setenv(AUDIENCE_ENV, "https://hpc-ops/api")
    monkeypatch.setenv(SCOPES_ENV, "offline_access  read:clusters")
    monkeypatch.setenv(REQUIRED_SCOPE_ENV, "read:clusters")
    monkeypatch.setenv(SEND_AUDIENCE_ENV, "true")

    config = OidcConfig.from_environment()
    assert config.request_scope == "openid profile offline_access read:clusters"
    assert config.required_scope == "read:clusters"
    assert config.send_audience
    assert config.display_name == "tenant.auth0.example"
    assert config.discovery_url == "https://tenant.auth0.example/.well-known/openid-configuration"


@pytest.mark.parametrize(
    ("issuer", "ok"),
    [
        ("https://idp.example", True),
        ("http://localhost:8080/realms/hpc", True),
        ("http://idp.example", False),
        ("idp.example", False),
    ],
)
def test_the_issuer_must_be_https_except_on_this_machine(
    issuer: str, ok: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(ISSUER_ENV, issuer)
    monkeypatch.setenv(CLIENT_ENV, "web")
    monkeypatch.setenv(AUDIENCE_ENV, "api")
    if ok:
        assert OidcConfig.from_environment().issuer == issuer
    else:
        with pytest.raises(ValueError, match="https URL"):
            OidcConfig.from_environment()


def _client(
    tmp_path: Path, auth: OidcConfig | None = ENTRA, verifier: TokenVerifier | None = VERIFIER
) -> TestClient:
    config = AskConfig(
        server=str(tmp_path / "unused"),
        server_args=(),
        settings=RunSettings(model="fake", effort="high", max_turns=10),
        store=None,
    )
    return TestClient(create_app(config, auth=auth, verifier=verifier if auth else None))


def test_with_auth_on_endpoints_need_a_valid_token(tmp_path: Path) -> None:
    client = _client(tmp_path)

    missing = client.get("/api/settings")
    assert missing.status_code == 401
    assert missing.headers["www-authenticate"] == "Bearer"
    for path in ("/api/fleet", "/api/clusters", "/api/runs"):
        assert client.get(path).status_code == 401
    assert client.post("/api/ask", json={"question": "Why?"}).status_code == 401

    def get(bearer: str) -> int:
        return client.get(
            "/api/settings", headers={"Authorization": f"Bearer {bearer}"}
        ).status_code

    assert get(token(OTHER_KEY)) == 401
    assert get(token(scp="User.Read")) == 403
    assert get(token()) == 200
    settings = client.get("/api/settings", headers={"Authorization": f"Bearer {token()}"})
    assert settings.json()["auth"] == "oidc"
    assert settings.json()["authIssuer"] == ENTRA.issuer


def test_without_the_idps_keys_requests_get_503(tmp_path: Path) -> None:
    def unreachable(_url: str) -> Any:
        raise OSError("connection refused")

    client = _client(tmp_path, verifier=TokenVerifier(ENTRA, fetch=unreachable))
    response = client.get("/api/settings", headers={"Authorization": f"Bearer {token()}"})
    assert response.status_code == 503


def test_with_auth_on_health_and_auth_config_stay_open(tmp_path: Path) -> None:
    client = _client(tmp_path)

    assert client.get("/api/health").status_code == 200
    assert client.get("/api/auth/config").json() == {
        "mode": "oidc",
        "provider": "entra",
        "providerName": "Microsoft",
        "issuer": ENTRA.issuer,
        "clientId": SPA_CLIENT,
        "scope": f"openid profile offline_access api://{API_CLIENT}/access_as_user",
    }


def test_auth_config_sends_the_audience_when_the_idp_needs_it(tmp_path: Path) -> None:
    auth0 = OidcConfig(
        issuer="https://tenant.auth0.example/",
        client_id="web",
        audience="https://hpc-ops/api",
        send_audience=True,
        provider_name="Auth0",
    )
    config = _client(tmp_path, auth=auth0, verifier=local(auth0)).get("/api/auth/config").json()
    assert config["audience"] == "https://hpc-ops/api"
    assert config["providerName"] == "Auth0"
    assert config["provider"] == "oidc"


def test_with_auth_off_nothing_needs_a_token(tmp_path: Path) -> None:
    client = _client(tmp_path, auth=None)

    assert client.get("/api/auth/config").json() == {"mode": "off"}
    settings = client.get("/api/settings").json()
    assert settings["auth"] == "off"
    assert settings["authIssuer"] is None


def test_with_auth_on_runs_record_who_asked_without_their_ids(
    server_binary: Path, tmp_path: Path
) -> None:
    record = tmp_path / "runs" / "runs.jsonl"
    config = AskConfig(
        server=str(server_binary),
        server_args=("-backend", "fake", "-scenario", "default"),
        settings=RunSettings(model="fake", effort="high", max_turns=10),
        store=JsonlRunStore(record),
        user_key_file=tmp_path / "runs" / ".user-key",
    )
    reply = [AssistantMessage("Out of scope.", usage=Usage(10, 5))]
    app = create_app(config, auth=ENTRA, verifier=VERIFIER, model_factory=lambda: FakeModel(reply))
    client = TestClient(app)
    ada = {"Authorization": f"Bearer {token()}"}
    grace = {"Authorization": f"Bearer {token(oid='55555555-5555-5555-5555-555555555555')}"}

    client.post("/api/ask", json={"question": "What is 1+1?"}, headers=ada)

    [line] = record.read_text(encoding="utf-8").splitlines()
    assert '"userId"' in line
    assert "44444444" not in line and "Ada" not in line and "ada@" not in line
    run_id = json.loads(line)["runId"]
    expected = user_id(
        user_key(tmp_path / "runs" / ".user-key"),
        ENTRA.issuer,
        "44444444-4444-4444-4444-444444444444",
    )
    assert json.loads(line)["userId"] == expected

    mine = client.get(f"/api/runs/{run_id}", headers=ada).json()
    assert mine["askedBy"] == "you"
    assert "userId" not in mine
    assert client.get(f"/api/runs/{run_id}", headers=grace).json()["askedBy"] == "other"


def test_signed_in_users_list_and_erase_only_their_own_runs(
    server_binary: Path, tmp_path: Path
) -> None:
    record = tmp_path / "runs" / "runs.jsonl"
    config = AskConfig(
        server=str(server_binary),
        server_args=("-backend", "fake", "-scenario", "default"),
        settings=RunSettings(model="fake", effort="high", max_turns=10),
        store=JsonlRunStore(record),
        user_key_file=tmp_path / "runs" / ".user-key",
    )
    replies = [AssistantMessage("Out of scope.", usage=Usage(10, 5)) for _ in range(3)]
    app = create_app(
        config, auth=ENTRA, verifier=VERIFIER, model_factory=lambda: FakeModel([replies.pop()])
    )
    client = TestClient(app)
    ada = {"Authorization": f"Bearer {token()}"}
    grace = {"Authorization": f"Bearer {token(oid='55555555-5555-5555-5555-555555555555')}"}
    for question, who in (("ada 1", ada), ("grace 1", grace), ("ada 2", ada)):
        client.post("/api/ask", json={"question": question}, headers=who)

    def questions(path: str, who: dict[str, str]) -> list[str]:
        return [r["question"] for r in client.get(path, headers=who).json()["runs"]]

    assert questions("/api/runs", ada) == ["ada 2", "grace 1", "ada 1"]
    assert questions("/api/runs?mine=true", ada) == ["ada 2", "ada 1"]
    assert questions("/api/runs?mine=true&q=1", grace) == ["grace 1"]

    counted = client.delete("/api/runs/mine?dryRun=true", headers=ada)
    assert counted.json() == {"erased": 0, "matching": 2}
    unconfirmed = client.delete("/api/runs/mine", headers=ada)
    assert unconfirmed.status_code == 400
    assert "confirm=erase" in unconfirmed.json()["detail"]
    assert questions("/api/runs", ada) == ["ada 2", "grace 1", "ada 1"]

    assert client.delete("/api/runs/mine?confirm=erase", headers=ada).json() == {
        "erased": 2,
        "matching": 0,
    }
    assert questions("/api/runs", grace) == ["grace 1"]
    assert questions("/api/runs?mine=true", ada) == []
