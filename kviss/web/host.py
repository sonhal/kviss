"""The host's private view (/vert): follows the TV live and shows the answer, and can fill in missing device
entries in the final."""

from flask import Blueprint, Response, abort, g, render_template, request

from ..game import Tile
from .common import current_game, to_latest

bp = Blueprint("host", __name__)


def host_context():
    game = current_game(allow_lobby=True)
    ctx = {"current": None, "version": game.version}
    # A revealed location question stays on the TV after its verdict. It must not hide the final or the podium.
    if game.current and not (game.board_done() and game.revealed):
        c, r, test = game.current
        tile = Tile(c, r)
        ctx["current"] = {
            "c": c, "r": r, "q": game.question(tile),
            # The TV shows the Daily Double as soon as the tile is opened, so the host may see it too.
            "daily_double": game.is_daily_double(tile) and not test, "wager": game.wager(tile),
            "category": game.quiz["categories"][c]["name"],
            "wrong": [game.players[p] for p in game.wrong_players(tile)],
            "used": game.is_used(tile), "winner": game.winner(tile),
            "buzzer": game.buzzer, "pin_players": game.pin_players(tile) if game.pin_question(tile) else [],
            "pin_results": game.pin_results(tile),
        }
    return ctx


@bp.get("/vert")
def latest_host():
    return to_latest("host.host")


@bp.get("/rom/<code>/vert")
def host():
    return render_template("host.html", **host_context())


@bp.get("/rom/<code>/vert/panel")
def host_panel():
    # Polled by app.js. 204 = nothing changed since the version the page already shows, 410 = the game was deleted.
    if g.get("game") is None:
        abort(410)
    ctx = host_context()
    if request.args.get("v") == str(ctx["version"]):
        return Response(status=204)
    resp = Response(render_template("_host_panel.html", **ctx))
    resp.headers["Cache-Control"] = "no-store"
    return resp
