"""The admin page: scores by hand, undo, start the board over, end or delete the game, a player's new device, and
the game history."""

import secrets

from flask import Blueprint, abort, make_response, redirect, render_template, url_for

from schemas import AdjustForm, ConfirmForm, UndoForm

from ..game import INVITE_MINUTES, AdjustScore, InviteDevice, Reset, Stale, Undo
from ..games import Game
from .common import current_game, form, kviss, phone_link, run, secret_hash, store

bp = Blueprint("admin", __name__)

# Where undo goes back to: the form's `next` names a page, not an endpoint.
UNDO_TARGETS = {"admin": "admin.admin", "board": "board.board"}


@bp.get("/admin")
def latest_admin():
    game = kviss().latest()
    if game:
        return redirect(url_for("admin.admin", code=game.code))
    return render_template("admin.html", past=[])


@bp.get("/rom/<code>/admin")
def admin():
    current_game(allow_lobby=True)
    past = [Game(row) for row in store().games()]
    return render_template("admin.html", past=past)


@bp.post("/rom/<code>/admin/adjust")
def adjust():
    change = form(AdjustForm)
    run(current_game(), AdjustScore(player=change.player, delta=change.delta))
    return redirect(url_for("admin.admin"))


@bp.post("/rom/<code>/admin/undo")
def undo():
    game = current_game()
    target = form(UndoForm).next
    run(game, Undo())
    return redirect(url_for(UNDO_TARGETS[target]))


@bp.post("/rom/<code>/admin/reset")
def reset():
    game = current_game()
    form(ConfirmForm)
    run(game, Reset())
    return redirect(url_for("board.board"))


@bp.post("/rom/<code>/admin/ny-enhet/<int:player>")
def invite_device(player):
    """A one-time link that moves a player to a new device. Only this page ever shows the link's secret: the game
    keeps its hash, so the host makes a new link rather than finding this one again."""
    game = current_game(allow_lobby=True)
    if game.status() != "ongoing":
        abort(409, "Spillet er over.")
    token = secrets.token_urlsafe(16)
    try:
        game.execute(InviteDevice(player=player, invite=secret_hash(token)))
    except Stale:
        abort(404)
    link, qr = phone_link("players.reconnect", token=token)
    resp = make_response(render_template("reconnect.html", name=game.players[player], link=link, qr=qr,
                                         minutes=INVITE_MINUTES))
    resp.headers["Cache-Control"] = "no-store"  # the secret stays out of the browser's cache
    return resp


@bp.post("/rom/<code>/avslutt")
def end_game():
    """End a game in progress without starting a new one. It moves to the history."""
    game = current_game(allow_lobby=True)
    form(ConfirmForm)
    kviss().end(game)
    return redirect(url_for("pages.results"))


@bp.post("/rom/<code>/slett")
def delete_game():
    """Delete a game for good, in progress or over. It is gone from the history and the statistics too."""
    game = current_game(allow_lobby=True)
    form(ConfirmForm)
    kviss().delete(game)
    return redirect(url_for("pages.home"))
