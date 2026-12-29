"""The rules of the game: what a game looks like (queries), what a command does to it (`apply`), and what may be
done next (`allowed_actions`).

Nothing here touches Flask, the database or the clock directly: `apply` takes the game and a command and returns a new
game, and the time, the random source and the buzzer-turn tokens come in through `Context`. So a rule can be tested
by giving `apply` a game and a command and looking at the result.
"""

from __future__ import annotations

import copy
import math
import random
import secrets
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from schemas import MAX_PLAYERS, MIN_WAGER

from .awards import Award, awards
from .commands import (
    AdjustScore,
    Buzz,
    CloseLobby,
    Command,
    ConnectDevice,
    FinishFinal,
    InviteDevice,
    Judge,
    JudgeFinal,
    PlacePin,
    PlaceWager,
    Register,
    Reset,
    RevealAward,
    RevealFinal,
    RevealPins,
    SetFinalWagers,
    Show,
    ShowFinalQuestion,
    StartFinalBets,
    SubmitFinal,
    Undo,
)
from .model import (
    HOST,
    Actor,
    BuzzTime,
    Final,
    FinalPhase,
    Invite,
    Live,
    Pin,
    Player,
    Quiz,
    Room,
    Shown,
    State,
    Tile,
    Wager,
    actor_player,
)

GUEST: Actor = "guest"
"""A device that hasn't joined the game: it may only register, or take over a player with the host's link."""

INVITE_MINUTES = 10
"""How long a reconnect link works."""

EARTH_RADIUS_KM = 6371.0

UNDO_LIMIT = 50
"""Undo steps kept per game."""


# --- errors --------------------------------------------------------------------------


class CommandError(Exception):
    """A command that wasn't applied. The game is unchanged."""


class Refused(CommandError):
    """Not allowed, with a message for whoever sent it (in Norwegian, as the pages show it)."""


class Stale(CommandError):
    """Nothing to do: the game has moved on (a double tap, a late tap, another phase). The page that sent it
    shows what happened instead, so there is no message."""


class Forbidden(CommandError):
    """This actor may never send this command (a device acting for another player, a player acting as host)."""


# --- context ---------------------------------------------------------------------------


def _token() -> str:
    return secrets.token_urlsafe(12)


@dataclass
class Context:
    """Everything `apply` needs from outside the game: who acts, the time, and where randomness comes from."""

    actor: Actor = HOST
    now: datetime = field(default_factory=lambda: datetime.now(UTC))
    # Where Reset hides the Daily Doubles, and who is drawn to choose first.
    rng: random.Random = field(default_factory=secrets.SystemRandom)
    token: Callable[[], str] = _token  # a new buzzer turn's token


# --- a new game ----------------------------------------------------------------------------


def pick_daily_doubles(quiz: Quiz, count: int, rng: random.Random | None = None) -> list[Tile]:
    """Hide Daily Doubles on `count` random tiles. Like on the TV show, no two share a category unless there are
    more Daily Doubles than categories.

    By default uses the system's random source, so nobody (not even the host) can work out where they are."""
    rng = rng or secrets.SystemRandom()
    tiles = [Tile(c, r) for c, cat in enumerate(quiz["categories"]) for r in range(len(cat["questions"]))]
    rng.shuffle(tiles)
    picked: list[Tile] = []
    categories: set[int] = set()
    for tile in tiles:  # one per category first ...
        if len(picked) < count and tile.c not in categories:
            picked.append(tile)
            categories.add(tile.c)
    for tile in tiles:  # ... then fill up if there are more Daily Doubles than categories
        if len(picked) < count and tile not in picked:
            picked.append(tile)
    return sorted(picked)


def new_state(quiz: Quiz, n_players: int, daily_doubles: int = 0, final_seconds: int = 0,
              dynamic: bool = False, draw_starter: bool = False, rng: random.Random | None = None,
              awards: bool = False) -> State:
    """The state of a game that is about to start. The final is only played if the quiz has a final question.
    dynamic: players join on their own devices, in a lobby that opens now.
    draw_starter: the game draws who chooses the first question, once it knows who plays.
    awards: the game ends with awards, after the podium."""
    state = State.fresh(n_players, pick_daily_doubles(quiz, daily_doubles),
                        final_seconds if quiz.get("final") else 0)
    state.draw_starter = draw_starter
    state.awards = awards
    if dynamic:
        state.room = Room(open=True)
    else:
        _draw_starter(state, rng or secrets.SystemRandom())
    return state


def _draw_starter(state: State, rng: random.Random) -> None:
    """Nobody has chosen yet: draw who does it first, if the game is set up to."""
    n_players = len(state.scores)
    state.picker = rng.randrange(n_players) if state.draw_starter and n_players else None


def game_over(quiz: Quiz, state: State) -> bool:
    """Every question is played, and Final Jeopardy (if the game has one) has reached the podium."""
    total = sum(len(cat["questions"]) for cat in quiz["categories"])
    return len(state.used) >= total and (state.final is None or state.final.phase == "done")


