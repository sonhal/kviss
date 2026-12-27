"""The SQLite database: the quiz library, every game played, and who is signed in.

Every call opens its own short-lived connection, which is cheap for SQLite and keeps it safe across gunicorn's
threads. A game's state is stored as JSON (kviss.game.State.to_json), with a frozen copy of its quiz.
"""

import json
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime

from .game import State, game_over, new_state
from .quizzes import MEDIA_FIELDS, media_holders


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


SCHEMA = """
CREATE TABLE IF NOT EXISTS quizzes (
    id         INTEGER PRIMARY KEY,
    slug       TEXT NOT NULL UNIQUE,
    title      TEXT NOT NULL,
    data       TEXT NOT NULL,           -- the validated quiz as JSON
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS games (
    id         INTEGER PRIMARY KEY,
    quiz_id    INTEGER REFERENCES quizzes(id) ON DELETE SET NULL,
    quiz       TEXT NOT NULL,           -- frozen copy of the quiz as it was when the game started
    name       TEXT,                    -- set by the host when starting; NULL = named after the quiz
    players    TEXT NOT NULL,           -- JSON list of names
    state      TEXT NOT NULL,           -- JSON: scores, used, wrong, Daily Doubles, final, undo history
    started_at TEXT NOT NULL,
    ended_at   TEXT,                    -- when it was ended early (Avslutt, or a new game); NULL otherwise
    finished_at TEXT,                   -- when the winner was announced; NULL while unfinished (undo clears it)
    code       TEXT                     -- the game's address: /rom/<code>/brett, /spill/<code>, ... (see new_code)
    music      TEXT                     -- JSON {"playlist" or "video": YouTube ID, "shuffle": bool}; NULL = none
);
CREATE INDEX IF NOT EXISTS games_by_quiz ON games (quiz_id);
CREATE TABLE IF NOT EXISTS users (      -- everyone who has signed in with OIDC (docs/login.md); empty without it
    id         INTEGER PRIMARY KEY,
    issuer     TEXT NOT NULL,           -- the provider, without a slash at the end
    subject    TEXT NOT NULL,           -- the provider's lasting id for the user ("sub")
    name       TEXT NOT NULL,           -- for display only, updated at every login
    created_at TEXT NOT NULL,
    last_login_at TEXT NOT NULL,
    UNIQUE (issuer, subject)
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,        -- SHA-256 of the secret in the browser's cookie
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
PRAGMA user_version = 7;
"""


# A game's code: four characters, without the look-alikes I/O/0/1, so it can be read off the TV and typed.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 4


def new_code(db):
    """A code no game in the database has. 32^4 is about a million, so a clash is rare; draw again if so."""
    while True:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        if db.execute("SELECT 1 FROM games WHERE code = ?", (code,)).fetchone() is None:
            return code


