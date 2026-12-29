"""The players' own devices: joining by invitation, buzzing, the final's wagers and answers, and moving to a new
device with the host's link.

These are the only pages reachable without the host password (see `guard` in kviss.web).
"""

import secrets
from datetime import UTC, datetime

from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, url_for
from werkzeug.routing import BaseConverter, ValidationError

from schemas import MAX_NAME, FinalEntryForm, FormError, JoinForm, PinForm, parse_form

from ..game import GUEST, Buzz, ConnectDevice, PlacePin, Refused, Register, Stale, SubmitFinal, player_actor
from ..store import CODE_LENGTH
from .common import form, kviss, secret_hash

bp = Blueprint("players", __name__)

# How long a phone remembers its player. Without a lifetime the browser forgets the cookie when it closes, which phones
# do on their own to free memory, and the player can't get back in once the lobby has closed.
COOKIE_MAX_AGE = 30 * 24 * 60 * 60  # seconds

# No host login. A proxy in front lets the same paths through (deploy/kviss-authelia.caddy).
ENDPOINTS = {"players.join", "players.player_status", "players.buzz", "players.place_pin", "players.player_final",
             "players.reconnect"}


def invitation_converter(join_key):
    """The URL converter for a players' link: <key>-<code>, or <key><code> as typed without the hyphen, in any
    letter case. A view gets the game code; a wrong or missing key doesn't match the route at all (404).
    Without a key, the segment is just the code."""

    class Invitation(BaseConverter):
        def to_python(self, value):
            if not join_key:
                return value
            value = value.upper()
            key, code = value[:-CODE_LENGTH].removesuffix("-"), value[-CODE_LENGTH:]
            if not secrets.compare_digest(key.encode(), join_key.encode()):
                raise ValidationError()
            return code

        def to_url(self, value):
            return f"{join_key}-{value}" if join_key else super().to_url(value)

    return Invitation


def invited_game():
    """The game in a player link. Gone (410) if it has no players' devices, or was ended early or deleted."""
    game = g.get("game")
    if not game or not game.room or game.ended_at or game.deleted:
        abort(410, "Spillet er ikke lenger tilgjengelig.")
    return game


def device_player(game):
    return game.room.devices.get(secret_hash(request.cookies.get("kviss_player", "")))


def with_device_cookie(response, token):
    response.set_cookie("kviss_player", token, max_age=COOKIE_MAX_AGE, httponly=True, samesite="Lax",
                        path="/spill")
    return response


@bp.route("/spill/<invitation:code>", methods=["GET", "POST"])
def join():
    submitted = request.form.to_dict() if request.method == "POST" else None
    with kviss().lock:  # don't let the host end the game during registration
        game = invited_game()
        with game.lock:
            player = device_player(game)
            if player is None and game.waiting and submitted is not None:
                try:
                    entry = parse_form(JoinForm, submitted)
                    token = secrets.token_urlsafe(32)
                    game.execute(Register(name=entry.name, device=secret_hash(token)), GUEST)
                except (FormError, Refused) as e:
                    return render_template("player.html", error=str(e), limit=MAX_NAME), 400
                return with_device_cookie(redirect(url_for("players.join")), token)
    if player is not None:
        return render_template("player.html", player=game.players[player])
    if not game.waiting:
        return render_template("player.html", closed=True), 403
    return render_template("player.html", limit=MAX_NAME)


@bp.route("/spill/<invitation:code>/ny-enhet/<token>", methods=["GET", "POST"])
def reconnect(token):
    """The host's one-time link for a player's new device. Opening it only asks: a link preview in a chat app opens
    links too, and must not use up the link or become the player's device. The button sends the POST."""
    invite = secret_hash(token)
    with kviss().lock:
        game = invited_game()
        with game.lock:
            player = game.invited_player(invite, datetime.now(UTC))
            if player is None:
                return render_template("player.html", expired=True), 410
            current = device_player(game)
            if current == player:  # already this player's device: nothing to move
                return redirect(url_for("players.join"))
            if request.method == "GET":
                return render_template("player.html", reconnect=game.players[player],
                                       other=None if current is None else game.players[current])
            # A new secret: whatever this browser had before (another player's cookie) is no longer worth anything.
            new = secrets.token_urlsafe(32)
            try:
                game.execute(ConnectDevice(invite=invite, device=secret_hash(new)), GUEST)
            except Refused:  # used or out of time since the check above, at the same moment
                return render_template("player.html", expired=True), 410
    return with_device_cookie(redirect(url_for("players.join")), new)


@bp.get("/spill/<invitation:code>/status")
def player_status():
    game = invited_game()
    with game.lock:
        player = device_player(game)
        if player is None:
            abort(403)
        return jsonify(game.buzz_status(player))


@bp.post("/spill/<invitation:code>/buzz")
def buzz():
    game = invited_game()
    player = device_player(game)
    if player is None:
        abort(403)
    with game.lock:
        try:
            game.execute(Buzz(player=player, turn=request.form.get("turn") or ""), player_actor(player))
        except Stale:
            pass  # a late tap, or another player was first: the status says so
        return jsonify(game.buzz_status(player))


@bp.post("/spill/<invitation:code>/plassering")
def place_pin():
    """A location question: where on the map the player thinks it is."""
    game = invited_game()
    player = device_player(game)
    if player is None:
        abort(403)
    entry = form(PinForm)
    with game.lock:
        try:
            game.execute(PlacePin(player=player, turn=entry.turn, lat=entry.lat, lng=entry.lng), player_actor(player))
        except Stale:
            pass  # too late, or a double tap: the status says so
        return jsonify(game.buzz_status(player))


@bp.post("/spill/<invitation:code>/finale")
def player_final():
    game = invited_game()
    player = device_player(game)
    if player is None:
        abort(403)
    try:
        entry = parse_form(FinalEntryForm, request.form.to_dict())
        game.execute(SubmitFinal(player=player, phase=entry.phase, value=entry.value), player_actor(player))
    except (FormError, Refused) as e:
        return render_template("player.html", player=game.players[player], error=str(e)), 400
    return redirect(url_for("players.join"))