# --- the map ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class PinResult:
    """How a player did on a location question. pin and km are None without an answer."""

    player: Player
    pin: Pin | None
    km: float | None
    right: bool
    points: int  # as added to the score, so negative for a wrong answer


def distance_km(a: Pin, b: Pin) -> float:
    """Along the surface, taking the earth as a ball (within 0.5 % of the real distance)."""
    lat_a, lat_b = math.radians(a.lat), math.radians(b.lat)
    h = (math.sin((lat_b - lat_a) / 2) ** 2
         + math.cos(lat_a) * math.cos(lat_b) * math.sin(math.radians(b.lng - a.lng) / 2) ** 2)
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(min(1.0, h)))


def distance_text(km: float) -> str:
    """As the screens show it: 350 m, 3,4 km, 1 240 km."""
    if round(km * 100) < 100:
        return f"{round(km * 100) * 10} m"
    if round(km, 1) < 10:
        return f"{km:.1f} km".replace(".", ",")
    return f"{round(km):,} km".replace(",", "\u00a0")


# --- queries -------------------------------------------------------------------------------


class Queries:
    """Read-only questions about a game, shared by the pure `GameData` and the app's `Game` (which the templates
    use). Needs `quiz`, `state` and `live`."""

    quiz: Quiz
    state: State
    live: Live

    @property
    def players(self) -> list[str]:
        names: list[str] = self.quiz["players"]
        return names

    def question(self, tile: Tile) -> dict[str, Any] | None:
        cats = self.quiz["categories"]
        if not (0 <= tile.c < len(cats) and 0 <= tile.r < len(cats[tile.c]["questions"])):
            return None
        q: dict[str, Any] = cats[tile.c]["questions"][tile.r]
        return q

    def tiles(self) -> list[Tile]:
        """Every position on the board, category by category."""
        return [Tile(c, r) for c, cat in enumerate(self.quiz["categories"]) for r in range(len(cat["questions"]))]

    def is_used(self, tile: Tile) -> bool:
        return tile in self.state.used

    def wrong_players(self, tile: Tile) -> list[Player]:
        return self.state.wrong.get(tile, [])

    def winner(self, tile: Tile) -> Player | None:
        return self.state.used.get(tile)

    def total_questions(self) -> int:
        return sum(len(cat["questions"]) for cat in self.quiz["categories"])

    def board_done(self) -> bool:
        return len(self.state.used) >= self.total_questions()

    def is_over(self) -> bool:
        """The board is empty, and Final Jeopardy (if the game has one) has been played."""
        return game_over(self.quiz, self.state)

    def next_picker(self) -> Player | None:
        """Who chooses the next question: the last one to answer right, or to find a Daily Double. A question nobody
        got leaves the choice where it was. None if it isn't known yet, or there is nothing left to choose."""
        return None if self.waiting or self.board_done() else self.state.picker

    def can_undo(self) -> bool:
        return bool(self.state.history)

    def standings(self) -> list[dict[str, Any]]:
        players: list[dict[str, Any]] = [{"name": n, "score": s} for n, s in zip(self.players, self.state.scores)]
        players.sort(key=lambda p: p["score"], reverse=True)
        # Tied scores share a place, and the next place is skipped (1, 1, 3).
        for i, p in enumerate(players):
            tied = i > 0 and p["score"] == players[i - 1]["score"]
            p["place"] = players[i - 1]["place"] if tied else i + 1
        return players

    # Daily Doubles

    def is_daily_double(self, tile: Tile) -> bool:
        return tile in self.state.daily_doubles

    def wager(self, tile: Tile) -> Wager | None:
        """The bet on a Daily Double, or None before the bet."""
        return self.state.wagers.get(tile)

    def top_value(self) -> int:
        return max(int(q["value"]) for cat in self.quiz["categories"] for q in cat["questions"])

    def min_wager(self) -> int:
        """MIN_WAGER, or less on a board whose values are all smaller than that."""
        return min(MIN_WAGER, self.top_value())

    def max_wager(self, player: Player) -> int:
        """Your whole score, or the highest value on the board if that is more (as on the TV show)."""
        return max(self.state.scores[player], self.top_value())

    # Location questions. On the players' devices they are a race: the first pin inside the circle wins, and one outside
    # it is a wrong answer. Without devices they are answered out loud and judged like any other question.

    def pin_question(self, tile: Tile) -> bool:
        """Answered with pins, not with the buzzer."""
        q = self.question(tile)
        return bool(self.room and q and q.get("location"))

    def has_pin_questions(self) -> bool:
        return any(self.pin_question(t) for t in self.tiles())

    def pin_players(self, tile: Tile) -> list[Player]:
        """Who answers: everyone, or only the player who bet on a Daily Double."""
        if not self.is_daily_double(tile):
            return list(range(len(self.players)))
        bet = self.wager(tile)
        return [bet.player] if bet else []

    def pinned_players(self) -> list[Player]:
        """Who has answered the location question on the TV. While it is open, they all missed."""
        current = self.live.current
        return [] if current is None or current.test else sorted(self.state.pins.get(current.tile, {}))

    def pin_results(self, tile: Tile) -> list[PinResult]:
        """Every player who scored or lost points on a location question, the closest first. Empty until it is over:
        the others could learn from where a pin missed. Games from before the race can have several who were right."""
        q, pins = self.question(tile), self.state.pins.get(tile)
        if pins is None or q is None or not self.is_used(tile):
            return []
        where = Pin(q["location"]["lat"], q["location"]["lng"])
        bet, wrong = self.wager(tile), self.wrong_players(tile)
        points: int = bet.amount if bet else q["value"]
        results = [PinResult(p, pin, distance_km(pin, where), p not in wrong, -points if p in wrong else points)
                   for p, pin in pins.items()]
        results.sort(key=lambda r: (r.km or 0, r.player))
        return results + [PinResult(p, None, None, False, -points) for p in wrong if p not in pins]

    def _pin_status(self, player: Player) -> dict[str, Any] | None:
        """The location question on the TV as this player's device shows it: never the right place, or where anyone
        else's pin is, before it is over. A pin in "mine" without a "result" missed. None while there is no such
        question."""
        shown, live = self.live.current, self.live
        if shown is None or shown.test or not self.pin_question(shown.tile):
            return None
        tile, players, q = shown.tile, self.pin_players(shown.tile), self.question(shown.tile)
        if q is None or not players:  # a Daily Double nobody has bet on yet
            return None
        mine = self.state.pins.get(tile, {}).get(player)
        status: dict[str, Any] = {
            "turn": live.turn if player in players and mine is None else None,
            "only": None if player in players else self.players[players[0]],
            "race": not self.is_daily_double(tile),  # the first one right wins, so it pays to be quick
            "mine": None if mine is None else {"lat": mine.lat, "lng": mine.lng},
            "area": q["location"].get("area"),  # the part of the map to start with: the author's hint to everyone
            "result": None,
        }
        if live.revealed:
            result = next((r for r in self.pin_results(tile) if r.player == player), None)
            winner = self.winner(tile)
            status["result"] = {
                **{k: q["location"][k] for k in ("lat", "lng", "radius_km")}, "answer": q["answer"], "right": result.right if result else None,
                "winner": None if winner is None else self.players[winner],
                "distance": distance_text(result.km) if result and result.km is not None else None,
                "points": result.points if result else 0,
            }
        return status

    # Players on their own devices

    @property
    def room(self) -> Room | None:
        return self.state.room

    @property
    def waiting(self) -> bool:
        """The lobby is open: players are joining, the game hasn't started."""
        return bool(self.room and self.room.open)

    def invites(self, now: datetime) -> dict[str, Invite]:
        """The reconnect links that still work."""
        if self.room is None:
            return {}
        return {k: i for k, i in self.room.invites.items() if datetime.fromisoformat(i.expires) > now}

    def invited_player(self, invite: str, now: datetime) -> Player | None:
        """The player a reconnect link moves to a new device, or None if it is used, replaced or out of time."""
        found = self.invites(now).get(invite)
        return None if found is None else found.player

    def available_turn(self, player: Player) -> str | None:
        """The buzzer turn this player may buzz in, if any."""
        live = self.live
        if not live.turn or live.revealed or live.buzzer is not None or live.current is None:
            return None
        if self.pin_question(live.current.tile):
            return None
        return None if player in self.wrong_players(live.current.tile) else live.turn

    def buzz_status(self, player: Player, now: datetime | None = None) -> dict[str, Any]:
        """What a player's device shows: the live turn and the device's own part of the final, nothing else."""
        live = self.live
        wrong = self.wrong_players(live.current.tile) if live.turn and live.current else []
        status: dict[str, Any] = {
            "waiting": self.waiting, "over": self.is_over(),
            "turn": self.available_turn(player),
            "first": self.players[live.buzzer] if live.buzzer is not None else None,
            "mine": live.buzzer == player, "out": player in wrong,
        }
        if pin := self._pin_status(player):
            status["pin"] = pin
        if self.device_final() and self.final_on():
            phase = self.final_phase()
            status["final"] = {
                "phase": phase, "category": self.quiz["final"]["category"],
                "eligible": player in self.final_players(), "score": self.state.scores[player],
                "sent": self.final_sent(player),
            }
            if phase == "question":
                status["final"].update(question=self.quiz["final"]["question"], left=self.final_seconds_left(now))
        if won := [a for a in self.awards_revealed() if player in a.players]:
            status["awards"] = [{"icon": a.icon, "title": a.title, "detail": a.detail} for a in won]
        return status

    # The awards

    def awards(self) -> list[Award]:
        """The game's awards in the order they are revealed. Empty until the game is over, or without awards."""
        return awards(self)

    def awards_revealed(self) -> list[Award]:
        """Those the TV has shown. Only these may be shown on the players' devices."""
        return self.awards()[:self.state.awards_shown] if self.state.awards_shown else []

    # Final Jeopardy

    def _final(self) -> Final:
        if self.state.final is None:
            raise Stale("no final")
        return self.state.final

    def final_phase(self) -> FinalPhase | None:
        """None if the game has no final, else its phase."""
        return self.state.final.phase if self.state.final else None

    def final_on(self) -> bool:
        """Final Jeopardy is on the TV right now."""
        return self.board_done() and self.final_phase() in ("category", "question", "bets", "answer")

    def final_players(self) -> list[Player]:
        """Who plays the final: everyone above 0 points. Once the question is out, the list is fixed."""
        final = self._final()
        if final.phase != "category":
            return final.order
        scores = self.state.scores
        # Lowest score first, so the leader is judged last.
        return sorted((p for p, s in enumerate(scores) if s > 0), key=lambda p: (scores[p], p))

    def final_wager(self, player: Player) -> int | None:
        return self._final().wagers.get(player)

    def final_answer(self, player: Player) -> str | None:
        """A device final's typed answer, or None if none was sent."""
        answers = self._final().answers
        return answers.get(player) if answers else None

    def final_result(self, player: Player) -> bool | None:
        """True (right), False (wrong) or None (not judged yet)."""
        return self._final().results.get(player)

    def final_last_judged(self) -> Player | None:
        """Whose result came last, or None before the first one. Results are kept in the order they were given."""
        return next(reversed(self._final().results), None)

    def final_all_judged(self) -> bool:
        return all(self.final_result(p) is not None for p in self._final().order)

    def device_final(self) -> bool:
        """The final is played on the players' devices. A game that was already collecting paper answers when
        devices came along stays on paper."""
        final = self.state.final
        return bool(self.room and final and (final.phase == "category" or final.answers is not None))

    def final_sent(self, player: Player) -> bool:
        final = self._final()
        entries: dict[Player, Any] = final.wagers if final.phase == "category" else (final.answers or {})
        return player in entries

    def final_seconds_left(self, now: datetime | None = None) -> int:
        final = self._final()
        if not final.question_at:
            return final.seconds
        elapsed = ((now or datetime.now(UTC)) - datetime.fromisoformat(final.question_at)).total_seconds()
        return max(0, math.ceil(final.seconds - elapsed))

    def final_ready(self, now: datetime | None = None) -> bool:
        """Every entry is in, or the countdown is over."""
        if self.final_phase() == "question" and not self.final_seconds_left(now):
            return True
        return all(self.final_sent(p) for p in self.final_players())

    def final_visible(self, player: Player) -> bool:
        """The answer is visible from reveal onward. Device wagers stay hidden until judged."""
        return (not self.device_final() or self.final_result(player) is not None
                or self._final().revealed == player)

    def next_final_player(self) -> Player | None:
        return next((p for p in self.final_players() if self.final_result(p) is None), None)


