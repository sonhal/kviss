"""The start page, a game's results and the stats across games."""

from flask import Blueprint, abort, g, render_template, request

import stats

from ..games import Game
from .common import kviss, settings, store

bp = Blueprint("pages", __name__)


@bp.get("/")
def home():
    past = [Game(row) for row in store().games(limit=50, past=True)]
    return render_template("home.html", past=past, version=settings().version, ongoing=kviss().ongoing(),
                           latest=kviss().latest())


@bp.get("/rom/<code>/resultat")
def results():
    game = g.get("game")
    if game is None:
        abort(404)
    rows = max(len(cat["questions"]) for cat in game.quiz["categories"])
    return render_template("results.html", g=game, rows=rows)


@bp.get("/statistikk")
def stats_page():
    """Stats across the games that are over, for the players picked in the filter (?spiller=<name>, repeated)."""
    selected = [stats.player_key(name) for name in request.args.getlist("spiller")]
    return render_template("stats.html", s=stats.build(store().past_games(), selected, settings().tz))
