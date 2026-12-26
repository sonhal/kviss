"""The JSON API for the quiz library (/api/quizzes). Same password as the rest of the app; anything beyond that is
up to the proxy in front."""

import json

from flask import Blueprint, Response, jsonify, request

from schemas import ConfigError

from ..quizzes import validate_quiz
from .common import kviss, store

bp = Blueprint("api", __name__)


def downloadable(q):
    """A stored quiz as it can be uploaded again."""
    return {k: q[k] for k in ("slug", "title", "categories", "final") if k in q}


def api_error(message, status):
    return jsonify(error=message), status


def summary(q):
    return {"slug": q["slug"], "title": q["title"], "categories": len(q["categories"]),
            "questions": q["questions"], "music": q["music"], "pictures": q["pictures"],
            "updated_at": q["updated_at"], "plays": q["plays"], "last_played": q["last_played"]}


@bp.get("/api/quizzes")
def api_quizzes():
    return jsonify([summary(q) for q in store().quizzes()])


@bp.get("/api/questions")
def api_questions():
    """The question bank: every question in the stored quizzes, with where it is: category_index tells
    categories with the same name apart. The final has no points, music or category_index."""
    found = []
    for quiz in store().quizzes():
        source = {"slug": quiz["slug"], "title": quiz["title"]}
        found += [{"quiz": source, "category": c["name"], "category_index": i, "final": False, "question": q}
                  for i, c in enumerate(quiz["categories"]) for q in c["questions"]]
        if final := quiz.get("final"):
            found.append({"quiz": source, "category": final["category"], "category_index": None, "final": True,
                          "question": {k: v for k, v in final.items() if k != "category"}})
    return jsonify(found)


@bp.post("/api/quizzes")
def api_save_quiz():
    try:
        data = json.loads(request.get_data())
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        return api_error(f"invalid JSON: {e}", 400)
    except RecursionError:
        return api_error("invalid JSON: nested too deeply", 400)
    try:
        quiz = validate_quiz(data, kviss().media_dir)
    except ConfigError as e:
        return jsonify(error=str(e), problems=e.problems), 400
    created = store().save_quiz(quiz)
    body = {**summary(store().quiz(quiz["slug"])), "created": created}
    return jsonify(body), 201 if created else 200


@bp.get("/api/quizzes/<slug>")
def api_quiz(slug):
    # The quiz exactly as it can be uploaded again: download, edit, re-upload.
    q = store().quiz(slug)
    if q is None:
        return api_error(f"no quiz {slug!r}", 404)
    return jsonify(downloadable(q))


@bp.delete("/api/quizzes/<slug>")
def api_delete_quiz(slug):
    if not store().delete_quiz(slug):
        return api_error(f"no quiz {slug!r}", 404)
    return Response(status=204)
