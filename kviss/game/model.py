"""The state of one game, typed, and how it is read from and written to the database.

The stored format is the JSON the app has always saved in games.state: board positions as "c-r" strings, player
indexes as strings in the final's dicts, and older games missing keys that were added later. `State.from_json` is
the one place that reads it and fills in what older games lack; `State.to_json` writes it back in the same format,
so a database can be opened by an older kviss again.

Two kinds of state live here:

- `State`: what is saved after every action (scores, the board, the Daily Doubles, the final, the undo history,
  the players' devices).
- `Live`: what only exists while the server runs (the question on the TV, the open buzzer turn, who buzzed). It is
  not saved and not undoable; a restart starts on the board.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

type Player = int
"""A player's index in the game's list of names."""

type Quiz = dict[str, Any]
"""A validated quiz (schemas.parse_quiz), frozen for the game. quiz["players"] is the game's list of names."""

type FinalPhase = Literal["category", "question", "bets", "answer", "done"]
type Verdict = Literal["correct", "wrong", "nobody"]


@dataclass(frozen=True, order=True)
class Tile:
    """A position on the board: category c, row r (both from 0)."""

    c: int
    r: int

    @property
    def key(self) -> str:
        """The stored form, "c-r"."""
        return f"{self.c}-{self.r}"

    @classmethod
    def parse(cls, key: str) -> Tile:
        c, r = key.split("-")
        return cls(int(c), int(r))


@dataclass
class Wager:
    """The bet on a Daily Double."""

    player: Player
    amount: int


@dataclass(frozen=True)
class BuzzTime:
    """Who buzzed first on a question, and how long after it showed."""

    player: Player
    ms: int


@dataclass(frozen=True)
class Pin:
    """A place on the map, in degrees."""

    lat: float
    lng: float


@dataclass
class Final:
    """Final Jeopardy. It goes through these phases once the board is empty:
    category (wagers) -> question (timed answers) -> bets (paper games only, the host types in the wagers)
    -> answer (reveal and judge) -> done (podium)."""

    seconds: int  # the countdown
    phase: FinalPhase = "category"
    order: list[Player] = field(default_factory=list)  # who plays, lowest score first; set when the question shows
    wagers: dict[Player, int] = field(default_factory=dict)
    results: dict[Player, bool] = field(default_factory=dict)  # True right, False wrong
    question_at: str | None = None  # ISO time the question was shown, so a reload doesn't restart the countdown
    # Played on the players' devices: their typed answers. None for a final on paper (the host types in the bets).
    answers: dict[Player, str] | None = None
    revealed: Player | None = None  # devices: whose entry the TV shows before it is judged

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Final:
        answers = data.get("answers")
        return cls(
            seconds=data.get("seconds", 0),
            phase=data["phase"],
            order=list(data.get("order", [])),
            wagers={int(p): w for p, w in data.get("wagers", {}).items()},
            results={int(p): ok for p, ok in data.get("results", {}).items()},
            question_at=data.get("question_at"),
            answers=None if answers is None else {int(p): a for p, a in answers.items()},
            revealed=data.get("revealed"),
        )

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "seconds": self.seconds, "phase": self.phase, "order": list(self.order),
            "wagers": {str(p): w for p, w in self.wagers.items()},
            "results": {str(p): ok for p, ok in self.results.items()},
            "question_at": self.question_at,
        }
        # Only device finals have these keys; an older kviss tells the two kinds apart by "answers" being there.
        if self.answers is not None:
            data["answers"] = {str(p): a for p, a in self.answers.items()}
        if self.revealed is not None or self.answers is not None:
            data["revealed"] = self.revealed
        return data


@dataclass(frozen=True)
class Invite:
    """A one-time link from the host that moves a player to a new device, until `expires` (ISO time)."""

    player: Player
    expires: str


@dataclass
class Room:
    """Players who join on their own devices. open: the lobby takes new players."""

    open: bool
    devices: dict[str, Player] = field(default_factory=dict)  # sha256 of the device's cookie -> player
    invites: dict[str, Invite] = field(default_factory=dict)  # sha256 of a reconnect link's secret -> its invite

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Room:
        """Games saved before reconnect links existed have no invites."""
        return cls(open=data["open"], devices=dict(data["devices"]),
                   invites={k: Invite(i["player"], i["expires"]) for k, i in data.get("invites", {}).items()})

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {"open": self.open, "devices": dict(self.devices)}
        if self.invites:  # only while a link is out, so other games' rooms look as they always have
            data["invites"] = {k: {"player": i.player, "expires": i.expires} for k, i in self.invites.items()}
        return data


type Actor = str
"""Who did something: "host", "player:<index>", or (later) "agent". Recorded with each undo step."""

HOST: Actor = "host"


def player_actor(player: Player) -> Actor:
    return f"player:{player}"


