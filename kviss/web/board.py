"""The game on the TV (/brett): the lobby, the board, the questions with their verdicts, Daily Doubles and Final
Jeopardy. Every form here sends one command (kviss.game) and goes back to the page that shows the result."""

from flask import (
    Blueprint,
    Response,
    abort,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)

from schemas import AwardForm, FinalEntryForm, FinalJudgeForm, FormError, JudgeForm, WagerForm, parse_form

from ..game import (
    CloseLobby,
    FinishFinal,
    Judge,
    JudgeFinal,
    PlaceWager,
    Refused,
    RevealAward,
    RevealFinal,
    SetFinalWagers,
    Show,
    ShowFinalQuestion,
    Stale,
    StartFinalBets,
    SubmitFinal,
    Tile,
)
from .common import current_game, form, kviss, newer_game, phone_link, run, to_latest
from .host import host_context

bp = Blueprint("board", __name__)


# --- the lobby, while players join on their devices -----------------------------------


@bp.post("/brett/<code>/start")
def start_board():
    with kviss().lock:
        run(current_game(allow_lobby=True), CloseLobby())
    return redirect(url_for("board.board"))


@bp.get("/brett/<code>/live")
def board_live():
    game = current_game(allow_lobby=True)
    if not game.room:
        abort(404)
    with game.lock:
        if game.waiting:
            return jsonify(players=game.players)
        if game.device_final() and game.final_on():
            return jsonify(phase=game.final_phase(), ready=game.final_ready(),
                           sent=[p for p in game.final_players() if game.final_sent(p)])
        name = game.players[game.buzzer] if game.buzzer is not None else None
        return jsonify(turn=game.turn, first=game.buzzer, name=name, revealed=game.revealed)


# --- the board -------------------------------------------------------------------------


@bp.get("/brett")
def latest_board():
    return to_latest("board.board")


@bp.get("/brett/<code>/nyere")
def newer_game_banner():
    """Polled by app.js on the host pages: the banner for a newer game, or 204 while there is none."""
    newer = newer_game(current_game(allow_lobby=True))
    if newer is None:
        return Response(status=204)
    return jsonify(name=newer.name, url=url_for("board.board", code=newer.code))


@bp.get("/brett/<code>")
def board():
    game = current_game(allow_lobby=True)
    if game.waiting:
        link, qr = phone_link("players.join")
        return render_template("lobby.html", link=link, qr=qr)
    run(game, Show())
    if game.is_over():
        return render_template("final.html", ranking=game.standings(), has_awards=bool(game.awards()))
    if game.final_on():
        return render_template("final_round.html")
    cats = game.quiz["categories"]
    rows = max(len(cat["questions"]) for cat in cats)
    return render_template("board.html", rows=rows)


@bp.get("/brett/<code>/musikk")
def with_music():
    """The board in a frame, with the background music's player outside it (static/playlist.js): moving between the
    board and the questions loads new pages in the frame, and the music plays on."""
    game = current_game(allow_lobby=True)
    if not game.music:
        return redirect(url_for("board.board"))
    return render_template("with_music.html")


@bp.get("/brett/<code>/regler")
def rules():
    game = current_game()
    values = [q["value"] for cat in game.quiz["categories"] for q in cat["questions"]]
    return render_template("rules.html", values=values)


@bp.get("/brett/<code>/vertsvisning")
def host_qr():
    """The host view's address as a QR code, to scan off the TV. Under /brett, so the background music plays on."""
    current_game(allow_lobby=True)
    link, qr = phone_link("host.host")
    return render_template("host_qr.html", link=link, qr=qr)


@bp.get("/media/<code>/<path:name>")
def media(name):
    # Only files the game's quiz refers to; send_from_directory also refuses paths
    # outside the folder. It answers Range requests, which Safari needs to play and seek audio.
    # Behind the password like the board: the players' phones never load these (nor the final's pictures).
    game = g.get("game")
    if game is None or name not in game.media_files:
        abort(404)
    return send_from_directory(kviss().media_dir, name)


# --- a question ---------------------------------------------------------------------------


@bp.get("/brett/<code>/q/<int:c>/<int:r>")
def question(c, r):
    game = current_game()
    tile = Tile(c, r)
    q = game.question(tile)
    if q is None:
        abort(404)
    # ?test=1: the admin page's music check. It shows the question without judge buttons
    # and without giving away a Daily Double.
    test = request.args.get("test") == "1"
    reveal = request.args.get("reveal") == "1" or game.is_used(tile)
    run(game, Show(tile=tile, test=test, reveal=reveal))
    category = game.quiz["categories"][c]["name"]
    if game.is_daily_double(tile) and game.wager(tile) is None and not game.is_used(tile) and not test:
        return render_template("daily_double.html", c=c, r=r, q=q, category=category)
    return render_template("question.html", c=c, r=r, q=q, category=category,
                           reveal=reveal or game.revealed, test=test)


