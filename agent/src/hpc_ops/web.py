"""Serves the built web UI (web/dist) from the API's own origin."""

from pathlib import Path

from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

# Vite puts a content hash in the name of every file here, so a name never changes meaning.
_HASHED_PREFIX = "assets/"
_FOREVER = "public, max-age=31536000, immutable"
# The pages name the hashed files, so a browser must check for a new page every time.
_REVALIDATE = "no-cache"

_HEADERS = {
    # The build puts the rest of the policy in a <meta> tag, where browsers ignore
    # frame-ancestors. 'self' keeps the hidden iframe of a silent sign-in renewal working.
    "Content-Security-Policy": "frame-ancestors 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


class WebFiles(StaticFiles):
    """Static files with cache and security headers.

    The UI keeps its views in the URL hash (#/chats), so the server only ever sees real
    file paths and an unknown one is a plain 404, not index.html.
    """

    def __init__(self, directory: Path) -> None:
        super().__init__(directory=directory, html=True)

    async def get_response(self, path: str, scope: Scope) -> Response:
        if path == "api" or path.startswith("api/"):
            # A mistyped endpoint, whatever the method: say so as the API does.
            raise HTTPException(404)
        response = await super().get_response(path, scope)
        response.headers.update(_HEADERS)
        hashed = path.startswith(_HASHED_PREFIX) and response.status_code < 400
        response.headers["Cache-Control"] = _FOREVER if hashed else _REVALIDATE
        return response