def actor_player(actor: Actor) -> Player | None:
    """The player an actor is, or None for the host (and anyone else who isn't a player)."""
    kind, _, index = actor.partition(":")
    return int(index) if kind == "player" and index.isdigit() else None


@dataclass
class Snapshot:
    """The state before one step, for undo, and who took that step.

    A field is None when the snapshot didn't record it: games saved before that part of the game existed. Undo
    then leaves that part as it is, as it always has."""

    actor: Actor = HOST
    scores: list[int] | None = None
    used: dict[Tile, Player | None] | None = None
    wrong: dict[Tile, list[Player]] | None = None
    wagers: dict[Tile, Wager] | None = None
    final: Final | None = None
    has_final: bool = False  # whether "final" was recorded (None is a recorded value: no final)
    picker: Player | None = None
    has_picker: bool = False  # whether "picker" was recorded (None is a recorded value: not known)
    buzzes: dict[Tile, BuzzTime] = field(default_factory=dict)  # not recorded means there were none yet
    pins: dict[Tile, dict[Player, Pin]] = field(default_factory=dict)  # the same

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Snapshot:
        return cls(
            actor=data.get("actor", HOST),
            scores=list(data["scores"]) if "scores" in data else None,
            used=_used_from_json(data["used"]) if "used" in data else None,
            wrong=_wrong_from_json(data["wrong"]) if "wrong" in data else None,
            wagers=_wagers_from_json(data["wagers"]) if "wagers" in data else None,
            final=Final.from_json(data["final"]) if data.get("final") else None,
            has_final="final" in data,
            picker=data.get("picker"),
            has_picker="picker" in data,
            buzzes=_buzzes_from_json(data.get("buzzes", {})),
            pins=_pins_from_json(data.get("pins", {})),
        )

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {}
        if self.scores is not None:
            data["scores"] = list(self.scores)
        if self.used is not None:
            data["used"] = _used_to_json(self.used)
        if self.wrong is not None:
            data["wrong"] = _wrong_to_json(self.wrong)
        if self.wagers is not None:
            data["wagers"] = _wagers_to_json(self.wagers)
        if self.has_final:
            data["final"] = self.final.to_json() if self.final else None
        if self.has_picker:
            data["picker"] = self.picker
        if self.buzzes:
            data["buzzes"] = _buzzes_to_json(self.buzzes)
        if self.pins:
            data["pins"] = _pins_to_json(self.pins)
        data["actor"] = self.actor
        return data


@dataclass
class State:
    """Everything about a game that is saved after each action."""

    scores: list[int]
    used: dict[Tile, Player | None] = field(default_factory=dict)  # played tiles -> who was right, or None
    wrong: dict[Tile, list[Player]] = field(default_factory=dict)  # tiles -> who answered wrong, in order
    daily_doubles: list[Tile] = field(default_factory=list)  # hidden until the tile is opened
    wagers: dict[Tile, Wager] = field(default_factory=dict)  # bets on Daily Doubles
    final: Final | None = None  # None: no Final Jeopardy
    history: list[Snapshot] = field(default_factory=list)  # for undo, oldest first
    room: Room | None = None  # None: the host typed in the players
    picker: Player | None = None  # who chooses the next question; None: not known (nobody has answered right yet)
    draw_starter: bool = False  # the game draws who chooses first, when it starts and after a reset
    awards: bool = False  # the game ends with awards (awards.py), after the podium
    awards_shown: int = 0  # how many of them the TV has revealed
    buzzes: dict[Tile, BuzzTime] = field(default_factory=dict)  # players' devices: the first buzz on each question
    # Location questions played on devices -> every pin so far. Those not in `wrong` were right. Where they are is a
    # secret until the tile is in `used`.
    pins: dict[Tile, dict[Player, Pin]] = field(default_factory=dict)

    @classmethod
    def fresh(cls, n_players: int, daily_doubles: list[Tile] | None = None, final_seconds: int = 0) -> State:
        return cls(scores=[0] * n_players, daily_doubles=list(daily_doubles or []),
                   final=Final(final_seconds) if final_seconds else None)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> State:
        """Read a stored state. Games saved before Daily Doubles, the final or devices existed lack those keys."""
        final, room = data.get("final"), data.get("room")
        return cls(
            scores=list(data["scores"]),
            used=_used_from_json(data["used"]),
            wrong=_wrong_from_json(data["wrong"]),
            daily_doubles=[Tile.parse(k) for k in data.get("daily_doubles", [])],
            wagers=_wagers_from_json(data.get("wagers", {})),
            final=Final.from_json(final) if final else None,
            history=[Snapshot.from_json(s) for s in data.get("history", [])],
            room=Room.from_json(room) if room else None,
            picker=data.get("picker"),
            draw_starter=data.get("draw_starter", False),
            awards=data.get("awards", False),
            awards_shown=data.get("awards_shown", 0),
            buzzes=_buzzes_from_json(data.get("buzzes", {})),
            pins=_pins_from_json(data.get("pins", {})),
        )

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "scores": list(self.scores),
            "used": _used_to_json(self.used),
            "wrong": _wrong_to_json(self.wrong),
            "daily_doubles": [t.key for t in self.daily_doubles],
            "wagers": _wagers_to_json(self.wagers),
            "final": self.final.to_json() if self.final else None,
            "history": [s.to_json() for s in self.history],
        }
        if self.room is not None:
            data["room"] = self.room.to_json()
        if self.picker is not None:
            data["picker"] = self.picker
        if self.draw_starter:
            data["draw_starter"] = True
        if self.awards:
            data["awards"] = True
        if self.awards_shown:
            data["awards_shown"] = self.awards_shown
        if self.buzzes:
            data["buzzes"] = _buzzes_to_json(self.buzzes)
        if self.pins:
            data["pins"] = _pins_to_json(self.pins)
        return data

    def snapshot(self, actor: Actor) -> Snapshot:
        """What undo needs to go back to this state, taken before `actor` changes it."""
        return Snapshot(actor=actor, scores=list(self.scores), used=dict(self.used),
                        wrong={t: list(ps) for t, ps in self.wrong.items()},
                        wagers={t: Wager(w.player, w.amount) for t, w in self.wagers.items()},
                        final=copy.deepcopy(self.final), has_final=True, picker=self.picker, has_picker=True,
                        buzzes=dict(self.buzzes), pins={t: dict(pins) for t, pins in self.pins.items()})

    def restore(self, snap: Snapshot) -> None:
        """Go back to a snapshot. Parts it didn't record stay as they are."""
        if snap.scores is not None:
            self.scores = list(snap.scores)
        if snap.used is not None:
            self.used = dict(snap.used)
        if snap.wrong is not None:
            self.wrong = {t: list(ps) for t, ps in snap.wrong.items()}
        if snap.wagers is not None:
            self.wagers = dict(snap.wagers)
        if snap.has_final:
            self.final = copy.deepcopy(snap.final)
        if snap.has_picker:
            self.picker = snap.picker
        self.buzzes = dict(snap.buzzes)
        self.pins = {t: dict(pins) for t, pins in snap.pins.items()}