@bp.post("/brett/<code>/q/<int:c>/<int:r>/wager")
def wager(c, r):
    game = current_game()
    tile = Tile(c, r)
    q = game.question(tile)
    if q is None:
        abort(404)
    try:
        bet = parse_form(WagerForm, request.form.to_dict())
        game.execute(PlaceWager(tile=tile, player=bet.player, amount=bet.amount))
    except (FormError, Refused) as e:
        return render_template("daily_double.html", c=c, r=r, q=q, error=str(e),
                               category=game.quiz["categories"][c]["name"], form=request.form), 400
    except Stale:
        pass  # nothing to bet on (any more): the question page shows what happened
    return redirect(url_for("board.question", c=c, r=r))


@bp.post("/brett/<code>/q/<int:c>/<int:r>/judge")
def judge(c, r):
    game = current_game()
    tile = Tile(c, r)
    if game.question(tile) is None:
        abort(404)
    verdict = form(JudgeForm)
    with game.lock:
        run(game, Judge(tile=tile, result=verdict.result, player=verdict.player, turn=verdict.turn))
        finished = game.is_used(tile)
    if finished:
        return redirect(url_for("board.board"))
    # Keep the answer visible if it was already revealed when the host judged.
    reveal = {"reveal": "1"} if verdict.reveal else {}
    return redirect(url_for("board.question", c=c, r=r, **reveal))


# --- Final Jeopardy: the board shows it once it is empty. The host moves it on step by step. ---


@bp.post("/brett/<code>/finale/sporsmal")
def final_question():
    run(current_game(), ShowFinalQuestion())
    return redirect(url_for("board.board"))


@bp.post("/brett/<code>/finale/lever/<int:player>")
def host_final_entry(player):
    game = current_game()
    from_host = request.args.get("view") == "host"
    if not game.device_final() or not game.final_on():
        if from_host:
            return redirect(url_for("host.host"))
        abort(400)
    try:
        entry = parse_form(FinalEntryForm, request.form.to_dict())
        game.execute(SubmitFinal(player=player, phase=entry.phase, value=entry.value))
    except (FormError, Refused) as e:
        if from_host:
            return render_template("host.html", error=str(e), **host_context()), 400
        return render_template("final_round.html", error=str(e)), 400
    return redirect(url_for("host.host" if from_host else "board.board"))


@bp.post("/brett/<code>/finale/vis/<int:player>")
def reveal_final(player):
    run(current_game(), RevealFinal(player=player))
    return redirect(url_for("board.board"))


@bp.post("/brett/<code>/finale/innsats")
def final_bets():
    run(current_game(), StartFinalBets())
    return redirect(url_for("board.board"))


@bp.post("/brett/<code>/finale/vis-svar")
def final_answer():
    game = current_game()
    wagers = {}
    for p in range(len(game.players)):
        try:
            wagers[p] = int(request.form[f"wager-{p}"])
        except (KeyError, ValueError):
            pass  # the rules name the first team without a (valid) bet
    try:
        run(game, SetFinalWagers(wagers=wagers))
    except Refused as e:
        return render_template("final_round.html", error=str(e), form=request.form), 400
    return redirect(url_for("board.board"))


@bp.post("/brett/<code>/finale/svar")
def final_judge():
    verdict = form(FinalJudgeForm)
    run(current_game(), JudgeFinal(player=verdict.player, correct=verdict.result == "correct"))
    return redirect(url_for("board.board"))


@bp.post("/brett/<code>/finale/ferdig")
def final_done():
    run(current_game(), FinishFinal())
    return redirect(url_for("board.board"))


# --- the awards, after the podium. Revealed one at a time; the players' phones show their own once the TV has. ---


@bp.get("/brett/<code>/utmerkelser")
def awards():
    game = current_game()
    with game.lock:
        found, shown = game.awards(), game.state.awards_shown
    if not found:  # not over (any more), or a game without awards
        return redirect(url_for("board.board"))
    return render_template("awards.html", awards=found, shown=shown)


@bp.post("/brett/<code>/utmerkelser")
def reveal_award():
    run(current_game(), RevealAward(number=form(AwardForm).number))
    return redirect(url_for("board.awards"))
