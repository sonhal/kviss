"""The MCP endpoint for Claude (/mcp) and its OAuth metadata. Only registered when KVISS_OIDC_ISSUER and KVISS_MCP_URL
are set (docs/claude.md). Requests carry an access token from the authorization server (Authelia) instead of the host
password; kviss/mcp.py checks it and answers the JSON-RPC messages."""

from dataclasses import dataclass

from flask import Blueprint, Response, current_app, jsonify, request

from .. import mcp
from ..oauth import AuthError, KeysUnavailable
from ..quizzes import validate_quiz
from . import media
from .api import api_error, downloadable, summary

bp = Blueprint("mcp", __name__)

ENDPOINTS = {"mcp.mcp", "mcp.metadata"}  # they check their own tokens: the app's password guard lets them through


@dataclass
class Endpoint:
    verifier: mcp.TokenVerifier
    server: mcp.Server


def setup(app, kviss, verifier, version):
    """Register the blueprint on app, with its tools over kviss's store and media folder."""
    library = mcp.MediaLibrary(folder=kviss.media_dir, files=lambda: media.media_files()[0], save=media.save_media,
                               delete=media.delete_media,
                               user_agent=f"kviss/{version or 'dev'} (+https://github.com/sonhal/kviss)")
    tools = mcp.QuizTools(kviss.store, library, validate_quiz, downloadable, summary)
    app.config["KVISS_MCP"] = Endpoint(verifier, mcp.Server(tools, version=version or "dev", log=app.logger))
    app.logger.setLevel("INFO")  # every save, delete and download through /mcp is logged, with who made it
    app.register_blueprint(bp)


def endpoint() -> Endpoint:
    return current_app.config["KVISS_MCP"]


def unauthorized(e):
    challenge = f'Bearer resource_metadata="{endpoint().verifier.metadata_url}"'
    if e.error:
        description = str(e).replace('"', "'")
        challenge += f', error="{e.error}", error_description="{description}"'
    body = {"error": e.error or "unauthorized", "error_description": str(e)}
    return jsonify(body), 401, {"WWW-Authenticate": challenge}


@bp.get("/.well-known/oauth-protected-resource", endpoint="metadata")
@bp.get("/.well-known/oauth-protected-resource/mcp", endpoint="metadata")
def metadata():
    return jsonify(endpoint().verifier.metadata())


@bp.route("/mcp", methods=["GET", "POST", "DELETE"], endpoint="mcp")
def handle():
    try:
        claims = endpoint().verifier.verify(request.headers.get("Authorization"))
    except AuthError as e:
        return unauthorized(e)
    except KeysUnavailable as e:
        current_app.logger.error("MCP: %s", e)
        return api_error("can't check tokens right now: the authorization server didn't answer", 503)
    if request.method != "POST":
        # Stateless: no event stream to GET and no session to DELETE (MCP's Streamable HTTP allows this).
        return Response(status=405, headers={"Allow": "POST"})
    version = request.headers.get("MCP-Protocol-Version")
    if version is not None and version not in mcp.PROTOCOL_VERSIONS:
        return api_error(f"unsupported MCP-Protocol-Version {version!r}", 400)
    status, body = endpoint().server.handle(request.get_data(), claims)
    return (jsonify(body), status) if body is not None else Response(status=status)
