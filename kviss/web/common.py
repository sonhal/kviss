"""What the blueprints share: the app's settings, the game in the URL, and running commands."""

import hashlib
from dataclasses import dataclass
from datetime import tzinfo

import segno
from flask import abort, current_app, g, redirect, request, url_for

from schemas import FormError, parse_form

from ..game import HOST, Stale
from ..games import Kviss
from ..store import Store


@dataclass
class Settings:
    password: str  # the host password (Basic Auth); empty: no login
    media_max: int | None  # bytes of uploaded media the folder may hold; None: no limit
    tz: tzinfo  # for dates on the pages
    version: str | None  # shown on the start page
    map_tiles: str  # the address of the map's tiles, with {z}, {x} and {y}
    map_credit: str  # HTML, from the server's own settings


def kviss() -> Kviss:
    return current_app.config["KVISS"]


def store() -> Store:
    return kviss().store


def settings() -> Settings:
    return current_app.config["KVISS_SETTINGS"]


def secret_hash(token):
    """What is stored of a device's cookie, a reconnect link's secret or a login: never the secret itself."""
    return hashlib.sha256(token.encode()).hexdigest()


def form(model):
    """The posted form, validated by a schemas.py model. Bad values (only possible with a
    hand-made request, the pages never send them) get a 400."""
    try:
        return parse_form(model, request.form.to_dict())
    except FormError:
        abort(400)


def current_game(allow_lobby=False):
    """The game in the URL, or abort with a redirect to the landing page if there is no such game."""
    game = g.get("game")
    if game is None:
        abort(redirect(url_for("pages.home")))
    if game.waiting and not allow_lobby:
        abort(redirect(url_for("board.board")))
    return game


def run(game, command, actor=HOST):
    """Apply a command for a page that shows the result either way: one with nothing to do (a double tap, a
    late tap) is ignored, since the page the host is sent to shows what happened. A refusal with a message
    (kviss.game.Refused) is left to the caller, or to the app's 400 handler."""
    try:
        game.execute(command, actor)
    except Stale:
        pass


def phone_link(endpoint, **values):
    """A link to open on a player's phone, and its QR code. Behind a TLS proxy the link is https, as the phones see
    it."""
    scheme = "https" if request.headers.get("X-Forwarded-Proto") == "https" else request.scheme
    link = url_for(endpoint, _external=True, _scheme=scheme, **values)
    return link, segno.make_qr(link).png_data_uri(scale=6)


def newer_game(game):
    latest = kviss().latest()
    return latest if latest and latest.id > game.id else None


def to_latest(endpoint):
    """/brett, /vert and /admin without a code: the newest game's page, or the landing page."""
    game = kviss().latest()
    return redirect(url_for(endpoint, code=game.code) if game else url_for("pages.home"))