class Store:
    """The SQLite database. Every call opens its own short-lived connection, which
    is cheap for SQLite and keeps it safe across gunicorn's threads."""

    def __init__(self, path):
        self.path = str(path)
        with self._db() as db:
            db.execute("PRAGMA journal_mode = WAL")  # readers (e.g. the sqlite3 shell) never block a save
            db.executescript(SCHEMA)
            # Version 1 databases have no games.name; CREATE TABLE IF NOT EXISTS doesn't add it.
            if "name" not in {col["name"] for col in db.execute("PRAGMA table_info(games)")}:
                db.execute("ALTER TABLE games ADD COLUMN name TEXT")
            # Version 2 databases have no games.finished_at: fill it in for the games that were played to the
            # end. Their ended_at (when the next game replaced them) is the closest time there is.
            if "finished_at" not in {col["name"] for col in db.execute("PRAGMA table_info(games)")}:
                db.execute("ALTER TABLE games ADD COLUMN finished_at TEXT")
                for row in db.execute("SELECT id, quiz, state, ended_at FROM games").fetchall():
                    if game_over(json.loads(row["quiz"]), State.from_json(json.loads(row["state"]))):
                        db.execute("UPDATE games SET finished_at = ? WHERE id = ?",
                                   (row["ended_at"] or now(), row["id"]))
            # Version 3 databases allowed only one game without ended_at, and games had no code.
            db.execute("DROP INDEX IF EXISTS one_current_game")
            if "code" not in {col["name"] for col in db.execute("PRAGMA table_info(games)")}:
                db.execute("ALTER TABLE games ADD COLUMN code TEXT")
                for row in db.execute("SELECT id FROM games ORDER BY id").fetchall():
                    db.execute("UPDATE games SET code = ? WHERE id = ?", (new_code(db), row["id"]))
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS games_by_code ON games (code)")
            # Version 4 databases have no background music.
            if "music" not in {col["name"] for col in db.execute("PRAGMA table_info(games)")}:
                db.execute("ALTER TABLE games ADD COLUMN music TEXT")
            # Up to version 5 a quiz could suggest "players". Games have their own, in games.players.
            db.execute("UPDATE quizzes SET data = json_remove(data, '$.players') "
                       "WHERE json_type(data, '$.players') IS NOT NULL")

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        try:
            with db:  # one transaction: commit on success, roll back on error
                yield db
        finally:
            db.close()

    # --- quizzes -----------------------------------------------------------

    def save_quiz(self, quiz, expected_updated_at=None, create_only=False):
        """Insert, or replace the quiz with the same slug. Returns True if it is new.

        Raises LookupError, saving nothing, if create_only and the slug is taken, or if expected_updated_at is
        given and the stored quiz's updated_at is no longer that (it was changed or deleted since it was read).
        """
        data = {k: v for k, v in quiz.items() if k != "slug"}
        stamp = now()
        with self._db() as db:
            row = db.execute("SELECT updated_at FROM quizzes WHERE slug = ?", (quiz["slug"],)).fetchone()
            new = row is None
            if create_only and not new:
                raise LookupError(f"there is already a quiz with the slug {quiz['slug']!r}")
            if expected_updated_at is not None and (new or row["updated_at"] != expected_updated_at):
                raise LookupError(f"quiz {quiz['slug']!r} was changed or deleted since it was read; "
                                  "read it again and redo the change")
            db.execute(
                "INSERT INTO quizzes (slug, title, data, created_at, updated_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (slug) DO UPDATE SET title = excluded.title, data = excluded.data, "
                "updated_at = excluded.updated_at",
                (quiz["slug"], quiz["title"], json.dumps(data, ensure_ascii=False), stamp, stamp))
        return new

    _QUIZZES = ("SELECT q.*, COUNT(g.id) AS plays, MAX(g.started_at) AS last_played "
                "FROM quizzes q LEFT JOIN games g ON g.quiz_id = q.id {where} "
                "GROUP BY q.id ORDER BY q.title COLLATE NOCASE")

    def quizzes(self):
        with self._db() as db:
            rows = db.execute(self._QUIZZES.format(where="")).fetchall()
        return [self._quiz(r) for r in rows]

    def quiz(self, slug):
        with self._db() as db:
            row = db.execute(self._QUIZZES.format(where="WHERE q.slug = ?"), (slug,)).fetchone()
        return self._quiz(row) if row else None

    @staticmethod
    def _quiz(row):
        data = json.loads(row["data"])
        return {
            "slug": row["slug"], **data,
            "questions": sum(len(c["questions"]) for c in data["categories"]),
            "music": sum(1 for c in data["categories"] for q in c["questions"] if q.get("youtube") or q.get("audio")),
            "pictures": sum(1 for c in data["categories"] for q in c["questions"]
                            if q.get("image") or q.get("answer_image")),
            "created_at": row["created_at"], "updated_at": row["updated_at"],
            "plays": row["plays"], "last_played": row["last_played"],
        }

    def delete_quiz(self, slug):
        """Earlier games keep their own copy of the quiz, so they survive this."""
        with self._db() as db:
            return db.execute("DELETE FROM quizzes WHERE slug = ?", (slug,)).rowcount > 0

    def rename_media(self, old, new):
        """Point every stored quiz's questions (and final) at the media file `new` instead of `old`, in one
        transaction. Games keep their own copy of the quiz and are not changed. Returns the titles changed."""
        changed = []
        with self._db() as db:
            for row in db.execute("SELECT id, title, data FROM quizzes").fetchall():
                data = json.loads(row["data"])
                found = [(part, field) for part in media_holders(data) for field in MEDIA_FIELDS
                         if part.get(field) == old]
                for part, field in found:
                    part[field] = new
                if found:
                    db.execute("UPDATE quizzes SET data = ?, updated_at = ? WHERE id = ?",
                               (json.dumps(data, ensure_ascii=False), now(), row["id"]))
                    changed.append(row["title"])
        return changed

    def is_empty(self):
        with self._db() as db:
            return db.execute("SELECT COUNT(*) FROM quizzes").fetchone()[0] == 0

    # --- users -------------------------------------------------------------

    def sign_in(self, who, token_hash, expires, replaces=None):
        """A login by `who` (a kviss.oidc.Identity): remember the user, and the session until `expires`.
        `replaces`: the browser's earlier session, which ends. Sessions that have run out are cleared too."""
        stamp = now()
        with self._db() as db:
            user_id = db.execute(
                "INSERT INTO users (issuer, subject, name, created_at, last_login_at) VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT (issuer, subject) DO UPDATE SET name = excluded.name, "
                "last_login_at = excluded.last_login_at RETURNING id",
                (who.issuer.rstrip("/"), who.subject, who.name, stamp, stamp)).fetchone()["id"]
            db.execute("DELETE FROM sessions WHERE token_hash = ? OR expires_at <= ?", (replaces, stamp))
            db.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                       (token_hash, user_id, stamp, expires.astimezone(UTC).isoformat(timespec="seconds")))

    def session_user(self, token_hash, issuer):
        """The user a session belongs to, or None if it has ended or is from another provider."""
        with self._db() as db:
            return db.execute("SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
                              "WHERE s.token_hash = ? AND s.expires_at > ? AND u.issuer = ?",
                              (token_hash, now(), issuer.rstrip("/"))).fetchone()

    def sign_out(self, token_hash):
        with self._db() as db:
            db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    # --- games -------------------------------------------------------------

    def start_game(self, slug, players, name=None, daily_doubles=0, final_seconds=0, dynamic=False, music=None,
                   draw_starter=False, awards=False):
        """Start a new game, with `daily_doubles` Daily Doubles hidden on the board, and Final Jeopardy
        with a countdown of `final_seconds` (0 = none) if the quiz has a final question. `music` is the
        background music, {"playlist" or "video": YouTube ID, "shuffle": bool}, or None.
        `draw_starter`: the game draws who chooses the first question.
        `awards`: the game ends with awards, after the podium.

        Other games in progress carry on, also those where nothing is scored yet: that may be a lobby with
        players in it, or a first question, on another TV. They end when they are finished or with Avslutt.
        Returns the new game's row, or None if there is no such quiz."""
        with self._db() as db:
            quiz = db.execute("SELECT id, data FROM quizzes WHERE slug = ?", (slug,)).fetchone()
            if quiz is None:
                return None
            state = new_state(json.loads(quiz["data"]), len(players), daily_doubles, final_seconds, dynamic,
                              draw_starter, awards=awards)
            game_id = db.execute(
                "INSERT INTO games (quiz_id, quiz, name, players, state, started_at, code, music) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (quiz["id"], quiz["data"], name or None, json.dumps(players, ensure_ascii=False),
                 json.dumps(state.to_json()), now(), new_code(db), json.dumps(music) if music else None)).lastrowid
            return db.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()

    def end_game(self, game_id):
        """Avslutt: end a game that is still in progress. Returns when, or None if it already was over."""
        stamp = now()
        with self._db() as db:
            changed = db.execute("UPDATE games SET ended_at = ? WHERE id = ? AND ended_at IS NULL AND finished_at IS NULL",
                                 (stamp, game_id)).rowcount
        return stamp if changed else None

    def delete_game(self, game_id):
        """Slett: remove a game and everything about it (players, scores, their devices), which is all in its row.
        The stored quiz it was started from is not touched. SQLite may give its id to the next game."""
        with self._db() as db:
            db.execute("DELETE FROM games WHERE id = ?", (game_id,))

    def game_by_code(self, code):
        with self._db() as db:
            return db.execute("SELECT * FROM games WHERE code = ?", (code,)).fetchone()

    def latest_game(self):
        with self._db() as db:
            return db.execute("SELECT * FROM games ORDER BY id DESC LIMIT 1").fetchone()

    def ongoing_codes(self):
        """The codes of the games in progress (not finished and not ended), newest first."""
        with self._db() as db:
            return [row["code"] for row in db.execute(
                "SELECT code FROM games WHERE ended_at IS NULL AND finished_at IS NULL ORDER BY id DESC")]

    def games(self, limit=20, past=False):
        """The newest games first. past=True keeps only the games that are over: played to the end
        (once the winner is announced) or ended early."""
        where = "WHERE ended_at IS NOT NULL OR finished_at IS NOT NULL" if past else ""
        with self._db() as db:
            return db.execute(f"SELECT * FROM games {where} ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def past_games(self):
        """Every game that is over (as in games(past=True)), oldest first: what /statistikk counts."""
        with self._db() as db:
            return db.execute("SELECT * FROM games WHERE ended_at IS NOT NULL OR finished_at IS NOT NULL "
                              "ORDER BY id").fetchall()

    def save_state(self, game_id, state, finished_at=None, players=None):
        """state: a kviss.game.State. players: the names, when they changed (joining)."""
        with self._db() as db:
            if players is not None:  # joining: commit names, device bindings and scores together
                db.execute("UPDATE games SET players = ? WHERE id = ?", (json.dumps(players), game_id))
            db.execute("UPDATE games SET state = ?, finished_at = ? WHERE id = ?",
                       (json.dumps(state.to_json()), finished_at, game_id))

    def last_final_seconds(self):
        """The countdown of the latest game with Final Jeopardy, or None."""
        with self._db() as db:
            rows = db.execute("SELECT state FROM games ORDER BY id DESC LIMIT 20").fetchall()
        for row in rows:
            final = json.loads(row["state"]).get("final")
            if final:
                return final["seconds"]
        return None

    def last_music(self):
        """The background music of the latest game, or None if it had none."""
        row = self.latest_game()
        return json.loads(row["music"]) if row and row["music"] else None

    def last_players(self):
        with self._db() as db:
            row = db.execute("SELECT players FROM games ORDER BY id DESC LIMIT 1").fetchone()
        return json.loads(row["players"]) if row else []
