"""The admin page: scores by hand, undo, start the board over, end the game, and the game history."""

from flask import Blueprint, redirect, render_template, url_for

from schemas import AdjustForm, ConfirmForm, UndoForm

from ..game import AdjustScore, Reset, Undo
from ..games import Game
from .common import current_game, form, kviss, run, store

bp = Blueprint("admin", __name__)

# Where undo goes back to: the form's `next` names a page, not an endpoint.
UNDO_TARGETS = {"admin": "admin.admin", "board": "board.board"}


@bp.get("/admin")
def latest_admin():
    game = kviss().latest()
    if game:
        return redirect(url_for("admin.admin", code=game.code))
    return render_template("admin.html", past=[])


@bp.get("/admin/<code>")
def admin():
    current_game(allow_lobby=True)
    past = [Game(row) for row in store().games()]
    return render_template("admin.html", past=past)


@bp.post("/brett/<code>/adjust")
def adjust():
    change = form(AdjustForm)
    run(current_game(), AdjustScore(player=change.player, delta=change.delta))
    return redirect(url_for("admin.admin"))


@bp.post("/brett/<code>/undo")
def undo():
    game = current_game()
    target = form(UndoForm).next
    run(game, Undo())
    return redirect(url_for(UNDO_TARGETS[target]))


@bp.post("/brett/<code>/reset")
def reset():
    game = current_game()
    form(ConfirmForm)
    run(game, Reset())
    return redirect(url_for("board.board"))


@bp.post("/brett/<code>/avslutt")
def end_game():
    """End a game in progress without starting a new one. It moves to the history."""
    game = current_game(allow_lobby=True)
    form(ConfirmForm)
    kviss().end(game)
    return redirect(url_for("pages.results"))
