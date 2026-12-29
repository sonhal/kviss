"""The Flask app: settings, security checks, and one blueprint per part of the app.

| Blueprint | Pages |
|---|---|
| pages | the start page, results, stats |
| players | the players' devices (/spill): the only pages without the host password |
| board | the TV (/rom/<code>/brett): lobby, board, questions, Daily Doubles, Final Jeopardy, a game's media |
| host | the host's private view (/rom/<code>/vert) |
| admin | scores by hand, undo, reset, ending a game |
| library | starting a game, uploading quizzes, the quiz builder |
| media | the media folder: previews, uploads, the media page |
| game_api | host game snapshots and commands |
| api | the JSON API for the quiz library |
| auth | login and logout with an OpenID Connect provider, only when it is configured (docs/login.md) |
| mcp | the MCP endpoint for Claude (/mcp), only when it is configured (docs/claude.md) |
"""

import os
import secrets
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import Flask, Response, abort, g, request, url_for

from schemas import ConfigError
from stats import join_names

from .. import access, oidc
from .. import mcp as mcp_server
from ..config import (
    BASE_DIR,
    app_version,
    check_join_key,
    default_db,
    default_media,
    default_media_max_mb,
    env_path,
    map_tiles,
)
from ..game import CommandError, Forbidden, Refused, Tile, distance_text
from ..games import Kviss
from ..quizzes import load_quiz
from ..store import Store
from . import admin, api, auth, board, game_api, host, library, media, pages, players
from . import mcp as mcp_blueprint
from .common import Settings, newer_game

MAX_UPLOAD = 1024 * 1024  # bytes; a big quiz is well under 100 kB

# What players may load without the host password: their pages, and the static files those pages use. A proxy that
# lets players past its own login must let through these same paths (deploy/kviss-authelia.caddy).
PLAYER_STATIC = {"style.css", "app.js", "buzz.js", "build/map.js", "build/map.css", "icon.svg", "icon-180.png",
                 "manifest.webmanifest"}

# Host pages show a banner when a newer game has started, so nobody keeps scoring last game's board.
MONTHS = ("jan.", "feb.", "mars", "apr.", "mai", "juni", "juli", "aug.", "sep.", "okt.", "nov.", "des.")
NEWER_GAME_PAGES = {"board.board", "board.question", "board.rules", "board.host_qr", "host.host", "admin.admin"}