@dataclass
class GameData(Queries):
    """A game as the rules see it: the frozen quiz (with its players), the saved state and the live state."""

    quiz: Quiz
    state: State
    live: Live = field(default_factory=Live)


# --- apply ------------------------------------------------------------------------------------


def apply(game: GameData, command: Command, ctx: Context | None = None) -> GameData:
    """The game after `command`, sent by `ctx.actor`. The game passed in is not changed.

    Raises Refused (with a message), Stale (nothing to do) or Forbidden (never allowed for this actor)."""
    ctx = ctx or Context()
    _check_actor(command, ctx.actor)
    if game.waiting and not isinstance(command, _LOBBY_COMMANDS):
        raise Stale("the lobby is open: the game hasn't started")
    new = GameData(quiz={**game.quiz, "players": list(game.players)}, state=copy.deepcopy(game.state),
                   live=replace(game.live))
    _HANDLERS[type(command)](new, command, ctx)
    return new


# Players may only buzz, place their own pin and send their own final entries, and a device that hasn't joined may only register or
# take over a player with the host's link. The host may do the rest, and fill in a final entry for a device.
_PLAYER_COMMANDS = (Buzz, PlacePin, SubmitFinal)
_GUEST_COMMANDS = (Register, ConnectDevice)
_LOBBY_COMMANDS = (Register, InviteDevice, ConnectDevice, CloseLobby)  # the only ones while players are joining


