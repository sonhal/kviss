"""Kviss - a Jeopardy-style quiz for one host screen (phone mirrored to a TV).

Quizzes (title, categories, questions) are stored in a SQLite database and can be
played again and again with different players. Quizzes are added as JSON through
the API (/api/quizzes), uploaded or built in the browser (/last-opp, /lag), or with
the `import` command. The host picks a quiz on /nytt, then enters players
or opens registration for players with their own devices.

Each game keeps a frozen copy of the quiz it was started with, so editing or
deleting a quiz never changes a running game or the results of earlier ones.
Game progress is saved to the database after every action, so a reloaded phone
browser or a restarted server picks up where the game left off.
"""

import copy
import hashlib
import json
import logging
import math
import mimetypes
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import segno
from flask import Flask, Response, abort, g, jsonify, redirect, render_template, request, send_from_directory, url_for
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.routing import BaseConverter, ValidationError

import audio
import images
import mcp_server
import stats
from audio import (
    MAX_AUDIO_MB,
    MAX_AUDIO_UPLOAD,
    AudioError,
    FileTooLarge,
    MediaError,
    MediaInUse,
    save_upload,
    size_text,
)
from images import MAX_IMAGE_MB, MAX_IMAGE_UPLOAD
from schemas import (
    AUDIO_TYPES,
    FINAL_SECONDS,
    IMAGE_TYPES,
    MAX_NAME,
    MAX_PLAYERS,
    MIN_WAGER,
    AdjustForm,
    ConfigError,
    ConfirmForm,
    FinalEntryForm,
    FinalJudgeForm,
    FormError,
    JoinForm,
    JudgeForm,
    NewGameForm,
    UndoForm,
    WagerForm,
    parse_form,
    parse_quiz,
)

BASE_DIR = Path(__file__).resolve().parent
mimetypes.add_type("application/manifest+json", ".webmanifest")
# Audio for music questions, in case the system's MIME table lacks one (Safari wants the right type).
for _type, _ext in (("audio/mpeg", ".mp3"), ("audio/mp4", ".m4a"), ("audio/aac", ".aac"), ("audio/wav", ".wav"),
                    ("image/jpeg", ".jpg"), ("image/jpeg", ".jpeg"), ("image/png", ".png"), ("image/webp", ".webp"),
                    ("image/gif", ".gif")):
    mimetypes.add_type(_type, _ext)
UNDO_LIMIT = 50
MAX_UPLOAD = 1024 * 1024  # bytes; a big quiz is well under 100 kB


def _env_path(name, default):
    return Path(os.environ.get(name) or default)


def app_version():
    """The version shown in the footer: KVISS_VERSION (the Docker image sets it to the release tag), else
    `git describe` for a git checkout (the systemd deploy), else None."""
    if version := os.environ.get("KVISS_VERSION"):
        return version
    try:
        out = subprocess.run(["git", "describe", "--tags", "--always", "--dirty"], cwd=BASE_DIR,
                             capture_output=True, text=True, timeout=5, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def default_db():
    return _env_path("KVISS_DB", BASE_DIR / "kviss.db")


def default_media():
    return _env_path("KVISS_MEDIA", BASE_DIR / "media")


def default_media_max_mb():
    """KVISS_MEDIA_MAX_MB: how many MB of audio files uploads may fill the media folder with. None: no limit.
    A bad value stops the app from starting (gunicorn: "Worker failed to boot") rather than quietly allowing
    any amount; ValueError, not SystemExit, which gunicorn would answer by restarting the worker forever."""
    value = os.environ.get("KVISS_MEDIA_MAX_MB", "").strip()
    if not value:
        return None
    if not value.isdigit() or int(value) < 1:
        raise ValueError(f"KVISS_MEDIA_MAX_MB must be a whole number of megabytes, got {value!r}")
    return int(value)


JOIN_KEY_MIN = 6


def check_join_key(value):
    """KVISS_JOIN_KEY: a secret the players' links start with, /spill/<key>-<code>, so a proxy in front can let
    only those through without a login (docs/deploy.md). Empty: the links are /spill/<code>. Letters and digits
    from the game codes' alphabet only, so it can be typed off the TV and can't change what a proxy rule
    matches; a bad value stops the app from starting, like KVISS_MEDIA_MAX_MB."""
    value = value.strip().upper()
    if value and (len(value) < JOIN_KEY_MIN or set(value) - set(CODE_ALPHABET)):
        raise ValueError(f"KVISS_JOIN_KEY must be at least {JOIN_KEY_MIN} characters from {CODE_ALPHABET}"
                         " (no I, O, 0 or 1)")
    return value


def invitation_converter(join_key):
    """The URL converter for a players' link: <key>-<code>, or <key><code> as typed without the hyphen, in any
    letter case. A view gets the game code; a wrong or missing key doesn't match the route at all (404).
    Without a key, the segment is just the code."""

    class Invitation(BaseConverter):
        def to_python(self, value):
            if not join_key:
                return value
            value = value.upper()
            key, code = value[:-CODE_LENGTH].removesuffix("-"), value[-CODE_LENGTH:]
            if not secrets.compare_digest(key.encode(), join_key.encode()):
                raise ValidationError()
            return code

        def to_url(self, value):
            return f"{join_key}-{value}" if join_key else super().to_url(value)

    return Invitation


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


# --- input ------------------------------------------------------------------
# The rules for quiz JSON and form input live in schemas.py.


def validate_quiz(data, media_dir):
    """Check a parsed quiz and return a cleaned copy. Raises ConfigError with readable messages.

    Audio files for music questions must already be in media_dir.
    """
    return parse_quiz(data, media_dir)


MEDIA_FIELDS = ("audio", "image", "answer_image")  # the fields that name a file in the media folder


def media_holders(quiz):
    """The questions and the final question: the parts of a quiz that can name media files."""
    yield from (q for c in quiz["categories"] for q in c["questions"])
    if quiz.get("final"):
        yield quiz["final"]


def quiz_media(quiz):
    """The names of the media files a quiz uses."""
    return {part[field] for part in media_holders(quiz) for field in MEDIA_FIELDS if part.get(field)}


def load_quiz(path, media_dir=None):
    """Read and validate a quiz file. Audio files are looked up in media_dir,
    by default the 'media' folder next to the quiz file."""
    path = Path(path)
    try:
        data = json.loads(path.read_bytes())
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ConfigError(f"{path}: invalid JSON: {e}") from e
    return validate_quiz(data, media_dir or path.parent / "media")


# --- storage ------------------------------------------------------------------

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
    code       TEXT                     -- the game's address: /brett/<code>, /spill/<code>, ... (see new_code)
);
CREATE INDEX IF NOT EXISTS games_by_quiz ON games (quiz_id);
PRAGMA user_version = 4;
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


def game_over(quiz, state):
    """Every question is played, and Final Jeopardy (if the game has one) has reached the podium."""
    final = state.get("final")
    return (len(state["used"]) >= sum(len(cat["questions"]) for cat in quiz["categories"])
            and (final is None or final["phase"] == "done"))


def fresh_final(seconds):
    """Final Jeopardy, before it starts. It goes through these phases once the board is empty:
    category (wagers) -> question (timed answers) -> bets (paper games only, host enters wagers)
    -> answer (reveal and judge) -> done (podium)."""
    return {
        "seconds": seconds,   # the countdown
        "phase": "category",
        "order": [],          # who plays, lowest score first; set when the question is shown
        "wagers": {},         # str(player) -> points, typed in after the countdown
        "results": {},        # str(player) -> True (right) or False (wrong)
        "question_at": None,  # when the question was shown, so a reload doesn't restart the countdown
    }


def fresh_state(n_players, daily_doubles=(), final_seconds=0):
    return {
        "scores": [0] * n_players,
        "used": {},     # "c-r" -> index of player who answered correctly, or None
        "wrong": {},    # "c-r" -> [indexes of players who answered wrong]
        "daily_doubles": list(daily_doubles),  # ["c-r", ...], hidden until the tile is opened
        "wagers": {},   # "c-r" -> {"player": index, "amount": points} for Daily Doubles
        "final": fresh_final(final_seconds) if final_seconds else None,  # None = no Final Jeopardy
        "history": [],  # snapshots for undo
    }