def create_app(db_path=None, password=None, media_dir=None, seed=None, media_max_mb=None, join_key=None, mcp=None,
               login=None):
    """seed: quiz files to import when the database has no quizzes yet (first start).
    media_max_mb: the limit for uploaded audio (default: KVISS_MEDIA_MAX_MB, else none).
    join_key: the secret in the players' links (default: KVISS_JOIN_KEY, else none).
    mcp: a kviss.mcp.TokenVerifier, to turn on /mcp for Claude (default: from KVISS_OIDC_ISSUER and
    KVISS_MCP_URL, else off; see docs/claude.md).
    password: the host password; empty: no login.
    login: a kviss.oidc.Client, to make hosts sign in with an OpenID Connect provider instead.
    Without both of those two, KVISS_AUTH and the settings with it decide (kviss/access.py, docs/login.md)."""
    db_path = db_path or default_db()
    media_dir = Path(media_dir or default_media())
    media_max_mb = media_max_mb or default_media_max_mb()
    settings = None
    if password is None and login is None:
        settings = access.from_env(os.environ)
        password = settings.password
        login = oidc.Client(settings.oidc) if settings.oidc else None
    issuer, mcp_url = os.environ.get("KVISS_OIDC_ISSUER"), os.environ.get("KVISS_MCP_URL")
    # The login uses the same issuer, so where it is set up (or left behind), an issuer alone doesn't ask for /mcp.
    for_login = login is not None or (settings is not None and settings.ignored)
    if mcp is None and (mcp_url or not for_login) and mcp_server.check_config(issuer, mcp_url):
        mcp = mcp_server.TokenVerifier(issuer, mcp_url)
    if seed is None:
        seed = [env_path("KVISS_CONFIG", BASE_DIR / "quiz.json"), BASE_DIR / "quiz-example.json"]

    # Named "app" with its files in the checkout: templates/ and static/ next to app.py, and log messages as "app".
    app = Flask("app", root_path=str(BASE_DIR))
    if settings:
        app.logger.setLevel("INFO")
        app.logger.info("Login: %s, %s", settings.mode, access.MODES[settings.mode])
        if settings.ignored:
            app.logger.warning("KVISS_AUTH=%s doesn't use %s", settings.mode, ", ".join(settings.ignored))
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD  # larger request bodies get 413 before they are read
    app.url_map.converters["invitation"] = players.invitation_converter(
        check_join_key(os.environ.get("KVISS_JOIN_KEY", "") if join_key is None else join_key))
    tz_name = os.environ.get("KVISS_TZ") or "Europe/Oslo"
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        app.logger.warning("Unknown time zone KVISS_TZ=%r, showing dates in UTC", tz_name)
        tz = UTC
    store = Store(db_path)
    if store.is_empty():
        for path in seed:
            if Path(path).is_file():
                try:
                    store.save_quiz(load_quiz(path, media_dir))
                except ConfigError as e:
                    app.logger.warning("Not importing %s: %s", path, e)
    kviss = Kviss(store, media_dir)
    app.config["KVISS"] = kviss
    tiles, credit = map_tiles()
    app.config["KVISS_SETTINGS"] = Settings(password=password,
                                            media_max=media_max_mb * 1024 * 1024 if media_max_mb else None,
                                            tz=tz, version=app_version(), map_tiles=tiles, map_credit=credit)

    for blueprint in (pages.bp, players.bp, board.bp, host.bp, admin.bp, library.bp, media.bp, api.bp, game_api.bp):
        app.register_blueprint(blueprint)
    if mcp is not None:
        mcp_blueprint.setup(app, kviss, mcp, app.config["KVISS_SETTINGS"].version)

    if login is not None:
        auth.setup(app, login)

    @app.before_request
    def guard():
        # Players only need the invitation. Keep the board, host answers and all controls private.
        # /mcp checks its own access tokens (kviss/mcp.py) instead of the password.
        public = request.endpoint in players.ENDPOINTS | mcp_blueprint.ENDPOINTS | auth.ENDPOINTS or (
            request.endpoint == "static" and request.view_args["filename"] in PLAYER_STATIC)
        if login is not None and not public and (refusal := auth.require_login()):
            return refusal
        if password and not public:
            basic = request.authorization
            given = (basic.password or "") if basic else ""
            if not secrets.compare_digest(given.encode(), password.encode()):
                return Response("Innlogging kreves", 401, {"WWW-Authenticate": 'Basic realm="kviss"'})
        # Reject cross-site form posts (CSRF): browsers send Origin on POST.
        if request.method == "POST":
            origin = request.headers.get("Origin")
            if origin and urlparse(origin).netloc != request.host:
                abort(403)
        return None

    @app.after_request
    def no_sniffing(resp):
        # Browsers use the Content-Type as sent, and never guess: a media file is only ever an image or audio.
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        if request.endpoint in players.ENDPOINTS:  # the join key is in the address: never send it to another site
            resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    # A command no page handles: a refusal is a bad request, anything else a conflict with the game as it is now.
    @app.errorhandler(CommandError)
    def command_error(e):
        if isinstance(e, Forbidden):
            return Response("Ikke tillatt", 403)
        return Response(str(e) or "Spillet har gått videre", 400 if isinstance(e, Refused) else 409)

    @app.template_filter("mmss")
    def mmss(seconds):
        seconds = int(seconds)
        return f"{seconds // 60}:{seconds % 60:02d}"

    @app.template_filter("when")
    def when(stamp):
        return datetime.fromisoformat(stamp).astimezone(tz).strftime("%d.%m.%Y %H:%M") if stamp else ""

    @app.template_filter("day")
    def day(stamp):
        """A date without the time, for lists: 14. nov. 2026."""
        date = datetime.fromisoformat(stamp).astimezone(tz)
        return f"{date.day}. {MONTHS[date.month - 1]} {date.year}"

    app.add_template_filter(join_names, "names")  # A, B og C
    app.add_template_filter(distance_text, "distance")  # 3,4 km
    app.jinja_env.globals["pin_table"] = board.pin_table
    app.jinja_env.globals["map_tiles"], app.jinja_env.globals["map_credit"] = tiles, credit
    app.jinja_env.globals["tile"] = Tile  # a board position in templates: game.is_used(tile(c, r))

    # Every page of a game has its code in the URL. This loads the game before the view runs (g.game,
    # None for an unknown code), and url_for fills in the code from there, so a page links to the
    # same game's pages without naming it: url_for("board.board") on /rom/ATGH/vert gives /rom/ATGH/brett.
    @app.url_value_preprocessor
    def load_game(endpoint, values):
        if values and "code" in values:
            g.game = kviss.get(values.pop("code"))

    @app.url_defaults
    def add_code(endpoint, values):
        game = g.get("game")
        if game and "code" not in values and app.url_map.is_endpoint_expecting(endpoint, "code"):
            values["code"] = game.code

    @app.context_processor
    def inject():
        game = g.get("game")
        ctx = {"user": g.get("user"), "game": game, "quiz": game.quiz if game else {"title": "Kviss"},
               "game_name": game.name if game else "Kviss", "newer": None, "newer_poll": None}
        if game and request.endpoint in NEWER_GAME_PAGES:
            ctx["newer"], ctx["newer_poll"] = newer_game(game), url_for("game_api.newer_game_banner")
        return ctx

    return app