def _check_actor(command: Command, actor: Actor) -> None:
    player = actor_player(actor)
    if actor == GUEST:
        if not isinstance(command, _GUEST_COMMANDS):
            raise Forbidden(f"{actor} may not send {command.kind}")
    elif player is not None:
        if not isinstance(command, _PLAYER_COMMANDS) or command.player != player:
            raise Forbidden(f"{actor} may not send {command.kind} for this player")
    elif isinstance(command, (Register, ConnectDevice, Buzz, PlacePin)):
        raise Forbidden(f"{actor} may not send {command.kind}")


def _checkpoint(game: GameData, ctx: Context) -> None:
    """Make the coming change an undo step, recorded as taken by ctx.actor."""
    game.state.history = (game.state.history + [game.state.snapshot(ctx.actor)])[-UNDO_LIMIT:]
    game.live.pin_step = False


def _pin_checkpoint(game: GameData, ctx: Context) -> None:
    """One undo step for all the pins of a turn, so the host takes back the question and not one miss at a time.
    Anything else that was done in between has its own step, and the pins after it start a new one."""
    if not game.live.pin_step:
        _checkpoint(game, ctx)
        game.live.pin_step = True


def _new_turn(game: GameData, ctx: Context) -> None:
    """Close the buzzer turn, and open a new one if the TV shows a question the players' devices can buzz on, or
    put pins on the map for (which is also how the player who bet answers a Daily Double about a location).
    A late tap must never win a different question, or a retry after a wrong answer."""
    live = game.live
    live.buzzer = None
    live.turn = None
    live.turn_at = None
    live.pin_step = False
    if game.room and live.current and not game.waiting:
        tile = live.current.tile
        for_devices = game.pin_players(tile) if game.pin_question(tile) else not game.is_daily_double(tile)
        if for_devices and not live.current.test and not game.is_used(tile):
            live.turn = ctx.token()
            live.turn_at = ctx.now