def pick_daily_doubles(quiz, count):
    """Hide Daily Doubles on `count` random tiles, as "c-r" keys. Like on the TV show, no two
    share a category unless there are more Daily Doubles than categories.

    Uses the system's random source, so nobody (not even the host) can work out where they are.
    """
    rng = secrets.SystemRandom()
    tiles = [(c, r) for c, cat in enumerate(quiz["categories"]) for r in range(len(cat["questions"]))]
    rng.shuffle(tiles)
    picked, categories = [], set()
    for c, r in tiles:  # one per category first ...
        if len(picked) < count and c not in categories:
            picked.append((c, r))
            categories.add(c)
    for tile in tiles:  # ... then fill up if there are more Daily Doubles than categories
        if len(picked) < count and tile not in picked:
            picked.append(tile)
    return [f"{c}-{r}" for c, r in sorted(picked)]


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
                    if game_over(json.loads(row["quiz"]), json.loads(row["state"])):
                        db.execute("UPDATE games SET finished_at = ? WHERE id = ?",
                                   (row["ended_at"] or now(), row["id"]))
            # Version 3 databases allowed only one game without ended_at, and games had no code.
            db.execute("DROP INDEX IF EXISTS one_current_game")
            if "code" not in {col["name"] for col in db.execute("PRAGMA table_info(games)")}:
                db.execute("ALTER TABLE games ADD COLUMN code TEXT")
                for row in db.execute("SELECT id FROM games ORDER BY id").fetchall():
                    db.execute("UPDATE games SET code = ? WHERE id = ?", (new_code(db), row["id"]))
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS games_by_code ON games (code)")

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
            "updated_at": row["updated_at"], "plays": row["plays"], "last_played": row["last_played"],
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

    # --- games -------------------------------------------------------------

    def start_game(self, slug, players, name=None, daily_doubles=0, final_seconds=0, dynamic=False):
        """Start a new game, with `daily_doubles` Daily Doubles hidden on the board, and Final Jeopardy
        with a countdown of `final_seconds` (0 = none) if the quiz has a final question.

        Other games in progress carry on: they can still be played, and end when they are finished or
        with Avslutt. Only those where nothing was scored are dropped, so a game started by mistake
        doesn't stay around. Returns (the new game's row, the ids of the dropped games), or None if
        there is no such quiz."""
        with self._db() as db:
            quiz = db.execute("SELECT id, data FROM quizzes WHERE slug = ?", (slug,)).fetchone()
            if quiz is None:
                return None
            dropped = [row["id"] for row in db.execute(
                "SELECT id, state FROM games WHERE ended_at IS NULL AND finished_at IS NULL")
                if not json.loads(row["state"])["history"]]
            db.executemany("DELETE FROM games WHERE id = ?", [(i,) for i in dropped])
            data = json.loads(quiz["data"])
            state = fresh_state(len(players), pick_daily_doubles(data, daily_doubles),
                                final_seconds if data.get("final") else 0)
            if dynamic:
                state["room"] = {"open": True, "devices": {}}
            game_id = db.execute(
                "INSERT INTO games (quiz_id, quiz, name, players, state, started_at, code) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (quiz["id"], quiz["data"], name or None, json.dumps(players, ensure_ascii=False),
                 json.dumps(state), now(), new_code(db))).lastrowid
            return db.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone(), dropped

    def end_game(self, game_id):
        """Avslutt: end a game that is still in progress. Returns when, or None if it already was over."""
        stamp = now()
        with self._db() as db:
            changed = db.execute("UPDATE games SET ended_at = ? WHERE id = ? AND ended_at IS NULL AND finished_at IS NULL",
                                 (stamp, game_id)).rowcount
        return stamp if changed else None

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
        with self._db() as db:
            if players is not None:  # joining: commit names, device bindings and scores together
                db.execute("UPDATE games SET players = ? WHERE id = ?", (json.dumps(players), game_id))
            db.execute("UPDATE games SET state = ?, finished_at = ? WHERE id = ?",
                       (json.dumps(state), finished_at, game_id))

    def last_final_seconds(self):
        """The countdown of the latest game with Final Jeopardy, or None."""
        with self._db() as db:
            rows = db.execute("SELECT state FROM games ORDER BY id DESC LIMIT 20").fetchall()
        for row in rows:
            final = json.loads(row["state"]).get("final")
            if final:
                return final["seconds"]
        return None

    def last_players(self):
        with self._db() as db:
            row = db.execute("SELECT players FROM games ORDER BY id DESC LIMIT 1").fetchone()
        return json.loads(row["players"]) if row else []


# --- game ---------------------------------------------------------------------


