"""Host-only game data. Player requests stay on the invitation routes."""

from contextlib import nullcontext

from flask import Blueprint, Response, g, jsonify, request, url_for
from pydantic import BaseModel, ConfigDict, StrictInt, ValidationError

from schemas import AdjustForm, FinalEntryForm

from ..game import (
    AdjustScore,
    CloseLobby,
    Command,
    Forbidden,
    InviteDevice,
    Refused,
    Show,
    Stale,
    SubmitFinal,
    Tile,
    allowed_actions,
)
from ..games import Game
from .api import api_error
from .common import kviss, newer_game, store

bp = Blueprint("game_api", __name__, url_prefix="/api/games")


class HostSnapshot(BaseModel):
    code: str
    name: str
    version: int
    allowed_actions: list[str]
    waiting: bool
    players: list[str]
    scores: list[int]
    current: Tile | None
    turn: str | None
    buzzer: int | None
    revealed: bool
    pinned: list[int]  # who has missed on the open location question on the TV; never where


class HostRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: StrictInt
    command: Command


def snapshot(game: Game):
    # Never serialize the saved state. It includes device hashes, pending entries and hidden tiles.
    actions = allowed_actions(game.data) - {"invite_device"}
    view = HostSnapshot(code=game.code, name=game.name, version=game.version, allowed_actions=sorted(actions),
                        waiting=game.waiting, players=game.players, scores=game.state.scores,
                        current=game.live.current.tile if game.live.current else None, turn=game.turn,
                        buzzer=game.buzzer, revealed=game.revealed,
                        pinned=game.pinned_players())
    return jsonify(view.model_dump(mode="json"))


@bp.get("")
def games():
    return jsonify([{"code": row["code"], "name": row["name"], "url": url_for("game_api.game", code=row["code"])}
                    for row in store().games()])


@bp.get("/<code>")
def game():
    if g.game is None:
        return api_error("unknown game", 404)
    with g.game.lock:
        return snapshot(g.game)


@bp.post("/<code>/commands")
def command():
    game = g.game
    if game is None:
        return api_error("unknown game", 404)
    try:
        body = HostRequest.model_validate(request.get_json(silent=True))
        cmd = body.command
        # Apply the same input limits and whitespace handling as the host forms.
        if isinstance(cmd, AdjustScore):
            AdjustForm(player=cmd.player, delta=cmd.delta)
        elif isinstance(cmd, SubmitFinal):
            entry = FinalEntryForm(phase=cmd.phase, value=cmd.value)
            cmd = cmd.model_copy(update={"value": entry.value})
    except ValidationError:
        return api_error("invalid command or expected_version", 400)
    # Device transfers must generate the secret on the server. Previews never change the TV.
    if isinstance(cmd, InviteDevice) or (isinstance(cmd, Show) and cmd.test):
        return api_error("use the admin page", 403)
    # Closing registration must also serialize with phones joining the room.
    lobby_lock = kviss().lock if isinstance(cmd, CloseLobby) else nullcontext()
    with lobby_lock, game.lock:
        if body.expected_version != game.version:
            return api_error("stale game version", 409)
        try:
            game.execute(cmd)
        except Forbidden:
            return api_error("not a host command", 403)
        except Refused as e:
            return api_error(str(e), 400)
        except Stale:
            return api_error("stale command", 409)
        return snapshot(game)


@bp.get("/<code>/live")
def board_live():
    game = g.game
    if game is None or not game.room:
        return api_error("unknown room", 404)
    with game.lock:
        if game.waiting:
            return jsonify(players=game.players)
        if game.device_final() and game.final_on():
            return jsonify(phase=game.final_phase(), ready=game.final_ready(),
                           sent=[p for p in game.final_players() if game.final_sent(p)])
        name = game.players[game.buzzer] if game.buzzer is not None else None
        return jsonify(turn=game.turn, first=game.buzzer, name=name, revealed=game.revealed,
                       pinned=game.pinned_players())


@bp.get("/<code>/newer")
def newer_game_banner():
    """Polled by app.js on the host pages: the banner for a newer game, or 204 while there is none."""
    if g.game is None:
        return api_error("unknown game", 404)
    newer = newer_game(g.game)
    if newer is None:
        return Response(status=204)
    return jsonify(name=newer.name, url=url_for("board.board", code=newer.code))