def _register(game: GameData, cmd: Register, ctx: Context) -> None:
    if not game.waiting or game.room is None:
        raise Refused("Påmeldingen er stengt.")
    if len(game.players) >= MAX_PLAYERS:
        raise Refused("Spillet er fullt.")
    if any(p.casefold() == cmd.name.casefold() for p in game.players):
        raise Refused("Navnet er i bruk. Velg et annet.")
    game.room.devices[cmd.device] = len(game.players)
    game.players.append(cmd.name)
    game.state.scores.append(0)


def _invite_device(game: GameData, cmd: InviteDevice, ctx: Context) -> None:
    room = game.room
    if room is None:
        raise Refused("Spillerne bruker ikke egne enheter i dette spillet.")
    if not 0 <= cmd.player < len(game.players):
        raise Stale("no such player")
    # One link per player: a new one replaces the last, and links out of time are dropped.
    room.invites = {k: i for k, i in game.invites(ctx.now).items() if i.player != cmd.player}
    room.invites[cmd.invite] = Invite(cmd.player, (ctx.now + timedelta(minutes=INVITE_MINUTES)).isoformat())


def _connect_device(game: GameData, cmd: ConnectDevice, ctx: Context) -> None:
    room = game.room
    player = game.invited_player(cmd.invite, ctx.now)
    if room is None or player is None:
        raise Refused("Lenken er brukt eller utløpt. Be verten om en ny.")
    room.invites = {k: i for k, i in game.invites(ctx.now).items() if k != cmd.invite}  # once only
    # The old device is let go: whoever has it (a lost phone, a borrowed one) can't buzz for the player any more.
    room.devices = {d: p for d, p in room.devices.items() if p != player}
    room.devices[cmd.device] = player


def _close_lobby(game: GameData, cmd: CloseLobby, ctx: Context) -> None:
    if not game.waiting or not game.players or game.room is None:
        raise Stale("the lobby isn't open, or nobody has joined")
    game.room.open = False
    _draw_starter(game.state, ctx.rng)


def _show(game: GameData, cmd: Show, ctx: Context) -> None:
    live = game.live
    if cmd.expected is not None and live.current != Shown(cmd.expected):
        raise Stale("the TV moved to another question")
    if cmd.turn and cmd.turn != live.turn:
        raise Stale("the buzzer turn is over")
    if cmd.tile is not None and (game.question(cmd.tile) is None or game.is_used(cmd.tile)):
        raise Stale("no such question, or it is already played")
    current = None if cmd.tile is None else Shown(cmd.tile, cmd.test)
    if cmd.reveal and (current is None or live.current != current):
        raise Stale("only the current question can be revealed")
    if cmd.reveal and not cmd.test and cmd.tile is not None and game.pin_question(cmd.tile):
        raise Stale("the pins are revealed with the answer, by reveal_pins")
    if current != live.current:
        live.current = current
        live.revealed = False
        _new_turn(game, ctx)
    if cmd.reveal:
        live.revealed = True


def _buzz(game: GameData, cmd: Buzz, ctx: Context) -> None:
    if not cmd.turn or cmd.turn != game.available_turn(cmd.player):
        raise Stale("not this player's turn to buzz")
    game.live.buzzer = cmd.player
    if game.live.turn_at:
        game.live.buzz_ms = max(0, round((ctx.now - game.live.turn_at).total_seconds() * 1000))


def _place_pin(game: GameData, cmd: PlacePin, ctx: Context) -> None:
    """Judged at once. Inside the circle wins and ends the question; outside it costs the points, and the others go on.
    Commands are applied one at a time, so the first to arrive is the first."""
    state, live = game.state, game.live
    if not cmd.turn or cmd.turn != live.turn or live.current is None or not game.pin_question(live.current.tile):
        raise Stale("no location question is open")
    tile = live.current.tile
    q, players, pins = game.question(tile), game.pin_players(tile), state.pins.get(tile, {})
    if q is None or cmd.player not in players or cmd.player in pins:
        raise Stale("not this player's question, or the pin is already placed")
    _pin_checkpoint(game, ctx)
    pin, where = Pin(cmd.lat, cmd.lng), Pin(q["location"]["lat"], q["location"]["lng"])
    bet = game.wager(tile)
    points: int = bet.amount if bet else q["value"]
    state.pins[tile] = {**pins, cmd.player: pin}
    if distance_km(pin, where) <= q["location"]["radius_km"]:
        state.scores[cmd.player] += points
        state.picker = cmd.player
        _end_pins(game, tile, cmd.player, ctx)
    else:
        state.scores[cmd.player] -= points
        state.wrong.setdefault(tile, []).append(cmd.player)
        if all(p in state.pins[tile] for p in players):
            _end_pins(game, tile, None, ctx)


