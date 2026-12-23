from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hpc_ops.api import create_app
from hpc_ops.auth import OidcConfig, TokenVerifier
from hpc_ops.cli import main
from hpc_ops.run_record import RunSettings
from hpc_ops.service import AskConfig


@pytest.fixture
def web_dir(tmp_path: Path) -> Path:
    """A folder shaped like web/dist."""
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<title>HPCOps</title>", encoding="utf-8")
    (dist / "redirect.html").write_text("<title>Signing in</title>", encoding="utf-8")
    (dist / "assets" / "main-abc123.js").write_text("export {}", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("outside", encoding="utf-8")
    return dist


def _config() -> AskConfig:
    settings = RunSettings(model="fake", effort="high", max_turns=10)
    return AskConfig(server="unused", server_args=(), settings=settings, store=None)


def test_the_ui_and_the_api_share_one_origin(web_dir: Path) -> None:
    client = TestClient(create_app(_config(), web_dir=web_dir))

    assert "HPCOps" in client.get("/").text
    assert "Signing in" in client.get("/redirect.html").text
    assert client.get("/api/health").json()["status"] == "ok"


def test_pages_are_revalidated_and_hashed_files_are_cached(web_dir: Path) -> None:
    client = TestClient(create_app(_config(), web_dir=web_dir))

    page = client.get("/")
    script = client.get("/assets/main-abc123.js")

    assert page.headers["cache-control"] == "no-cache"
    assert page.headers["content-security-policy"] == "frame-ancestors 'self'"
    assert page.headers["x-content-type-options"] == "nosniff"
    assert "immutable" in script.headers["cache-control"]
    assert "javascript" in script.headers["content-type"]


@pytest.mark.parametrize(
    "path", ["/missing.html", "/assets/old-1.js", "/api/nope", "/%2e%2e/secret.txt"]
)
def test_unknown_paths_are_404(web_dir: Path, path: str) -> None:
    client = TestClient(create_app(_config(), web_dir=web_dir))

    assert client.get(path).status_code == 404


def test_an_unknown_api_path_is_a_json_404_for_any_method(web_dir: Path) -> None:
    client = TestClient(create_app(_config(), web_dir=web_dir))

    response = client.post("/api/nope")

    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


def test_with_sign_in_on_the_page_loads_but_the_api_still_needs_a_token(web_dir: Path) -> None:
    auth = OidcConfig(issuer="https://idp.example.com", client_id="web", audience="api")
    verifier = TokenVerifier(auth, signing_key=lambda _token: "unused")
    client = TestClient(create_app(_config(), auth=auth, verifier=verifier, web_dir=web_dir))

    assert client.get("/").status_code == 200
    assert client.get("/api/settings").status_code == 401


def test_without_a_web_dir_only_the_api_is_served() -> None:
    assert TestClient(create_app(_config())).get("/").status_code == 404


def test_serve_refuses_a_folder_without_a_built_ui(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    server = tmp_path / "hpc-ops-mcp"
    server.touch()

    with pytest.raises(SystemExit) as exc:
        main(["serve", "--server", str(server), "--no-record", "--web-dir", str(tmp_path)])

    assert exc.value.code == 2
    assert "npm run build" in capsys.readouterr().err