@dataclass(frozen=True)
class Shown:
    """The question on the TV. test: opened from the admin page's music check, which plays no part in the game."""

    tile: Tile
    test: bool = False


@dataclass
class Live:
    """What the TV shows right now and the buzzer: in memory only, never saved or undone."""

    current: Shown | None = None  # None: the board (or the lobby, the final, the podium)
    turn: str | None = None  # the open buzzer turn's token; a tap must name it, so a late tap can't win another one
    turn_at: datetime | None = None  # when that turn opened
    buzzer: Player | None = None  # who buzzed first in this turn
    buzz_ms: int = 0  # how long after the turn opened
    revealed: bool = False  # the answer to the current question is showing
    pin_step: bool = False  # the last undo step holds this turn's pins, so the next pin belongs to it too


def _used_from_json(data: dict[str, Player | None]) -> dict[Tile, Player | None]:
    return {Tile.parse(k): p for k, p in data.items()}


def _used_to_json(used: dict[Tile, Player | None]) -> dict[str, Player | None]:
    return {t.key: p for t, p in used.items()}


def _wrong_from_json(data: dict[str, list[Player]]) -> dict[Tile, list[Player]]:
    return {Tile.parse(k): list(ps) for k, ps in data.items()}


def _wrong_to_json(wrong: dict[Tile, list[Player]]) -> dict[str, list[Player]]:
    return {t.key: list(ps) for t, ps in wrong.items()}


def _wagers_from_json(data: dict[str, dict[str, int]]) -> dict[Tile, Wager]:
    return {Tile.parse(k): Wager(w["player"], w["amount"]) for k, w in data.items()}


def _wagers_to_json(wagers: dict[Tile, Wager]) -> dict[str, dict[str, int]]:
    return {t.key: {"player": w.player, "amount": w.amount} for t, w in wagers.items()}


def _buzzes_from_json(data: dict[str, dict[str, int]]) -> dict[Tile, BuzzTime]:
    return {Tile.parse(k): BuzzTime(b["player"], b["ms"]) for k, b in data.items()}


def _buzzes_to_json(buzzes: dict[Tile, BuzzTime]) -> dict[str, dict[str, int]]:
    return {t.key: {"player": b.player, "ms": b.ms} for t, b in buzzes.items()}


def _pins_from_json(data: dict[str, dict[str, list[float]]]) -> dict[Tile, dict[Player, Pin]]:
    return {Tile.parse(k): {int(p): Pin(lat, lng) for p, (lat, lng) in pins.items()} for k, pins in data.items()}


def _pins_to_json(pins: dict[Tile, dict[Player, Pin]]) -> dict[str, dict[str, list[float]]]:
    return {t.key: {str(p): [pin.lat, pin.lng] for p, pin in placed.items()} for t, placed in pins.items()}