def _end_pins(game: GameData, tile: Tile, winner: Player | None, ctx: Context) -> None:
    """The location question is over. It stays on the TV with its answer, so everyone sees where the pins were."""
    game.state.used[tile] = winner
    _new_turn(game, ctx)
    game.live.revealed = True


def _reveal_pins(game: GameData, cmd: RevealPins, ctx: Context) -> None:
    """The host gives up waiting: nobody was right. A player without a pin loses nothing, except on a Daily Double,
    where the bet is lost."""
    tile, state, live = cmd.tile, game.state, game.live
    if not game.pin_question(tile) or live.current != Shown(tile) or not cmd.turn or cmd.turn != live.turn:
        raise Stale("this location question isn't open")
    _pin_checkpoint(game, ctx)
    state.pins.setdefault(tile, {})
    if bet := game.wager(tile):
        state.wrong[tile] = [bet.player]
        state.scores[bet.player] -= bet.amount
    _end_pins(game, tile, None, ctx)


def _place_wager(game: GameData, cmd: PlaceWager, ctx: Context) -> None:
    tile, state = cmd.tile, game.state
    if not game.is_daily_double(tile) or tile in state.used or tile in state.wagers:
        raise Stale("nothing to bet on")
    if not 0 <= cmd.player < len(state.scores):
        raise Refused("Velg hvem som fant Dagens dobbel.")
    top = game.max_wager(cmd.player)
    if not game.min_wager() <= cmd.amount <= top:
        raise Refused(f"{game.players[cmd.player]} kan satse fra {game.min_wager()} til {top}.")
    _checkpoint(game, ctx)
    state.wagers[tile] = Wager(cmd.player, cmd.amount)
    state.picker = cmd.player  # they found it, and choose again whether they answer right or wrong
    if game.pin_question(tile):
        _new_turn(game, ctx)  # now it is known who answers, on their device


def _judge(game: GameData, cmd: Judge, ctx: Context) -> None:
    tile, state, live = cmd.tile, game.state, game.live
    q = game.question(tile)
    if q is None or tile in state.used:
        raise Stale("no such question, or it is already played")
    if live.current and live.current.tile != tile:
        raise Stale("another question is on the TV")
    if cmd.turn and cmd.turn != live.turn:
        raise Stale("judged a buzzer turn that is over")
    if game.pin_question(tile):
        raise Stale("the pins are judged by reveal_pins")
    if game.is_daily_double(tile):
        _judge_daily_double(game, cmd, ctx)
    elif game.room and (live.current != Shown(tile) or not cmd.turn
                      or (cmd.result != "nobody" and cmd.player != live.buzzer)):
        raise Stale("not the player who buzzed, or not the question on the TV")
    elif cmd.result == "nobody":
        _checkpoint(game, ctx)
        state.used[tile] = None
    else:
        player = cmd.player
        if player is None or not 0 <= player < len(state.scores) or player in game.wrong_players(tile):
            raise Stale("no such player, or already answered wrong")
        _checkpoint(game, ctx)
        if game.room and tile not in state.wrong:  # the first one to buzz: a retry isn't about being quick
            state.buzzes[tile] = BuzzTime(player, live.buzz_ms)
        if cmd.result == "correct":
            state.scores[player] += q["value"]
            state.used[tile] = player
            state.picker = player
        else:
            state.scores[player] -= q["value"]
            state.wrong.setdefault(tile, []).append(player)
    if tile in state.used:
        live.current = None
        live.revealed = False
    _new_turn(game, ctx)


def _judge_daily_double(game: GameData, cmd: Judge, ctx: Context) -> None:
    """Only the player who bet answers, once: right wins the bet, wrong loses it."""
    state = game.state
    wager = state.wagers.get(cmd.tile)
    if wager is None or cmd.player != wager.player or cmd.result == "nobody":
        raise Stale("no bet yet, or not the player who bet")
    _checkpoint(game, ctx)
    if cmd.result == "correct":
        state.scores[wager.player] += wager.amount
        state.used[cmd.tile] = wager.player
    else:
        state.scores[wager.player] -= wager.amount
        state.wrong[cmd.tile] = [wager.player]
        state.used[cmd.tile] = None


def _adjust_score(game: GameData, cmd: AdjustScore, ctx: Context) -> None:
    state = game.state
    if not 0 <= cmd.player < len(state.scores) or cmd.delta == 0:
        raise Stale("no such player, or no change")
    _checkpoint(game, ctx)
    state.scores[cmd.player] += cmd.delta
    state.awards_shown = 0  # the awards can be others now
    if game.device_final() and game.final_phase() == "category" and state.final is not None:
        # A wager sent before the change may no longer be allowed: the device sends a new one.
        score = state.scores[cmd.player]
        if score <= 0 or (game.final_wager(cmd.player) or 0) > score:
            state.final.wagers.pop(cmd.player, None)


