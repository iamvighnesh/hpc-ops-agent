import time
from pathlib import Path
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from hpc_ops.api import create_app
from hpc_ops.auth import (
    API_CLIENT_ENV,
    SPA_CLIENT_ENV,
    TENANT_ENV,
    EntraConfig,
    InvalidToken,
    KeysUnavailable,
    MissingScope,
    TokenVerifier,
    User,
)
from hpc_ops.run_record import RunSettings
from hpc_ops.service import AskConfig

CONFIG = EntraConfig(
    tenant_id="11111111-1111-1111-1111-111111111111",
    api_client_id="22222222-2222-2222-2222-222222222222",
    spa_client_id="33333333-3333-3333-3333-333333333333",
)
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def token(key: Any = KEY, **changes: Any) -> str:
    """A v2.0 access token as Entra issues one for this API, with any claim changed or removed."""
    now = int(time.time())
    claims: dict[str, Any] = {
        "aud": CONFIG.api_client_id,
        "iss": CONFIG.issuer,
        "tid": CONFIG.tenant_id,
        "oid": "44444444-4444-4444-4444-444444444444",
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
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "test"})


VERIFIER = TokenVerifier(CONFIG, signing_key=lambda _token: KEY.public_key())


def test_a_valid_token_names_the_user() -> None:
    assert VERIFIER.verify(token()) == User(
        object_id="44444444-4444-4444-4444-444444444444",
        name="Ada Lovelace",
        username="ada@example.com",
    )


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(token(OTHER_KEY), id="signed by another key"),
        pytest.param(token(aud="api://" + CONFIG.api_client_id), id="v1.0 audience"),
        pytest.param(token(aud=CONFIG.spa_client_id), id="token for the web UI"),
        pytest.param(token(iss="https://sts.windows.net/x/"), id="v1.0 issuer"),
        pytest.param(token(tid="55555555-5555-5555-5555-555555555555"), id="other tenant"),
        pytest.param(token(exp=int(time.time()) - 120), id="expired"),
        pytest.param(token(oid=None), id="no object id"),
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


def test_load_keys_fetches_the_tenants_signing_keys_once(monkeypatch: pytest.MonkeyPatch) -> None:
    public = jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True)
    fetched: list[str] = []

    def fetch_data(client: jwt.PyJWKClient) -> dict[str, Any]:
        fetched.append(client.uri)
        return {"keys": [{**public, "kid": "test", "use": "sig"}]}

    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", fetch_data)
    verifier = TokenVerifier(CONFIG)

    assert verifier.load_keys() == 1
    assert fetched == [CONFIG.jwks_uri]
    # The first request reuses the keys fetched at start.
    assert verifier.verify(token()).object_id
    assert fetched == [CONFIG.jwks_uri]


def test_load_keys_says_when_the_keys_cannot_be_fetched(monkeypatch: pytest.MonkeyPatch) -> None:
    def fetch_data(_client: jwt.PyJWKClient) -> dict[str, Any]:
        raise jwt.PyJWKClientConnectionError("connection refused")

    monkeypatch.setattr(jwt.PyJWKClient, "fetch_data", fetch_data)

    with pytest.raises(KeysUnavailable, match="keys: connection refused"):
        TokenVerifier(CONFIG).load_keys()


def test_load_keys_has_nothing_to_fetch_with_a_local_key() -> None:
    assert VERIFIER.load_keys() == 0


def test_config_names_every_missing_environment_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(TENANT_ENV, CONFIG.tenant_id)
    monkeypatch.delenv(API_CLIENT_ENV, raising=False)
    monkeypatch.setenv(SPA_CLIENT_ENV, " ")
    with pytest.raises(ValueError, match=f"{API_CLIENT_ENV}, {SPA_CLIENT_ENV}"):
        EntraConfig.from_environment()


def _client(tmp_path: Path, auth: EntraConfig | None = CONFIG) -> TestClient:
    config = AskConfig(
        server=str(tmp_path / "unused"),
        server_args=(),
        settings=RunSettings(model="fake", effort="high", max_turns=10),
        record=None,
    )
    return TestClient(create_app(config, auth=auth, verifier=VERIFIER if auth else None))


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


def test_with_auth_on_health_and_auth_config_stay_open(tmp_path: Path) -> None:
    client = _client(tmp_path)

    assert client.get("/api/health").status_code == 200
    assert client.get("/api/auth/config").json() == {
        "mode": "entra",
        "tenantId": CONFIG.tenant_id,
        "clientId": CONFIG.spa_client_id,
        "scope": f"api://{CONFIG.api_client_id}/access_as_user",
    }


def test_with_auth_off_nothing_needs_a_token(tmp_path: Path) -> None:
    client = _client(tmp_path, auth=None)

    assert client.get("/api/auth/config").json() == {"mode": "off"}
    assert client.get("/api/settings").json()["auth"] == "off"