class Game:
    """One game: a frozen quiz, its players and their progress. Guarded by a lock
    and saved after every change."""

    def __init__(self, row, store=None):
        self.id = row["id"]
        self.code = row["code"]
        self.store = store
        # Templates read the players from quiz.players, as when they lived in the quiz file.
        self.quiz = {**json.loads(row["quiz"]), "players": json.loads(row["players"])}
        self.name = row["name"] or self.quiz["title"]  # games from before names existed: the quiz title
        self.state = {"daily_doubles": [], "wagers": {}, "final": None,  # older games have none of these
                      **json.loads(row["state"])}
        self.started_at, self.ended_at, self.finished_at = row["started_at"], row["ended_at"], row["finished_at"]
        self.media_files = quiz_media(self.quiz)  # the only files /media/ serves
        self.lock = threading.Lock()
        # Live, in-memory only (not saved, not undoable): the question the TV is
        # showing, and a counter that changes whenever anything a viewer sees changes.
        self.current = None
        self.turn = None
        self.buzzer = None
        self.revealed = False
        self.version = secrets.randbelow(1 << 30)

    # --- persistence -------------------------------------------------------

    def _save(self, players=None):
        # Finished when the winner is announced, and unfinished again if undo or reset takes that back.
        if not self.is_over():
            self.finished_at = None
        elif not self.finished_at:
            self.finished_at = now()
        self.store.save_state(self.id, self.state, self.finished_at, players)
        self.version += 1

    def _checkpoint(self):
        snap = {k: copy.deepcopy(self.state[k]) for k in ("scores", "used", "wrong", "wagers", "final")}
        self.state["history"] = (self.state["history"] + [snap])[-UNDO_LIMIT:]

    # --- queries -----------------------------------------------------------

    def question(self, c, r):
        cats = self.quiz["categories"]
        if not (0 <= c < len(cats) and 0 <= r < len(cats[c]["questions"])):
            return None
        return cats[c]["questions"][r]

    def is_used(self, c, r):
        return f"{c}-{r}" in self.state["used"]

    def wrong_players(self, c, r):
        return self.state["wrong"].get(f"{c}-{r}", [])

    def winner(self, c, r):
        return self.state["used"].get(f"{c}-{r}")

    def total_questions(self):
        return sum(len(cat["questions"]) for cat in self.quiz["categories"])

    def board_done(self):
        return len(self.state["used"]) >= self.total_questions()

    def is_over(self):
        """The board is empty, and Final Jeopardy (if the game has one) has been played."""
        return game_over(self.quiz, self.state)

    def status(self):
        """finished (played to the end), abandoned (replaced by a newer game before that) or ongoing."""
        return "finished" if self.finished_at else "abandoned" if self.ended_at else "ongoing"

    def can_undo(self):
        return bool(self.state["history"])

    # Final Jeopardy

    def final_phase(self):
        """None if the game has no final, else its phase (see fresh_final)."""
        final = self.state["final"]
        return final["phase"] if final else None

    def final_on(self):
        """Final Jeopardy is on the TV right now."""
        return self.board_done() and self.final_phase() in ("category", "question", "bets", "answer")

    def final_players(self):
        """Who plays the final: everyone above 0 points. Once the question is out, the list is fixed."""
        final = self.state["final"]
        if final["phase"] != "category":
            return final["order"]
        scores = self.state["scores"]
        # Lowest score first, so the leader is judged last.
        return sorted((p for p, s in enumerate(scores) if s > 0), key=lambda p: (scores[p], p))

    def final_wager(self, player):
        return self.state["final"]["wagers"].get(str(player))

    def final_result(self, player):
        """True (right), False (wrong) or None (not judged yet)."""
        return self.state["final"]["results"].get(str(player))

    def final_all_judged(self):
        return all(self.final_result(p) is not None for p in self.state["final"]["order"])

    def device_final(self):
        # A game already collecting paper answers during an upgrade stays on the paper path.
        final = self.state["final"]
        return bool(self.room and final and (final["phase"] == "category" or "answers" in final))

    def final_sent(self, player):
        final = self.state["final"]
        entries = final["wagers"] if final["phase"] == "category" else final.get("answers", {})
        return str(player) in entries

    def final_ready(self):
        if self.final_phase() == "question" and not self.final_seconds_left():
            return True
        return all(self.final_sent(p) for p in self.final_players())

    def final_visible(self, player):
        """The answer is visible from reveal onward. Device wagers stay hidden until judged."""
        return (not self.device_final() or self.final_result(player) is not None
                or self.state["final"].get("revealed") == player)

    def next_final_player(self):
        return next((p for p in self.final_players() if self.final_result(p) is None), None)

    def submit_final(self, player, entry, *, host=False):
        """First submission wins, including when a device and the host send at the same time."""
        with self.lock:
            if not self.device_final() or not self.board_done() or self.final_phase() != entry.phase:
                raise FormError("Denne delen av finalen er avsluttet.")
            if player not in self.final_players():
                raise FormError("Du er ikke med i finalen.")
            if self.final_sent(player):
                raise FormError("Allerede levert.")
            final = self.state["final"]
            if entry.phase == "category":
                score = self.state["scores"][player]
                if int(entry.value) > score:
                    raise FormError(f"Du kan satse fra 0 til {score} poeng.")
                final["wagers"][str(player)] = int(entry.value)
            else:
                if not host and not self.final_seconds_left():
                    raise FormError("Tiden er ute.")
                final["answers"][str(player)] = entry.value
            # Undo follows the host's steps. A private submission isn't a separate undo step.
            self._save()

    def reveal_final(self, player):
        """Show one entry at a time in pre-final score order, starting after submissions close."""
        with self.lock:
            if not self.device_final() or not self.board_done() or self.next_final_player() != player:
                return
            final = self.state["final"]
            if final["phase"] == "question" and self.final_ready():
                self._final_step("question", "answer")
            elif final["phase"] == "answer" and final["revealed"] is None:
                self._checkpoint()
            else:
                return
            final["revealed"] = player
            self._save()

    def final_seconds_left(self):
        final = self.state["final"]
        if not final["question_at"]:
            return final["seconds"]
        elapsed = (datetime.now(UTC) - datetime.fromisoformat(final["question_at"])).total_seconds()
        return max(0, math.ceil(final["seconds"] - elapsed))

    def _final_step(self, phase, to):
        """Move the final from one phase to the next. Called with the lock held; False if it isn't in `phase`."""
        if not self.board_done() or self.final_phase() != phase:
            return False
        self._checkpoint()
        self.state["final"]["phase"] = to
        return True

    def show_final_question(self):
        """Category -> question. Nobody above 0 points: no final, straight to the podium."""
        with self.lock:
            order = self.final_players() if self.state["final"] else []
            if self.room and self.final_phase() == "category" and not self.final_ready():
                return
            if self._final_step("category", "question" if order else "done"):
                if self.room:
                    self.state["final"]["answers"] = {}
                self.state["final"]["order"] = order
                self.state["final"]["question_at"] = datetime.now(UTC).isoformat()  # to the microsecond
                self._save()

    def start_final_bets(self):
        """Question -> bets: time is up, the host types in what each team bet."""
        with self.lock:
            if not self.device_final() and self._final_step("question", "bets"):
                self._save()

    def set_final_wagers(self, wagers):
        """Bets -> answer. wagers: {player: points} for every team in the final. Returns None, or a message
        for the host if a bet is missing or not allowed (nothing is saved then)."""
        with self.lock:
            if self.final_phase() != "bets":
                return None  # already done (a double tap): the page shows what happened
            for p in self.state["final"]["order"]:
                score, wager = self.state["scores"][p], wagers.get(p)
                if wager is None or not 0 <= wager <= score:
                    return f"{self.quiz['players'][p]} kan ha satset fra 0 til {score}."
            self._final_step("bets", "answer")
            self.state["final"]["wagers"] = {str(p): wagers[p] for p in self.state["final"]["order"]}
            self._save()
            return None

    def judge_final(self, player, correct):
        """Paper games allow any order. Device games only score the entry on screen."""
        with self.lock:
            if self.final_phase() != "answer" or player not in self.state["final"]["order"] \
                    or self.final_result(player) is not None:
                return  # not in the final, or already judged (a double tap)
            if self.device_final() and (not self.final_visible(player) or (correct and not self.final_sent(player))):
                return
            self._checkpoint()
            if self.device_final():
                self.state["final"]["revealed"] = None
            wager = self.final_wager(player)
            self.state["scores"][player] += wager if correct else -wager
            self.state["final"]["results"][str(player)] = correct
            self._save()

    def finish_final(self):
        """Every team is judged: on to the podium. Until then the TV shows all the results."""
        with self.lock:
            if self.final_all_judged() and self._final_step("answer", "done"):
                self._save()

    # Daily Doubles

    def is_daily_double(self, c, r):
        return f"{c}-{r}" in self.state["daily_doubles"]

    def daily_double_shown(self, c, r):
        """A Daily Double everyone has seen: opened and bet on, played, or left when the game ended.
        Anything that lists tiles uses this, so the others stay a surprise."""
        return self.is_daily_double(c, r) and (self.wager(c, r) is not None or self.is_used(c, r)
                                                or bool(self.ended_at))

    def wager(self, c, r):
        """The bet on a Daily Double, {"player": index, "amount": points}, or None before the bet."""
        return self.state["wagers"].get(f"{c}-{r}")

    def top_value(self):
        return max(q["value"] for cat in self.quiz["categories"] for q in cat["questions"])

    def min_wager(self):
        """MIN_WAGER, or less on a board whose values are all smaller than that."""
        return min(MIN_WAGER, self.top_value())

    def max_wager(self, player):
        """Your whole score, or the highest value on the board if that is more (as on the TV show)."""
        return max(self.state["scores"][player], self.top_value())

    def standings(self):
        players = [{"name": n, "score": s} for n, s in zip(self.quiz["players"], self.state["scores"])]
        players.sort(key=lambda p: p["score"], reverse=True)
        # Tied scores share a place, and the next place is skipped (1, 1, 3).
        for i, p in enumerate(players):
            tied = i > 0 and p["score"] == players[i - 1]["score"]
            p["place"] = players[i - 1]["place"] if tied else i + 1
        return players

    # --- dynamic players ---------------------------------------------------

    @property
    def room(self):
        return self.state.get("room")

    @property
    def waiting(self):
        return bool(self.room and self.room["open"])

    def register(self, name, device):
        """Called under the game lock, before the first checkpoint can exist."""
        players = self.quiz["players"]
        if not self.waiting:
            raise FormError("Påmeldingen er stengt.")
        if len(players) >= MAX_PLAYERS:
            raise FormError("Spillet er fullt.")
        if any(p.casefold() == name.casefold() for p in players):
            raise FormError("Navnet er i bruk. Velg et annet.")
        self.room["devices"][device] = len(players)
        players.append(name)
        self.state["scores"].append(0)
        self._save(players)

    def _new_turn(self):
        # A late tap must never win a different question, or a retry after a wrong answer.
        self.buzzer = None
        self.turn = None
        if self.room and self.current and not self.waiting:
            c, r, test = self.current
            if not test and not self.is_daily_double(c, r) and not self.is_used(c, r):
                self.turn = secrets.token_urlsafe(12)

    def available_turn(self, player):
        if not self.turn or self.revealed or self.buzzer is not None:
            return None
        return None if player in self.wrong_players(*self.current[:2]) else self.turn

    def buzz_status(self, player):
        """Only the live turn and this device's own final status. Read under the game lock."""
        wrong = self.wrong_players(*self.current[:2]) if self.turn else []
        status = {
            "waiting": self.waiting, "over": self.is_over(),
            "turn": self.available_turn(player),
            "first": self.quiz["players"][self.buzzer] if self.buzzer is not None else None,
            "mine": self.buzzer == player, "out": player in wrong,
        }
        if self.device_final() and self.final_on():
            phase = self.final_phase()
            status["final"] = {
                "phase": phase, "category": self.quiz["final"]["category"],
                "eligible": player in self.final_players(), "score": self.state["scores"][player],
                "sent": self.final_sent(player),
            }
            if phase == "question":
                status["final"].update(question=self.quiz["final"]["question"], left=self.final_seconds_left())
        return status

    def buzz(self, player, turn):
        with self.lock:
            if turn and turn == self.available_turn(player):
                self.buzzer = player
                self.version += 1
            return self.buzz_status(player)

    # --- actions -----------------------------------------------------------

    def set_current(self, c=None, r=None, test=False, reveal=False):
        """Remember which question the TV shows (None = the board), for the host view.
        test: opened from the admin page's music check, which doesn't reveal Daily Doubles."""
        current = None if c is None else (c, r, test)
        with self.lock:
            if current != self.current:
                self.current = current
                self.revealed = False
                self._new_turn()
                self.version += 1
            if self.turn and reveal:
                self.revealed = True

    def place_wager(self, c, r, player, amount):
        """Bet on a Daily Double. Returns None, or a message for the host if the bet isn't allowed."""
        key = f"{c}-{r}"
        with self.lock:
            if not self.is_daily_double(c, r) or key in self.state["used"] or key in self.state["wagers"]:
                return None  # nothing to bet on (any more): the question page shows what happened
            if not 0 <= player < len(self.state["scores"]):
                return "Velg hvem som fant Dagens dobbel."
            top = self.max_wager(player)
            if not self.min_wager() <= amount <= top:
                return f"{self.quiz['players'][player]} kan satse fra {self.min_wager()} til {top}."
            self._checkpoint()
            self.state["wagers"][key] = {"player": player, "amount": amount}
            self._save()
            return None

    def judge(self, c, r, player, result, turn=""):
        """Apply a host decision. Returns True if the question is now finished."""
        q = self.question(c, r)
        key = f"{c}-{r}"
        with self.lock:
            if key in self.state["used"]:
                return True
            if turn and turn != self.turn:
                return False
            if self.is_daily_double(c, r):
                return self._judge_daily_double(key, player, result)
            if self.room and (self.current != (c, r, False) or not turn
                              or (result != "nobody" and player != self.buzzer)):
                return False
            if result == "nobody":
                self._checkpoint()
                self.state["used"][key] = None
            elif result in ("correct", "wrong"):
                if not (0 <= player < len(self.state["scores"])) or player in self.wrong_players(c, r):
                    return False
                self._checkpoint()
                if result == "correct":
                    self.state["scores"][player] += q["value"]
                    self.state["used"][key] = player
                else:
                    self.state["scores"][player] -= q["value"]
                    self.state["wrong"].setdefault(key, []).append(player)
            else:
                return False
            self._new_turn()
            self._save()
            return key in self.state["used"]

    def _judge_daily_double(self, key, player, result):
        """Only the player who bet answers, once: right wins the bet, wrong loses it. Called with the lock held."""
        wager = self.state["wagers"].get(key)
        if wager is None or player != wager["player"] or result not in ("correct", "wrong"):
            return False
        self._checkpoint()
        if result == "correct":
            self.state["scores"][player] += wager["amount"]
            self.state["used"][key] = player
        else:
            self.state["scores"][player] -= wager["amount"]
            self.state["wrong"][key] = [player]
            self.state["used"][key] = None
        self._save()
        return True

    def adjust(self, player, delta):
        with self.lock:
            if not (0 <= player < len(self.state["scores"])) or delta == 0:
                return
            self._checkpoint()
            self.state["scores"][player] += delta
            if self.device_final() and self.final_phase() == "category":
                score = self.state["scores"][player]
                if score <= 0 or (self.final_wager(player) or 0) > score:
                    self.state["final"]["wagers"].pop(str(player), None)
            self._save()

    def undo(self):
        with self.lock:
            if not self.state["history"]:
                return
            self.state.update(self.state["history"].pop())
            self.current = None
            self._new_turn()
            self._save()

    def reset(self):
        """Start the board over. The Daily Doubles move, since the room has seen where some of them were."""
        with self.lock:
            hidden = pick_daily_doubles(self.quiz, len(self.state["daily_doubles"]))
            final = self.state["final"]
            room = self.room
            self.state = fresh_state(len(self.quiz["players"]), hidden, final["seconds"] if final else 0)
            if room:
                self.state["room"] = room
            self.current = None
            self._new_turn()
            self._save()