def _undo(game: GameData, cmd: Undo, ctx: Context) -> None:
    if not game.state.history:
        raise Stale("nothing to undo")
    game.state.restore(game.state.history.pop())
    game.state.awards_shown = 0
    game.live = Live()


def _reset(game: GameData, cmd: Reset, ctx: Context) -> None:
    """Start the board over. The Daily Doubles move, since the room has seen where some of them were."""
    old = game.state
    hidden = pick_daily_doubles(game.quiz, len(old.daily_doubles), ctx.rng)
    game.state = State.fresh(len(game.players), hidden, old.final.seconds if old.final else 0)
    game.state.room = old.room
    game.state.draw_starter = old.draw_starter
    game.state.awards = old.awards
    _draw_starter(game.state, ctx.rng)
    game.live = Live()


def _final_step(game: GameData, phase: FinalPhase, to: FinalPhase, ctx: Context) -> bool:
    """Move the final from one phase to the next, as an undo step. False if it isn't in `phase`."""
    if not game.board_done() or game.final_phase() != phase or game.state.final is None:
        return False
    _checkpoint(game, ctx)
    game.state.final.phase = to
    return True


def _show_final_question(game: GameData, cmd: ShowFinalQuestion, ctx: Context) -> None:
    """Nobody above 0 points: no final, straight to the podium."""
    order = game.final_players() if game.state.final else []
    if game.room and game.final_phase() == "category" and not game.final_ready(ctx.now):
        raise Stale("waiting for wagers")
    if not _final_step(game, "category", "question" if order else "done", ctx):
        raise Stale("the final isn't showing its category")
    final = game._final()
    if game.room:
        final.answers = {}
    final.order = order
    final.question_at = ctx.now.isoformat()  # to the microsecond


def _submit_final(game: GameData, cmd: SubmitFinal, ctx: Context) -> None:
    """First submission wins, including when a device and the host send at the same time."""
    if not game.device_final() or not game.board_done() or game.final_phase() != cmd.phase:
        raise Refused("Denne delen av finalen er avsluttet.")
    if cmd.player not in game.final_players():
        raise Refused("Du er ikke med i finalen.")
    if game.final_sent(cmd.player):
        raise Refused("Allerede levert.")
    final = game._final()
    if cmd.phase == "category":
        score = game.state.scores[cmd.player]
        if not (cmd.value.isascii() and cmd.value.isdigit()):
            raise Refused("Skriv innsatsen som et helt tall.")
        if int(cmd.value) > score:
            raise Refused(f"Du kan satse fra 0 til {score} poeng.")
        final.wagers[cmd.player] = int(cmd.value)
    else:
        if ctx.actor != HOST and not game.final_seconds_left(ctx.now):
            raise Refused("Tiden er ute.")
        if final.answers is None:
            final.answers = {}
        final.answers[cmd.player] = cmd.value
    # Undo follows the host's steps: a private submission isn't an undo step of its own.


def _start_final_bets(game: GameData, cmd: StartFinalBets, ctx: Context) -> None:
    """Time is up, the host types in what each team bet (a final on paper)."""
    if game.device_final() or not _final_step(game, "question", "bets", ctx):
        raise Stale("not a final on paper in its question phase")


def _set_final_wagers(game: GameData, cmd: SetFinalWagers, ctx: Context) -> None:
    if game.final_phase() != "bets":
        raise Stale("not taking bets")  # already done (a double tap): the page shows what happened
    final = game._final()
    for p in final.order:
        score, wager = game.state.scores[p], cmd.wagers.get(p)
        if wager is None or not 0 <= wager <= score:
            raise Refused(f"{game.players[p]} kan ha satset fra 0 til {score}.")
    _final_step(game, "bets", "answer", ctx)
    final = game._final()
    final.wagers = {p: cmd.wagers[p] for p in final.order}


def _reveal_final(game: GameData, cmd: RevealFinal, ctx: Context) -> None:
    """Show one entry at a time in pre-final score order, starting after submissions close."""
    if not game.device_final() or not game.board_done() or game.next_final_player() != cmd.player:
        raise Stale("not this team's turn to be shown")
    final = game._final()
    if final.phase == "question" and game.final_ready(ctx.now):
        _final_step(game, "question", "answer", ctx)
    elif final.phase == "answer" and final.revealed is None:
        _checkpoint(game, ctx)
    else:
        raise Stale("another answer is showing, or the answers aren't all in")
    game._final().revealed = cmd.player


def _judge_final(game: GameData, cmd: JudgeFinal, ctx: Context) -> None:
    """A final on paper may be judged in any order. On devices, only the entry on the TV is judged."""
    player = cmd.player
    if game.final_phase() != "answer" or player not in game._final().order or game.final_result(player) is not None:
        raise Stale("not in the final, or already judged")  # a double tap
    if game.device_final() and (not game.final_visible(player) or (cmd.correct and not game.final_sent(player))):
        raise Stale("this answer isn't showing")
    wager = game.final_wager(player)
    if wager is None:
        raise Stale("no bet")
    _checkpoint(game, ctx)
    final = game._final()
    if game.device_final():
        final.revealed = None
    game.state.scores[player] += wager if cmd.correct else -wager
    final.results[player] = cmd.correct


