"""A game while it is played, and the games in memory.

`Game` holds one game for everyone who opens it: its lock, its live state (the question on the TV, who buzzed) and
its place in the database. Every change goes through `Game.execute`, which applies a command with the rules in
kviss.game and saves the result. The templates read the game through the queries it shares with the rules.
"""

import json
import secrets
import threading
from pathlib import Path

from .game import HOST, Command, Context, GameData, Live, Queries, Stale, State, Tile, apply
from .quizzes import quiz_media
from .store import now


class Game(Queries):
    """One game: a frozen quiz, its players and their progress. Guarded by a lock and saved after every change.

    The lock is reentrant, so a route can hold it around a few reads and a command to make them one step."""

    def __init__(self, row, store=None):
        self.id = row["id"]
        self.code = row["code"]
        self.store = store
        # Templates read the players from quiz.players, as when they lived in the quiz file.
        quiz = {**json.loads(row["quiz"]), "players": json.loads(row["players"])}
        self.data = GameData(quiz, State.from_json(json.loads(row["state"])))
        self.name = row["name"] or quiz["title"]  # games from before names existed: the quiz title
        self.started_at, self.ended_at, self.finished_at = row["started_at"], row["ended_at"], row["finished_at"]
        # Background music, {"playlist" or "video": YouTube ID, "shuffle": bool}, or None.
        # Only the host's browser plays it.
        self.music = json.loads(row["music"]) if row["music"] else None
        self.media_files = quiz_media(quiz)  # the only files /files/games/ serves
        self.lock = threading.RLock()
        self.deleted = False  # set by Kviss.delete, for requests that found the game just before
        # A counter that changes whenever anything a viewer sees changes (the host view polls it).
        self.version = secrets.randbelow(1 << 30)

    # The parts Queries reads, and that templates and routes use: those of the game as it is now.

    @property
    def quiz(self):
        return self.data.quiz

    @quiz.setter
    def quiz(self, value):
        self.data.quiz = value

    @property
    def state(self):
        return self.data.state

    @state.setter
    def state(self, value):
        self.data.state = value

    @property
    def live(self) -> Live:
        return self.data.live

    @live.setter
    def live(self, value: Live):
        self.data.live = value

    @property
    def current(self):
        """The question on the TV, as (c, r, test), or None for the board."""
        shown = self.live.current
        return None if shown is None else (shown.tile.c, shown.tile.r, shown.test)

    @property
    def turn(self):
        return self.live.turn

    @property
    def buzzer(self):
        return self.live.buzzer

    @property
    def revealed(self):
        return self.live.revealed

    def status(self):
        """finished (played to the end), abandoned (replaced by a newer game before that) or ongoing."""
        return "finished" if self.finished_at else "abandoned" if self.ended_at else "ongoing"

    def daily_double_shown(self, tile: Tile):
        """A Daily Double everyone has seen: opened and bet on, played, or left when the game ended.
        Anything that lists tiles uses this, so the others stay a surprise."""
        return self.is_daily_double(tile) and (self.wager(tile) is not None or self.is_used(tile)
                                                or bool(self.ended_at))

    # --- changes -------------------------------------------------------------

    def execute(self, command: Command, actor=HOST):
        """Apply a command sent by `actor` and save the result. Raises kviss.game.CommandError if it isn't applied,
        and leaves the game as it was."""
        with self.lock:
            if self.deleted:  # saving could overwrite a newer game, which may have got its id
                raise Stale()
            old = self.data
            new = apply(old, command, Context(actor=actor))
            players_changed = new.players != old.players
            if new.state != old.state or players_changed:
                self._save(new, players=new.players if players_changed else None)
            elif new.live != old.live:
                self.version += 1
            self.data = new

    def _save(self, new: GameData, players=None):
        # Finished when the winner is announced, and unfinished again if undo or reset takes that back.
        finished_at = (self.finished_at or now()) if new.is_over() else None
        self.store.save_state(self.id, new.state, finished_at, players)
        self.finished_at = finished_at
        self.version += 1


class Kviss:
    """The quiz library, and the games, each at its own code. A game is loaded the first time it is
    opened and then kept, so everyone who opens it shares one Game: its lock, and the live state the
    database doesn't have (the question on the TV, who buzzed)."""

    def __init__(self, store, media_dir):
        self.store = store
        self.media_dir = Path(media_dir)
        self.lock = threading.Lock()  # starting, ending and deleting games, joining, renaming audio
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

    def start(self, slug, players, name=None, daily_doubles=0, final_seconds=0, dynamic=False,
              music=None, draw_starter=False, awards=False):
        with self.lock:
            row = self.store.start_game(slug, players, name, daily_doubles, final_seconds, dynamic, music,
                                        draw_starter, awards)
            if row is None:
                return None
            with self._loading:
                game = self._loaded[row["code"]] = Game(row, self.store)
            self.latest_code = game.code
            return game

    def end(self, game):
        """Avslutt: end a game in progress early. It stays in the history and can still be opened."""
        with self.lock:
            if game.deleted:
                return
            stamp = self.store.end_game(game.id)
            if stamp:
                game.ended_at = stamp

    def delete(self, game):
        """Slett: remove a game for good, in progress or over, as if it was never started."""
        with self.lock, game.lock:
            if game.deleted:
                return
            with self._loading:  # so that nobody loads it again between the two
                self.store.delete_game(game.id)
                self._loaded.pop(game.code, None)
            game.deleted = True
            row = self.store.latest_game()
            self.latest_code = row["code"] if row else None

    def ongoing(self):
        """The games in progress, newest first."""
        return [game for game in map(self.get, self.store.ongoing_codes()) if game]

    def ongoing_media(self):
        """The audio files and pictures of the games in progress, which must keep their names."""
        return {name for game in self.ongoing() for name in game.media_files}