class Kviss:
    """The quiz library, and the games, each at its own code. A game is loaded the first time it is
    opened and then kept, so everyone who opens it shares one Game: its lock, and the live state the
    database doesn't have (the question on the TV, who buzzed)."""

    def __init__(self, store, media_dir):
        self.store = store
        self.media_dir = Path(media_dir)
        self.lock = threading.Lock()  # starting and ending games, joining, renaming audio
        self._loaded = {}  # code -> Game
        self._loading = threading.Lock()
        row = store.latest_game()
        self.latest_code = row["code"] if row else None

    def get(self, code):
        """The game with this code (any letter case), or None."""
        code = code.upper()
        with self._loading:
            game = self._loaded.get(code)
            if game is None:
                row = self.store.game_by_code(code)
                if row is None:
                    return None
                game = self._loaded[code] = Game(row, self.store)
            return game

    def latest(self):
        """The newest game, the one the start pages lead to (or None)."""
        return self.get(self.latest_code) if self.latest_code else None

    def start(self, slug, players, name=None, daily_doubles=0, final_seconds=0, dynamic=False):
        with self.lock:
            started = self.store.start_game(slug, players, name, daily_doubles, final_seconds, dynamic)
            if started is None:
                return None
            row, dropped = started
            with self._loading:
                for code, game in list(self._loaded.items()):
                    if game.id in dropped:
                        del self._loaded[code]
                game = self._loaded[row["code"]] = Game(row, self.store)
            self.latest_code = game.code
            return game

    def end(self, game):
        """Avslutt: end a game in progress early. It stays in the history and can still be opened."""
        with self.lock:
            stamp = self.store.end_game(game.id)
            if stamp:
                game.ended_at = stamp

    def ongoing(self):
        """The games in progress, newest first."""
        return [game for game in map(self.get, self.store.ongoing_codes()) if game]

    def ongoing_media(self):
        """The audio files and pictures of the games in progress, which must keep their names."""
        return {name for game in self.ongoing() for name in game.media_files}


# --- web app ------------------------------------------------------------------

PLAYER_ENDPOINTS = {"join", "player_status", "buzz", "player_final"}  # /spill/...: no host login
MCP_ENDPOINTS = {"mcp", "mcp_metadata"}  # only registered when the MCP endpoint is turned on


