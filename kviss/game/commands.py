"""Every action that changes a game, as data.

A command says *what* should happen; `rules.apply` decides whether it may and what it does. Who sends it (the host,
a player's device) is not part of the command but the actor `apply` is called with, so a device can't claim to be
someone else.

`Command` is a discriminated union on `kind`, so a command can be read from JSON (`parse_command`) and its JSON Schema
exported (`command_schema`): for the API in a later step, and for tool definitions for an AI gamemaster after that.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from .model import Player, Tile, Verdict


class _Command(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# --- the lobby ------------------------------------------------------------------


class Register(_Command):
    """A device joins the lobby as a new player. device: a hash of the device's secret cookie."""

    kind: Literal["register"] = "register"
    name: str
    device: str


class InviteDevice(_Command):
    """The host makes a one-time link that moves a player to a new device: for a phone that lost its cookie (a
    closed browser, another browser) and can't join again once the game has started. It replaces any earlier link
    for that player. invite: a hash of the link's secret."""

    kind: Literal["invite_device"] = "invite_device"
    player: Player
    invite: str


class ConnectDevice(_Command):
    """A device opens a reconnect link: it becomes the player's device, and the player's old device is let go.
    invite: a hash of the link's secret. device: a hash of the device's new secret cookie."""

    kind: Literal["connect_device"] = "connect_device"
    invite: str
    device: str


class CloseLobby(_Command):
    """Start the game: the lobby closes and the board shows."""

    kind: Literal["close_lobby"] = "close_lobby"


# --- the board --------------------------------------------------------------------


class Show(_Command):
    """Put a question on the TV, or the board (tile None). Live only: not saved, not an undo step.

    test: the admin page's music check, which doesn't give away a Daily Double or open the buzzers.
    reveal: reveal the current question. expected and turn guard actions from an older screen."""

    kind: Literal["show"] = "show"
    tile: Tile | None = None
    test: bool = False
    reveal: bool = False
    expected: Tile | None = None
    turn: str = ""


class Buzz(_Command):
    """A player's device buzzes in the open turn. turn: the token of the turn the player saw."""

    kind: Literal["buzz"] = "buzz"
    player: Player
    turn: str


class PlacePin(_Command):
    """A player's device answers a location question with a pin on the map. The first one inside the
    question's radius wins the points and ends the question; one outside loses them. It can't be moved afterwards.
    turn: the token of the turn the player saw."""

    kind: Literal["place_pin"] = "place_pin"
    player: Player
    turn: str
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lng: float = Field(ge=-180, le=180, allow_inf_nan=False)


class RevealPins(_Command):
    """End a location question nobody has got right: show the right place and every pin on the TV.
    turn: the turn the host saw."""

    kind: Literal["reveal_pins"] = "reveal_pins"
    tile: Tile
    turn: str


class PlaceWager(_Command):
    """The bet on a Daily Double, by the player who found it."""

    kind: Literal["place_wager"] = "place_wager"
    tile: Tile
    player: Player
    amount: int


class Judge(_Command):
    """The host's verdict on an answer. nobody: nobody answered right, the tile is done (player is ignored).
    turn: with players' devices, the buzzer turn the host judged, so a verdict can't land on a newer turn."""

    kind: Literal["judge"] = "judge"
    tile: Tile
    result: Verdict
    player: Player | None = None
    turn: str = ""


class AdjustScore(_Command):
    """Change a score by hand (the admin page)."""

    kind: Literal["adjust_score"] = "adjust_score"
    player: Player
    delta: int


class Undo(_Command):
    """Take back the last step."""

    kind: Literal["undo"] = "undo"


class Reset(_Command):
    """Start the board over, with the Daily Doubles in new places."""

    kind: Literal["reset"] = "reset"


# --- Final Jeopardy -----------------------------------------------------------------


class ShowFinalQuestion(_Command):
    """category -> question: the countdown starts. With nobody above 0 points, straight to the podium."""

    kind: Literal["show_final_question"] = "show_final_question"


class SubmitFinal(_Command):
    """A wager (phase category) or an answer (phase question) in a final played on devices.
    From the host it fills in for a device; only a player's own device is held to the countdown."""

    kind: Literal["submit_final"] = "submit_final"
    player: Player
    phase: Literal["category", "question"]
    value: str


class StartFinalBets(_Command):
    """question -> bets (a final on paper): time is up, the host types in the bets."""

    kind: Literal["start_final_bets"] = "start_final_bets"


class SetFinalWagers(_Command):
    """bets -> answer (a final on paper): every bet at once. A team without a bet is left out of wagers."""

    kind: Literal["set_final_wagers"] = "set_final_wagers"
    wagers: dict[Player, int]


class RevealFinal(_Command):
    """A final on devices: show the next team's answer on the TV, before it is judged."""

    kind: Literal["reveal_final"] = "reveal_final"
    player: Player


class JudgeFinal(_Command):
    """Whether a team's final answer was right."""

    kind: Literal["judge_final"] = "judge_final"
    player: Player
    correct: bool


class FinishFinal(_Command):
    """answer -> done: every team is judged, on to the podium."""

    kind: Literal["finish_final"] = "finish_final"


# --- the awards ---------------------------------------------------------------------


class RevealAward(_Command):
    """After the podium: show the next award on the TV, and to the players who won it on their devices. number: which
    one (from 1), so a double tap doesn't reveal two. Not an undo step."""

    kind: Literal["reveal_award"] = "reveal_award"
    number: int


type Command = Annotated[
    Register | InviteDevice | ConnectDevice | CloseLobby | Show | Buzz | PlacePin | RevealPins | PlaceWager | Judge
    | AdjustScore | Undo | Reset
    | ShowFinalQuestion | SubmitFinal | StartFinalBets | SetFinalWagers | RevealFinal | JudgeFinal | FinishFinal
    | RevealAward,
    Field(discriminator="kind"),
]

_adapter: TypeAdapter[Command] = TypeAdapter(Command)

KINDS: tuple[str, ...] = (
    "register", "invite_device", "connect_device", "close_lobby", "show", "buzz", "place_pin",
    "reveal_pins", "place_wager", "judge", "adjust_score", "undo", "reset",
    "show_final_question", "submit_final", "start_final_bets", "set_final_wagers", "reveal_final", "judge_final",
    "finish_final", "reveal_award",
)


def parse_command(data: Any) -> Command:
    """A command from JSON-like data. Raises pydantic.ValidationError."""
    return _adapter.validate_python(data)


def command_schema() -> dict[str, Any]:
    """The JSON Schema of every command."""
    return _adapter.json_schema()
