"""The players' own devices: joining by invitation, buzzing, and the final's wagers and answers.

These are the only pages reachable without the host password (see `guard` in kviss.web).
"""

import hashlib
import secrets

from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, url_for
from werkzeug.routing import BaseConverter, ValidationError

from schemas import MAX_NAME, FinalEntryForm, FormError, JoinForm, parse_form

from ..game import GUEST, Buzz, Refused, Register, Stale, SubmitFinal, player_actor
from ..store import CODE_LENGTH
from .common import kviss

bp = Blueprint("players", __name__)

# How long a phone remembers its player. Without a lifetime the browser forgets the cookie when it closes, which phones
# do on their own to free memory, and the player can't get back in once the lobby has closed.
COOKIE_MAX_AGE = 30 * 24 * 60 * 60  # seconds

ENDPOINTS = {"players.join", "players.player_status", "players.buzz", "players.player_final"}  # no host login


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
    """The game in a player link. Gone (410) if it has no players' devices, was ended early, or was
    dropped by a new game before anything was scored."""
    game = g.get("game")
    if not game or not game.room or game.ended_at or kviss().get(game.code) is not game:
        abort(410, "Spillet er ikke lenger tilgjengelig.")
    return game


def device_id(token):
    return hashlib.sha256(token.encode()).hexdigest()


def device_player(game):
    return game.room.devices.get(device_id(request.cookies.get("kviss_player", "")))


@bp.route("/spill/<invitation:code>", methods=["GET", "POST"])
def join():
    submitted = request.form.to_dict() if request.method == "POST" else None
    with kviss().lock:  # don't let a new game drop this one during registration
        game = invited_game()
        with game.lock:
            player = device_player(game)
            if player is None and game.waiting and submitted is not None:
                try:
                    entry = parse_form(JoinForm, submitted)
                    token = secrets.token_urlsafe(32)
                    game.execute(Register(name=entry.name, device=device_id(token)), GUEST)
                except (FormError, Refused) as e:
                    return render_template("player.html", error=str(e), limit=MAX_NAME), 400
                response = redirect(url_for("players.join"))
                response.set_cookie("kviss_player", token, max_age=COOKIE_MAX_AGE, httponly=True, samesite="Lax",
                                    path="/spill")
                return response
    if player is not None:
        return render_template("player.html", player=game.players[player])
    if not game.waiting:
        return render_template("player.html", closed=True), 403
    return render_template("player.html", limit=MAX_NAME)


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