def create_app(db_path=None, password=None, media_dir=None, seed=None, media_max_mb=None, join_key=None, mcp=None):
    """seed: quiz files to import when the database has no quizzes yet (first start).
    media_max_mb: the limit for uploaded audio (default: KVISS_MEDIA_MAX_MB, else none).
    join_key: the secret in the players' links (default: KVISS_JOIN_KEY, else none).
    mcp: a mcp_server.TokenVerifier, to turn on /mcp for Claude (default: from KVISS_OIDC_ISSUER and
    KVISS_MCP_URL, else off; see docs/claude.md)."""
    db_path = db_path or default_db()
    media_dir = Path(media_dir or default_media())
    media_max_mb = media_max_mb or default_media_max_mb()
    media_max = media_max_mb * 1024 * 1024 if media_max_mb else None
    password = password if password is not None else os.environ.get("KVISS_PASSWORD", "")
    if mcp is None and mcp_server.check_config(os.environ.get("KVISS_OIDC_ISSUER"), os.environ.get("KVISS_MCP_URL")):
        mcp = mcp_server.TokenVerifier(os.environ["KVISS_OIDC_ISSUER"], os.environ["KVISS_MCP_URL"])
    if seed is None:
        seed = [_env_path("KVISS_CONFIG", BASE_DIR / "quiz.json"), BASE_DIR / "quiz-example.json"]

    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD  # larger request bodies get 413 before they are read
    app.url_map.converters["invitation"] = invitation_converter(
        check_join_key(os.environ.get("KVISS_JOIN_KEY", "") if join_key is None else join_key))
    tz_name = os.environ.get("KVISS_TZ") or "Europe/Oslo"
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        app.logger.warning("Unknown time zone KVISS_TZ=%r, showing dates in UTC", tz_name)
        tz = UTC
    store = Store(db_path)
    if store.is_empty():
        for path in seed:
            if Path(path).is_file():
                try:
                    store.save_quiz(load_quiz(path, media_dir))
                except ConfigError as e:
                    app.logger.warning("Not importing %s: %s", path, e)
    kviss = Kviss(store, media_dir)
    app.config["KVISS"] = kviss
    version = app_version()

    @app.before_request
    def guard():
        # Players only need the invitation. Keep the board, host answers and all controls private.
        # A proxy that lets players past its own login must let through these same paths (deploy/).
        # /mcp checks its own access tokens (mcp_server.py) instead of the password.
        public = request.endpoint in PLAYER_ENDPOINTS or request.endpoint in MCP_ENDPOINTS or (
            request.endpoint == "static" and request.view_args["filename"] in {
                "style.css", "app.js", "buzz.js", "icon.svg", "icon-180.png", "manifest.webmanifest"})
        if password and not public:
            auth = request.authorization
            given = (auth.password or "") if auth else ""
            if not secrets.compare_digest(given.encode(), password.encode()):
                return Response("Innlogging kreves", 401, {"WWW-Authenticate": 'Basic realm="kviss"'})
        # Reject cross-site form posts (CSRF): browsers send Origin on POST.
        if request.method == "POST":
            origin = request.headers.get("Origin")
            if origin and urlparse(origin).netloc != request.host:
                abort(403)

    @app.after_request
    def no_sniffing(resp):
        # Browsers use the Content-Type as sent, and never guess: a media file is only ever an image or audio.
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        if request.endpoint in PLAYER_ENDPOINTS:  # the join key is in the address: never send it to another site
            resp.headers.setdefault("Referrer-Policy", "same-origin")
        return resp

    @app.template_filter("mmss")
    def mmss(seconds):
        seconds = int(seconds)
        return f"{seconds // 60}:{seconds % 60:02d}"

    @app.template_filter("when")
    def when(stamp):
        return datetime.fromisoformat(stamp).astimezone(tz).strftime("%d.%m.%Y %H:%M") if stamp else ""

    # Every page of a game has its code in the URL. This loads the game before the view runs (g.game,
    # None for an unknown code), and url_for fills in the code from there, so a page links to the
    # same game's pages without naming it: url_for("board") on /vert/ATGH gives /brett/ATGH.
    @app.url_value_preprocessor
    def load_game(endpoint, values):
        if values and "code" in values:
            g.game = kviss.get(values.pop("code"))

    @app.url_defaults
    def add_code(endpoint, values):
        game = g.get("game")
        if game and "code" not in values and app.url_map.is_endpoint_expecting(endpoint, "code"):
            values["code"] = game.code

    # Host pages show a banner when a newer game has started, so nobody keeps scoring last game's board.
    NEWER_GAME_PAGES = {"board", "question", "rules", "host", "admin"}

    @app.context_processor
    def inject():
        game = g.get("game")
        ctx = {"game": game, "quiz": game.quiz if game else {"title": "Kviss"},
               "game_name": game.name if game else "Kviss", "newer": None, "newer_poll": None}
        if game and request.endpoint in NEWER_GAME_PAGES:
            ctx["newer"], ctx["newer_poll"] = newer_game(game), url_for("newer_game_banner")
        return ctx

    def newer_game(game):
        latest = kviss.latest()
        return latest if latest and latest.id > game.id else None

    def form(model):
        """The posted form, validated by a schemas.py model. Bad values (only possible with a
        hand-made request, the pages never send them) get a 400."""
        try:
            return parse_form(model, request.form.to_dict())
        except FormError:
            abort(400)

    def current_game(allow_lobby=False):
        """The game in the URL, or abort with a redirect to the landing page if there is no such game."""
        game = g.get("game")
        if game is None:
            abort(redirect(url_for("home")))
        if game.waiting and not allow_lobby:
            abort(redirect(url_for("board")))
        return game

    def to_latest(endpoint):
        """/brett, /vert and /admin without a code: the newest game's page, or the landing page."""
        game = kviss.latest()
        return redirect(url_for(endpoint, code=game.code) if game else url_for("home"))

    # --- landing page and results ------------------------------------------

    @app.get("/")
    def home():
        past = [Game(row) for row in store.games(limit=50, past=True)]
        return render_template("home.html", past=past, version=version, ongoing=kviss.ongoing(),
                               latest=kviss.latest())

    @app.get("/resultat/<code>")
    def results():
        game = g.get("game")
        if game is None:
            abort(404)
        rows = max(len(cat["questions"]) for cat in game.quiz["categories"])
        return render_template("results.html", g=game, rows=rows)

    @app.get("/statistikk")
    def stats_page():
        """Stats across the games that are over, for the players picked in the filter (?spiller=<name>, repeated)."""
        selected = [stats.player_key(name) for name in request.args.getlist("spiller")]
        return render_template("stats.html", s=stats.build(store.past_games(), selected, tz))

    # --- player devices and lobby --------------------------------------------

    def invited_game():
        """The game in a player link. Gone (410) if it has no players' devices, was ended early, or was
        dropped by a new game before anything was scored."""
        game = g.get("game")
        if not game or not game.room or game.ended_at or kviss.get(game.code) is not game:
            abort(410, "Spillet er ikke lenger tilgjengelig.")
        return game

    def device_id(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def device_player(game):
        return game.room["devices"].get(device_id(request.cookies.get("kviss_player", "")))

    @app.route("/spill/<invitation:code>", methods=["GET", "POST"])
    def join():
        submitted = request.form.to_dict() if request.method == "POST" else None
        with kviss.lock:  # don't let a new game drop this one during registration
            game = invited_game()
            with game.lock:
                player = device_player(game)
                if player is None and game.waiting and submitted is not None:
                    try:
                        entry = parse_form(JoinForm, submitted)
                        token = secrets.token_urlsafe(32)
                        game.register(entry.name, device_id(token))
                    except FormError as e:
                        return render_template("player.html", error=str(e), limit=MAX_NAME), 400
                    response = redirect(url_for("join"))
                    response.set_cookie("kviss_player", token, httponly=True, samesite="Lax", path="/spill")
                    return response
        if player is not None:
            return render_template("player.html", player=game.quiz["players"][player])
        if not game.waiting:
            return render_template("player.html", closed=True), 403
        return render_template("player.html", limit=MAX_NAME)

    @app.get("/spill/<invitation:code>/status")
    def player_status():
        game = invited_game()
        with game.lock:
            player = device_player(game)
            if player is None:
                abort(403)
            return jsonify(game.buzz_status(player))

    @app.post("/spill/<invitation:code>/buzz")
    def buzz():
        game = invited_game()
        player = device_player(game)
        if player is None:
            abort(403)
        return jsonify(game.buzz(player, request.form.get("turn")))

    @app.post("/spill/<invitation:code>/finale")
    def player_final():
        game = invited_game()
        player = device_player(game)
        if player is None:
            abort(403)
        try:
            game.submit_final(player, parse_form(FinalEntryForm, request.form.to_dict()))
        except FormError as e:
            return render_template("player.html", player=game.quiz["players"][player], error=str(e)), 400
        return redirect(url_for("join"))

    @app.post("/brett/<code>/start")
    def start_board():
        with kviss.lock:
            game = current_game(allow_lobby=True)
            with game.lock:
                if game.waiting and game.quiz["players"]:
                    game.room["open"] = False
                    game._save()
        return redirect(url_for("board"))

    @app.get("/brett/<code>/live")
    def board_live():
        game = current_game(allow_lobby=True)
        if not game.room:
            abort(404)
        with game.lock:
            if game.waiting:
                return jsonify(players=game.quiz["players"])
            if game.device_final() and game.final_on():
                return jsonify(phase=game.final_phase(), ready=game.final_ready(),
                               sent=[p for p in game.final_players() if game.final_sent(p)])
            name = game.quiz["players"][game.buzzer] if game.buzzer is not None else None
            return jsonify(turn=game.turn, first=game.buzzer, name=name, revealed=game.revealed)

    # --- the game on the TV --------------------------------------------------

    @app.get("/brett")
    def latest_board():
        return to_latest("board")

    @app.get("/brett/<code>/nyere")
    def newer_game_banner():
        """Polled by app.js on the host pages: the banner for a newer game, or 204 while there is none."""
        newer = newer_game(current_game(allow_lobby=True))
        if newer is None:
            return Response(status=204)
        return jsonify(name=newer.name, url=url_for("board", code=newer.code))

    @app.get("/brett/<code>")
    def board():
        game = current_game(allow_lobby=True)
        if game.waiting:
            scheme = "https" if request.headers.get("X-Forwarded-Proto") == "https" else request.scheme
            link = url_for("join", _external=True, _scheme=scheme)
            qr = segno.make_qr(link).png_data_uri(scale=6)
            return render_template("lobby.html", link=link, qr=qr)
        game.set_current(None)
        if game.is_over():
            return render_template("final.html", ranking=game.standings())
        if game.final_on():
            return render_template("final_round.html")
        cats = game.quiz["categories"]
        rows = max(len(cat["questions"]) for cat in cats)
        return render_template("board.html", rows=rows)

    # Final Jeopardy: the board shows it once it is empty. The host moves it on step by step.

    @app.post("/brett/<code>/finale/sporsmal")
    def final_question():
        current_game().show_final_question()
        return redirect(url_for("board"))

    @app.post("/brett/<code>/finale/lever/<int:player>")
    def host_final_entry(player):
        game = current_game()
        from_host = request.args.get("view") == "host"
        if not game.device_final() or not game.final_on():
            if from_host:
                return redirect(url_for("host"))
            abort(400)
        try:
            game.submit_final(player, parse_form(FinalEntryForm, request.form.to_dict()), host=True)
        except FormError as e:
            if from_host:
                return render_template("host.html", error=str(e), **host_context()), 400
            return render_template("final_round.html", error=str(e)), 400
        return redirect(url_for("host" if from_host else "board"))

    @app.post("/brett/<code>/finale/vis/<int:player>")
    def reveal_final(player):
        current_game().reveal_final(player)
        return redirect(url_for("board"))

    @app.post("/brett/<code>/finale/innsats")
    def final_bets():
        current_game().start_final_bets()
        return redirect(url_for("board"))

    @app.post("/brett/<code>/finale/vis-svar")
    def final_answer():
        game = current_game()
        wagers = {}
        for p in range(len(game.quiz["players"])):
            try:
                wagers[p] = int(request.form[f"wager-{p}"])
            except (KeyError, ValueError):
                pass  # set_final_wagers names the first team without a (valid) bet
        error = game.set_final_wagers(wagers)
        if error:
            return render_template("final_round.html", error=error, form=request.form), 400
        return redirect(url_for("board"))

    @app.post("/brett/<code>/finale/svar")
    def final_judge():
        verdict = form(FinalJudgeForm)
        current_game().judge_final(verdict.player, verdict.result == "correct")
        return redirect(url_for("board"))

    @app.post("/brett/<code>/finale/ferdig")
    def final_done():
        current_game().finish_final()
        return redirect(url_for("board"))

    @app.get("/brett/<code>/q/<int:c>/<int:r>")
    def question(c, r):
        game = current_game()
        q = game.question(c, r)
        if q is None:
            abort(404)
        # ?test=1: the admin page's music check. It shows the question without judge buttons
        # and without giving away a Daily Double.
        test = request.args.get("test") == "1"
        reveal = request.args.get("reveal") == "1" or game.is_used(c, r)
        game.set_current(c, r, test, reveal)
        category = game.quiz["categories"][c]["name"]
        if game.is_daily_double(c, r) and game.wager(c, r) is None and not game.is_used(c, r) and not test:
            return render_template("daily_double.html", c=c, r=r, q=q, category=category)
        return render_template("question.html", c=c, r=r, q=q, category=category,
                               reveal=reveal or game.revealed, test=test)

    @app.post("/brett/<code>/q/<int:c>/<int:r>/wager")
    def wager(c, r):
        game = current_game()
        q = game.question(c, r)
        if q is None:
            abort(404)
        try:
            bet = parse_form(WagerForm, request.form.to_dict())
            error = game.place_wager(c, r, bet.player, bet.amount)
        except FormError as e:
            error = str(e)
        if error:
            return render_template("daily_double.html", c=c, r=r, q=q, error=error,
                                   category=game.quiz["categories"][c]["name"], form=request.form), 400
        return redirect(url_for("question", c=c, r=r))

    @app.post("/brett/<code>/q/<int:c>/<int:r>/judge")
    def judge(c, r):
        game = current_game()
        if game.question(c, r) is None:
            abort(404)
        verdict = form(JudgeForm)
        if game.judge(c, r, verdict.player, verdict.result, verdict.turn):
            return redirect(url_for("board"))
        # Keep the answer visible if it was already revealed when the host judged.
        reveal = {"reveal": "1"} if verdict.reveal else {}
        return redirect(url_for("question", c=c, r=r, **reveal))

    @app.get("/brett/<code>/regler")
    def rules():
        game = current_game()
        values = [q["value"] for cat in game.quiz["categories"] for q in cat["questions"]]
        return render_template("rules.html", values=values)

    # Host view follows the TV live and can fill in missing device entries in the final.
    def host_context():
        game = current_game(allow_lobby=True)
        ctx = {"current": None, "version": game.version}
        if game and game.current:
            c, r, test = game.current
            ctx["current"] = {
                "c": c, "r": r, "q": game.question(c, r),
                # The TV shows the Daily Double as soon as the tile is opened, so the host may see it too.
                "daily_double": game.is_daily_double(c, r) and not test, "wager": game.wager(c, r),
                "category": game.quiz["categories"][c]["name"],
                "wrong": [game.quiz["players"][p] for p in game.wrong_players(c, r)],
                "used": game.is_used(c, r), "winner": game.winner(c, r),
                "buzzer": game.buzzer,
            }
        return ctx

    @app.get("/vert")
    def latest_host():
        return to_latest("host")

    @app.get("/vert/<code>")
    def host():
        return render_template("host.html", **host_context())

    @app.get("/vert/<code>/panel")
    def host_panel():
        # Polled by app.js. 204 = nothing changed since the version the page already shows.
        ctx = host_context()
        if request.args.get("v") == str(ctx["version"]):
            return Response(status=204)
        resp = Response(render_template("_host_panel.html", **ctx))
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/media/<code>/<path:name>")
    def media(name):
        # Only files the game's quiz refers to; send_from_directory also refuses paths
        # outside the folder. It answers Range requests, which Safari needs to play and seek audio.
        # Behind the password like the board: the players' phones never load these (nor the final's pictures).
        game = g.get("game")
        if game is None or name not in game.media_files:
            abort(404)
        return send_from_directory(kviss.media_dir, name)

    # --- starting a game ---------------------------------------------------

    @app.get("/nytt")
    def new_game():
        return render_template("new_game.html", quizzes=store.quizzes())

    @app.route("/nytt/<slug>", methods=["GET", "POST"])
    def new_game_players(slug):
        chosen = store.quiz(slug)
        if chosen is None:
            abort(404)
        if request.method == "GET":
            players = chosen["players"] or store.last_players()
            name = f"{chosen['title']} · {datetime.now(tz):%d.%m.%Y}"  # a suggestion the host can change
            return render_template("new_game_players.html", chosen=chosen, name=name, players="\n".join(players),
                                   with_final=False, final_seconds=store.last_final_seconds() or FINAL_SECONDS)
        try:
            entry = parse_form(NewGameForm, request.form.to_dict())
            if entry.daily_doubles > chosen["questions"]:
                raise FormError(f"Kvissen har bare {chosen['questions']} spørsmål, så det kan ikke være flere "
                                "Dagens dobbel enn det.")
        except FormError as e:
            return render_template("new_game_players.html", chosen=chosen, name=request.form.get("name", "").strip(),
                                   players=request.form.get("players", "").strip(), error=str(e),
                                   dynamic=request.form.get("dynamic") == "yes",
                                   daily_double=request.form.get("daily_double") == "yes",
                                   daily_doubles=request.form.get("daily_doubles", "1"),
                                   with_final=request.form.get("final") == "yes",
                                   final_seconds=request.form.get("final_seconds", FINAL_SECONDS)), 400
        game = kviss.start(slug, entry.players, entry.name, entry.daily_doubles, entry.final_seconds, entry.dynamic)
        if game is None:
            abort(404)  # deleted in the meantime
        return redirect(url_for("board", code=game.code))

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
            quiz = validate_quiz(data, kviss.media_dir)
        except ConfigError as e:
            result["problems"] = e.problems
            return result
        result["created"] = store.save_quiz(quiz)
        result["quiz"] = store.quiz(quiz["slug"])
        return result

    @app.route("/last-opp", methods=["GET", "POST"])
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
    # static/builder.js keeps drafts in the browser's localStorage while they are being written,
    # and posts the finished quiz here as JSON. It is checked exactly like an upload.

    def downloadable(q):
        """A stored quiz as it can be uploaded again."""
        return {k: q[k] for k in ("slug", "title", "players", "categories", "final") if k in q}

    @app.get("/lag")
    def build_quiz():
        return render_template("builder.html", quizzes=store.quizzes(), source=None, audio_max_mb=MAX_AUDIO_MB,
                               image_max_mb=MAX_IMAGE_MB)

    @app.get("/lag/<slug>")
    def edit_quiz(slug):
        q = store.quiz(slug)
        if q is None:
            abort(404)
        return render_template("builder.html", quizzes=store.quizzes(), source=downloadable(q), audio_max_mb=MAX_AUDIO_MB,
                               image_max_mb=MAX_IMAGE_MB)

    @app.get("/lag/lyd/<path:name>")
    def preview_audio(name):
        """Any audio file in the media folder, so the builder can test a clip before the quiz is saved.
        /media/ only serves the files of the game in its URL. send_from_directory refuses paths outside the folder."""
        if Path(name).suffix.lower() not in AUDIO_TYPES:
            abort(404)
        return send_from_directory(kviss.media_dir, name)

    @app.get("/lag/bilde/<path:name>")
    def preview_image(name):
        """Any picture in the media folder, for the builder's preview (see preview_audio)."""
        if Path(name).suffix.lower() not in IMAGE_TYPES:
            abort(404)
        return send_from_directory(kviss.media_dir, name)

    def prepare_any(path):
        """For the media page, which takes both: audio as it is, anything else as a picture."""
        try:
            return audio.sniff(path)
        except AudioError:
            if path.stat().st_size > MAX_IMAGE_UPLOAD:
                raise FileTooLarge(MAX_IMAGE_UPLOAD) from None
            try:
                return images.prepare(path)
            except images.ImageError:
                raise MediaError("Filen er verken en lydfil eller et bilde kviss kan bruke. Bruk MP3, M4A/MP4 (AAC), "
                                 "AAC eller WAV, eller JPEG, PNG, WebP eller GIF.") from None

    def upload_json(max_size, choose, **options):
        """One file (form field "file"), saved in the media folder with save_upload(**options).

        201 {"file": the name for the quiz, "format", "reused": false}, or 200 with reused true when the same file
        is already there. 400/413 {"error": message for the user}. Only these routes accept bodies over 1 MB;
        what a file is, is decided from its contents (audio.py, images.py).
        """
        request.max_content_length = max_size + 64 * 1024  # room for the multipart headers
        try:
            upload = request.files.get("file")
        except RequestEntityTooLarge:
            return jsonify(error=str(FileTooLarge(max_size))), 413
        if upload is None or not upload.filename:
            return jsonify(error=choose), 400
        try:
            name, fmt, reused = save_upload(upload.stream, upload.filename, kviss.media_dir, max_size, media_max,
                                            **options)
        except MediaError as e:
            return jsonify(error=str(e)), 413 if isinstance(e, FileTooLarge) else 400
        return jsonify(file=name, format=fmt.label, reused=reused), 200 if reused else 201

    @app.post("/lag/lyd")
    def upload_audio():
        """An audio file from the builder's upload button, for a question's "audio" field (see upload_json)."""
        return upload_json(MAX_AUDIO_UPLOAD, "Velg en lydfil.")

    @app.post("/lag/bilde")
    def upload_image():
        """A picture from the builder, for an "image" or "answer_image" field: converted by images.prepare
        (turned upright, scaled down, metadata such as GPS positions removed) before it is stored."""
        return upload_json(MAX_IMAGE_UPLOAD, "Velg et bilde.", prepare=images.prepare, fallback="bilde")

    @app.post("/mediefiler/fil")
    def upload_media():
        """One file from the media page's script, audio or a picture."""
        return upload_json(MAX_AUDIO_UPLOAD, "Velg en fil.", prepare=prepare_any, fallback="fil")

    # --- the audio files and pictures in the media folder -------------------------
    # /mediefiler lists them with the quizzes that use them, and uploads, renames and deletes them. A file the
    # game in progress uses can't be renamed or deleted (the game has its own copy of the quiz), and one a
    # stored quiz uses can't be deleted; renaming it updates those quizzes. kviss.lock keeps a game from
    # starting halfway through.

    def media_files():
        """Every audio file and picture, with its size, date and what uses it, and the totals for the page."""
        used_by = {}
        for q in store.quizzes():
            for name in quiz_media(q):
                used_by.setdefault(name, []).append(q)
        in_play = kviss.ongoing_media()
        files = []
        for name in audio.media_files(kviss.media_dir):
            stat = (kviss.media_dir / name).stat()
            kind = "image" if Path(name).suffix.lower() in IMAGE_TYPES else "audio"
            files.append({"name": name, "stem": Path(name).stem, "size": stat.st_size, "kind": kind,
                          "modified": datetime.fromtimestamp(stat.st_mtime, UTC).isoformat(),
                          "quizzes": used_by.get(name, []), "in_play": name in in_play})
        for f in files:
            f["unused"] = not f["quizzes"] and not f["in_play"]
        total = sum(f["size"] for f in files)
        try:
            free = shutil.disk_usage(kviss.media_dir if kviss.media_dir.is_dir() else kviss.media_dir.parent).free
        except OSError:
            free = None
        return files, {"total": total, "free": free, "max": media_max}

    def media_page(status=200, **ctx):
        files, usage = media_files()
        return render_template("media.html", files=files, usage=usage, audio_max_mb=MAX_AUDIO_MB,
                               image_max_mb=MAX_IMAGE_MB,
                               size_text=size_text, **ctx), status

    def media_file(files, name):
        """The listed file with this name, or None: only names from the listing are acted on, so a hand-made
        request can't point outside the folder or at another kind of file."""
        return next((f for f in files if f["name"] == name), None)

    def file_list(kind):
        """[{"name", "size", "modified", "quizzes": [titles of the stored quizzes that use it]}], by name."""
        files, _ = media_files()
        return jsonify(sorted(({"name": f["name"], "size": f["size"], "modified": f["modified"],
                                "quizzes": [q["title"] for q in f["quizzes"]]} for f in files if f["kind"] == kind),
                              key=lambda f: f["name"].casefold()))

    @app.get("/lag/lyd")
    def list_audio():
        """The audio files in the media folder, for the builder's file picker."""
        return file_list("audio")

    @app.get("/lag/bilde")
    def list_images():
        """The pictures in the media folder, for the builder's picture fields."""
        return file_list("image")

    @app.get("/lydfiler")
    def old_media_list():
        return redirect(url_for("media_list"), 301)  # the page's name before it also had pictures

    @app.get("/mediefiler")
    def media_list():
        return media_page()

    @app.post("/mediefiler")
    def media_upload():
        """Upload without JavaScript: one or more files in one request (the page's script sends them one at
        a time to /mediefiler/fil instead, with progress)."""
        request.max_content_length = MAX_AUDIO_UPLOAD + 64 * 1024
        try:
            uploads = [f for f in request.files.getlist("files") if f.filename]
        except RequestEntityTooLarge:
            return media_page(413, error=f"Filene er for store til sammen (maks {MAX_AUDIO_MB} MB om gangen uten "
                                         "JavaScript). Last opp én og én.")
        if not uploads:
            return media_page(400, error="Velg minst én fil.")
        results = []
        for upload in uploads:
            try:
                name, fmt, reused = save_upload(upload.stream, upload.filename, kviss.media_dir, MAX_AUDIO_UPLOAD,
                                                media_max, prepare=prepare_any, fallback="fil")
                results.append({"file": upload.filename, "name": name, "format": fmt.label, "reused": reused})
            except MediaError as e:
                results.append({"file": upload.filename, "error": str(e)})
        return media_page(400 if all("error" in r for r in results) else 200, results=results)

    def delete_media(name):
        """Delete a listed file no stored quiz or game in progress uses. Returns the file's entry, or raises
        LookupError (no such file) or MediaInUse. Used by the media page and by Claude (mcp_server.py)."""
        with kviss.lock:
            files, _ = media_files()
            f = media_file(files, name)
            if f is None:
                raise LookupError(name)
            if not f["unused"]:
                raise MediaInUse(f)
            (kviss.media_dir / f["name"]).unlink(missing_ok=True)
        return f

    @app.post("/mediefiler/slett")
    def media_delete():
        try:
            f = delete_media(request.form.get("name", ""))
        except LookupError:
            return media_page(404, error="Fant ikke den filen. Er den allerede slettet?")
        except MediaInUse as e:
            return media_page(409, error=f"«{e.file['name']}» er i bruk og kan ikke slettes.")
        return media_page(notice=f"Slettet «{f['name']}».")

    @app.post("/mediefiler/nytt-navn")
    def media_rename():
        new_name = request.form.get("new_name", "")[:200]
        with kviss.lock:
            files, _ = media_files()
            f = media_file(files, request.form.get("name", ""))
            if f is None:
                return media_page(404, error="Fant ikke den filen. Er den slettet eller har fått nytt navn?")
            if f["in_play"]:
                return media_page(409, error=f"«{f['name']}» brukes i et spill som pågår, og kan ikke få nytt navn "
                                             "før spillet er ferdig eller avsluttet.")
            try:
                new = audio.rename(kviss.media_dir, f["name"], new_name)
            except MediaError as e:
                return media_page(400, error=str(e))
            if new == f["name"]:
                return media_page(notice=f"«{new}» har allerede det navnet.")
            try:
                changed = store.rename_media(f["name"], new)
            except Exception:
                os.replace(kviss.media_dir / new, kviss.media_dir / f["name"])  # keep file and quizzes in step
                raise
        updated = f" Oppdaterte {', '.join(changed)}." if changed else ""
        return media_page(notice=f"«{f['name']}» heter nå «{new}».{updated}")

    @app.post("/mediefiler/rydd")
    def media_clean():
        """Delete the files no quiz uses. First post: the page asks, listing them. With confirm=yes: deletes
        the files it listed that are still unused (a file put to use in the meantime is kept)."""
        with kviss.lock:
            files, _ = media_files()
            unused = [f for f in files if f["unused"]]
            if request.form.get("confirm") != "yes":
                if not unused:
                    return media_page(notice="Alle lydfilene er i bruk. Ingenting å rydde.")
                return media_page(clean=unused)
            chosen = set(request.form.getlist("names"))
            deleted = [f for f in unused if f["name"] in chosen]
            for f in deleted:
                (kviss.media_dir / f["name"]).unlink(missing_ok=True)
        if not deleted:
            return media_page(notice="Ingen filer ble slettet.")
        size = size_text(sum(f["size"] for f in deleted))
        return media_page(notice=f"Slettet {len(deleted)} {'fil' if len(deleted) == 1 else 'filer'} ({size}).")

    @app.post("/lag")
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
            quiz = validate_quiz(body.get("quiz"), kviss.media_dir)
        except ConfigError as e:
            return jsonify(error=str(e), problems=[{"message": m, "location": loc}
                                                   for m, loc in zip(e.problems, e.locations)]), 400
        existing = store.quiz(quiz["slug"])
        if existing and quiz["slug"] != body.get("replaces") and body.get("overwrite") is not True:
            return jsonify(error=f"a quiz with the slug {quiz['slug']!r} already exists",
                           conflict={"slug": existing["slug"], "title": existing["title"]}), 409
        created = store.save_quiz(quiz)
        return jsonify(slug=quiz["slug"], title=quiz["title"], created=created,
                       start=url_for("new_game_players", slug=quiz["slug"]),
                       edit=url_for("edit_quiz", slug=quiz["slug"])), 201 if created else 200

    # --- admin -------------------------------------------------------------

    @app.get("/admin")
    def latest_admin():
        game = kviss.latest()
        if game:
            return redirect(url_for("admin", code=game.code))
        return render_template("admin.html", past=[])

    @app.get("/admin/<code>")
    def admin():
        current_game(allow_lobby=True)
        past = [Game(row) for row in store.games()]
        return render_template("admin.html", past=past)

    @app.post("/brett/<code>/adjust")
    def adjust():
        change = form(AdjustForm)
        current_game().adjust(change.player, change.delta)
        return redirect(url_for("admin"))

    @app.post("/brett/<code>/undo")
    def undo():
        game = current_game()
        target = form(UndoForm).next
        game.undo()
        return redirect(url_for(target))

    @app.post("/brett/<code>/reset")
    def reset():
        game = current_game()
        form(ConfirmForm)
        game.reset()
        return redirect(url_for("board"))

    @app.post("/brett/<code>/avslutt")
    def end_game():
        """End a game in progress without starting a new one. It moves to the history."""
        game = current_game(allow_lobby=True)
        form(ConfirmForm)
        kviss.end(game)
        return redirect(url_for("results"))

    # --- JSON API for the quiz library ---------------------------------------
    # Same password as the rest of the app; anything beyond that is up to the proxy in front.

    def api_error(message, status):
        return jsonify(error=message), status

    def summary(q):
        return {"slug": q["slug"], "title": q["title"], "categories": len(q["categories"]),
                "questions": q["questions"], "music": q["music"], "pictures": q["pictures"], "players": q["players"],
                "updated_at": q["updated_at"], "plays": q["plays"], "last_played": q["last_played"]}

    @app.get("/api/quizzes")
    def api_quizzes():
        return jsonify([summary(q) for q in store.quizzes()])

    @app.post("/api/quizzes")
    def api_save_quiz():
        try:
            data = json.loads(request.get_data())
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            return api_error(f"invalid JSON: {e}", 400)
        except RecursionError:
            return api_error("invalid JSON: nested too deeply", 400)
        try:
            quiz = validate_quiz(data, kviss.media_dir)
        except ConfigError as e:
            return jsonify(error=str(e), problems=e.problems), 400
        created = store.save_quiz(quiz)
        body = {**summary(store.quiz(quiz["slug"])), "created": created}
        return jsonify(body), 201 if created else 200

    @app.get("/api/quizzes/<slug>")
    def api_quiz(slug):
        # The quiz exactly as it can be uploaded again: download, edit, re-upload.
        q = store.quiz(slug)
        if q is None:
            return api_error(f"no quiz {slug!r}", 404)
        return jsonify(downloadable(q))

    @app.delete("/api/quizzes/<slug>")
    def api_delete_quiz(slug):
        if not store.delete_quiz(slug):
            return api_error(f"no quiz {slug!r}", 404)
        return Response(status=204)

    # --- MCP endpoint for Claude (mcp_server.py, docs/claude.md) --------------------------------------
    # Off unless configured. Tokens come from an outside OAuth server (Authelia); the host password isn't used.

    if mcp is not None:
        verifier = mcp
        app.logger.setLevel(logging.INFO)  # every save and delete through /mcp is logged, with who made it
        mcp_media = mcp_server.MediaLibrary(
            folder=kviss.media_dir,
            files=lambda: media_files()[0],
            save=lambda stream, filename: save_upload(stream, filename, kviss.media_dir, MAX_AUDIO_UPLOAD, media_max,
                                                      prepare=prepare_any, fallback="fil"),
            delete=delete_media,
            user_agent=f"kviss/{version} (+https://github.com/sonhal/kviss)")
        mcp_handler = mcp_server.Server(
            mcp_server.QuizTools(store, mcp_media, validate_quiz, downloadable, summary),
            version=version, log=app.logger)

        def mcp_unauthorized(e):
            challenge = f'Bearer resource_metadata="{verifier.metadata_url}"'
            if e.error:
                description = str(e).replace('"', "'")
                challenge += f', error="{e.error}", error_description="{description}"'
            body = {"error": e.error or "unauthorized", "error_description": str(e)}
            return jsonify(body), 401, {"WWW-Authenticate": challenge}

        @app.get("/.well-known/oauth-protected-resource", endpoint="mcp_metadata")
        @app.get("/.well-known/oauth-protected-resource/mcp", endpoint="mcp_metadata")
        def mcp_metadata():
            return jsonify(verifier.metadata())

        @app.route("/mcp", methods=["GET", "POST", "DELETE"], endpoint="mcp")
        def mcp_endpoint():
            try:
                claims = verifier.verify(request.headers.get("Authorization"))
            except mcp_server.AuthError as e:
                return mcp_unauthorized(e)
            except mcp_server.KeysUnavailable as e:
                app.logger.error("MCP: %s", e)
                return api_error("can't check tokens right now: the authorization server didn't answer", 503)
            if request.method != "POST":
                # Stateless: no event stream to GET and no session to DELETE (MCP's Streamable HTTP allows this).
                return Response(status=405, headers={"Allow": "POST"})
            version = request.headers.get("MCP-Protocol-Version")
            if version is not None and version not in mcp_server.PROTOCOL_VERSIONS:
                return api_error(f"unsupported MCP-Protocol-Version {version!r}", 400)
            status, body = mcp_handler.handle(request.get_data(), claims)
            return (jsonify(body), status) if body is not None else Response(status=status)

    return app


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
    create_app().run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", "8000")), debug=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