def _finish_final(game: GameData, cmd: FinishFinal, ctx: Context) -> None:
    """Every team is judged: on to the podium. Until then the TV shows all the results."""
    if game.state.final is None or not game.final_all_judged() or not _final_step(game, "answer", "done", ctx):
        raise Stale("not every team is judged")


def _reveal_award(game: GameData, cmd: RevealAward, ctx: Context) -> None:
    if cmd.number != game.state.awards_shown + 1 or cmd.number > len(game.awards()):
        raise Stale("not the next award")
    game.state.awards_shown = cmd.number


_HANDLERS: dict[type, Callable[[GameData, Any, Context], None]] = {
    Register: _register, InviteDevice: _invite_device, ConnectDevice: _connect_device, CloseLobby: _close_lobby, Show: _show, Buzz: _buzz,
    PlacePin: _place_pin, RevealPins: _reveal_pins, PlaceWager: _place_wager,
    Judge: _judge, AdjustScore: _adjust_score, Undo: _undo, Reset: _reset,
    ShowFinalQuestion: _show_final_question, SubmitFinal: _submit_final, StartFinalBets: _start_final_bets,
    SetFinalWagers: _set_final_wagers, RevealFinal: _reveal_final, JudgeFinal: _judge_final,
    FinishFinal: _finish_final, RevealAward: _reveal_award,
}


# --- what may be done next ---------------------------------------------------------------------


def allowed_actions(game: GameData, actor: Actor = HOST, now: datetime | None = None) -> set[str]:
    """The kinds of command `actor` may send now: what the screens' buttons are, and what an agent may try.

    A kind is listed when at least one command of that kind would be applied; `apply` still checks the details
    (which player, how much). A kind that isn't listed is refused, whatever its details."""
    now = now or datetime.now(UTC)
    if actor == GUEST:
        guest = {"connect_device"} if game.invites(now) else set()
        return (guest | {"register"}) if game.waiting and len(game.players) < MAX_PLAYERS else guest
    player = actor_player(actor)
    if player is not None:
        return set(_player_actions(game, player, now))
    host = {"invite_device"} if game.room and game.players else set()
    if game.waiting:
        return (host | {"close_lobby"}) if game.players else host
    return host | set(_host_actions(game, now))


def _player_actions(game: GameData, player: Player, now: datetime) -> Iterator[str]:
    if game.available_turn(player):
        yield "buzz"
    if (pin := game._pin_status(player)) and pin["turn"]:
        yield "place_pin"
    if game.device_final() and game.final_on() and _may_submit_final(game, player, now, by_host=False):
        yield "submit_final"


def _may_submit_final(game: GameData, player: Player, now: datetime, by_host: bool) -> bool:
    phase = game.final_phase()
    if phase not in ("category", "question") or player not in game.final_players() or game.final_sent(player):
        return False
    if phase == "category":
        return True
    return by_host or game.final_seconds_left(now) > 0


def _host_actions(game: GameData, now: datetime) -> Iterator[str]:
    state, live = game.state, game.live
    yield "show"
    yield "reset"
    if game.players:
        yield "adjust_score"
    if state.history:
        yield "undo"
    if state.awards_shown < len(game.awards()):
        yield "reveal_award"
    # While a question is on the TV only its verdict can be applied.
    unused = [t for t in game.tiles() if not game.is_used(t)]
    doubles = [t for t in unused if game.is_daily_double(t)]
    if any(game.wager(t) is None for t in doubles):
        yield "place_wager"
    if live.turn and live.current and game.pin_question(live.current.tile):
        yield "reveal_pins"
    candidates = [t for t in ([live.current.tile] if live.current else unused) if not game.pin_question(t)]
    if any(game.wager(t) is not None if game.is_daily_double(t) else (live.turn or not game.room)
           for t in candidates):
        yield "judge"
    final = state.final
    if final is None or not game.board_done():
        return
    device = game.device_final()
    if final.phase == "category":
        if not game.room or game.final_ready(now):
            yield "show_final_question"
    elif final.phase == "question":
        if not device:
            yield "start_final_bets"
        elif game.final_ready(now) and game.next_final_player() is not None:
            yield "reveal_final"
    elif final.phase == "bets":
        yield "set_final_wagers"
    elif final.phase == "answer":
        if device and final.revealed is None and game.next_final_player() is not None:
            yield "reveal_final"
        if any(_judgeable(game, p) for p in final.order):
            yield "judge_final"
        if game.final_all_judged():
            yield "finish_final"
    if device and any(_may_submit_final(game, p, now, by_host=True) for p in game.final_players()):
        yield "submit_final"


def _judgeable(game: GameData, player: Player) -> bool:
    if game.final_result(player) is not None or game.final_wager(player) is None:
        return False
    return not game.device_final() or game.final_visible(player)
