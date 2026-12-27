"""The quiz library in the browser: starting a game, uploading quiz files, and the quiz builder.

The builder (frontend/builder/, bundled into static/build/builder.js) keeps drafts in the browser's localStorage
while they are being written, and posts the finished quiz to /lag as JSON. It is checked exactly like an upload.
"""

import json
from datetime import datetime

from flask import Blueprint, abort, jsonify, redirect, render_template, request, url_for
from werkzeug.exceptions import RequestEntityTooLarge

from audio import MAX_AUDIO_MB
from images import MAX_IMAGE_MB
from schemas import FINAL_SECONDS, ConfigError, FormError, NewGameForm, parse_form

from ..quizzes import validate_quiz
from .api import api_error, downloadable
from .common import kviss, settings, store

bp = Blueprint("library", __name__)


@bp.get("/nytt")
def new_game():
    return render_template("new_game.html", quizzes=store().quizzes())


@bp.route("/nytt/<slug>", methods=["GET", "POST"])
def new_game_players(slug):
    chosen = store().quiz(slug)
    if chosen is None:
        abort(404)
    if request.method == "GET":
        players = store().last_players()
        name = f"{chosen['title']} · {datetime.now(settings().tz):%d.%m.%Y}"  # a suggestion the host can change
        music = store().last_music() or {"shuffle": True}
        return render_template("new_game_players.html", chosen=chosen, name=name, host=store().last_host() or "",
                               players="\n".join(players),
                               music=music.get("playlist") or music.get("video", ""), shuffle=music["shuffle"],
                               with_awards=True, with_final=False, final_seconds=store().last_final_seconds() or FINAL_SECONDS)
    try:
        entry = parse_form(NewGameForm, request.form.to_dict())
        if entry.daily_doubles > chosen["questions"]:
            raise FormError(f"Kvissen har bare {chosen['questions']} spørsmål, så det kan ikke være flere "
                            "Dagens dobbel enn det.")
    except FormError as e:
        return render_template("new_game_players.html", chosen=chosen, name=request.form.get("name", "").strip(),
                               host=request.form.get("host", "").strip(),
                               players=request.form.get("players", "").strip(), error=str(e),
                               dynamic=request.form.get("dynamic") == "yes",
                               draw_starter=request.form.get("draw_starter") == "yes",
                               with_awards=request.form.get("awards") == "yes",
                               daily_double=request.form.get("daily_double") == "yes",
                               daily_doubles=request.form.get("daily_doubles", "1"),
                               music=request.form.get("music", "").strip(),
                               shuffle=request.form.get("shuffle") == "yes",
                               with_final=request.form.get("final") == "yes",
                               final_seconds=request.form.get("final_seconds", FINAL_SECONDS)), 400
    music = {**entry.music, "shuffle": entry.shuffle} if entry.music else None
    game = kviss().start(slug, entry.players, entry.name, entry.daily_doubles, entry.final_seconds, entry.dynamic, music,
                         entry.draw_starter, entry.awards, entry.host)
    if game is None:
        abort(404)  # deleted in the meantime
    return redirect(url_for("board.with_music" if game.music else "board.board", code=game.code))


# --- uploading quizzes from the browser ------------------------------------


def read_quiz_upload(upload):
    """One uploaded file: the saved quiz, or an error the page shows next to the file name."""
    result = {"file": upload.filename or "(uten navn)", "problems": []}
    try:
        data = json.loads(upload.read())
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        result["problems"] = [f"Ikke gyldig JSON: {e}"]
        return result
    except RecursionError:
        result["problems"] = ["Ikke gyldig JSON: for dypt nøstet"]
        return result
    try:
        quiz = validate_quiz(data, kviss().media_dir)
    except ConfigError as e:
        result["problems"] = e.problems
        return result
    result["created"] = store().save_quiz(quiz)
    result["quiz"] = store().quiz(quiz["slug"])
    return result


@bp.route("/last-opp", methods=["GET", "POST"])
def upload_quiz():
    if request.method == "GET":
        return render_template("upload.html")
    try:
        uploads = [f for f in request.files.getlist("files") if f.filename]
    except RequestEntityTooLarge:
        return render_template("upload.html", error="Filene er for store (maks 1 MB til sammen)."), 413
    if not uploads:
        return render_template("upload.html", error="Velg minst én JSON-fil."), 400
    results = [read_quiz_upload(f) for f in uploads]
    status = 400 if all(r["problems"] for r in results) else 200
    return render_template("upload.html", results=results), status


# --- building a quiz in the browser ------------------------------------------


@bp.get("/lag")
def build_quiz():
    return render_template("builder.html", quizzes=store().quizzes(), source=None, audio_max_mb=MAX_AUDIO_MB,
                           image_max_mb=MAX_IMAGE_MB)


@bp.get("/lag/<slug>")
def edit_quiz(slug):
    q = store().quiz(slug)
    if q is None:
        abort(404)
    return render_template("builder.html", quizzes=store().quizzes(), source=downloadable(q), audio_max_mb=MAX_AUDIO_MB,
                           image_max_mb=MAX_IMAGE_MB)


@bp.post("/lag")
def save_built_quiz():
    """Body: {"quiz": {...}, "replaces": slug of the quiz the draft was opened from, or null,
    "overwrite": true to replace another quiz that has the same slug}.

    400 lists every problem with where it is, 409 means the save would replace a quiz the
    draft wasn't made from (the page asks first), 200/201 is saved.
    """
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("replaces") or "", str):
        return api_error("expected a JSON object with a 'quiz'", 400)
    try:
        quiz = validate_quiz(body.get("quiz"), kviss().media_dir)
    except ConfigError as e:
        return jsonify(error=str(e), problems=[{"message": m, "location": loc}
                                               for m, loc in zip(e.problems, e.locations)]), 400
    existing = store().quiz(quiz["slug"])
    if existing and quiz["slug"] != body.get("replaces") and body.get("overwrite") is not True:
        return jsonify(error=f"a quiz with the slug {quiz['slug']!r} already exists",
                       conflict={"slug": existing["slug"], "title": existing["title"]}), 409
    created = store().save_quiz(quiz)
    return jsonify(slug=quiz["slug"], title=quiz["title"], created=created,
                   start=url_for("library.new_game_players", slug=quiz["slug"]),
                   edit=url_for("library.edit_quiz", slug=quiz["slug"])), 201 if created else 200
