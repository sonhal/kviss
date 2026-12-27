"""Kviss - a Jeopardy-style quiz for one host screen (phone mirrored to a TV).

Quizzes (title, categories, questions) are stored in a SQLite database and can be
played again and again with different players. Quizzes are added as JSON through
the API (/api/quizzes), uploaded or built in the browser (/kviss/importer, /kviss), or with
the `import` command. The host picks a quiz on /nytt, then enters players
or opens registration for players with their own devices.

Each game keeps a frozen copy of the quiz it was started with, so editing or
deleting a quiz never changes a running game or the results of earlier ones.
Game progress is saved to the database after every action, so a reloaded phone
browser or a restarted server picks up where the game left off.

This file is the entry point (`gunicorn 'app:create_app()'`, `python app.py`). The code lives in the kviss
package: the game's rules in kviss/game, the web app in kviss/web.
"""

import os
import sys

from kviss.config import BASE_DIR, default_db, default_media
from kviss.quizzes import load_quiz
from kviss.store import Store
from kviss.web import create_app
from schemas import ConfigError

__all__ = ["BASE_DIR", "ConfigError", "create_app", "load_quiz", "main"]


def main(argv):
    """`python app.py` runs a development server; `python app.py import a.json b.json` adds quizzes."""
    if argv[:1] == ["import"] and argv[1:]:
        store, media_dir = Store(default_db()), default_media()
        failed = False
        for path in argv[1:]:
            try:
                quiz = load_quiz(path, media_dir)
            except (ConfigError, OSError) as e:
                print(f"{path}: {e}", file=sys.stderr)
                failed = True
                continue
            created = store.save_quiz(quiz)
            print(f"{path}: {'added' if created else 'replaced'} '{quiz['slug']}' ({quiz['title']})")
        return 1 if failed else 0
    if argv:
        print("usage: python app.py [import QUIZ.json ...]", file=sys.stderr)
        return 2
    # Local development only; use gunicorn in production (see docs/deploy.md).
    host = os.environ.get("HOST", "127.0.0.1")
    if host in ("127.0.0.1", "localhost", "::1"):
        os.environ.setdefault("KVISS_AUTH", "none")  # only this machine can reach it; anywhere else, say so yourself
    create_app().run(host=host, port=int(os.environ.get("PORT", "8000")), debug=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
