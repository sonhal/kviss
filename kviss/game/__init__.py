"""The rules of a game, independent of Flask and the database.

A game is a `GameData` (quiz, saved `State`, `Live` state). Every change is a `Command`, applied by `apply`, which
returns a new game or raises a `CommandError`. `allowed_actions` lists what may be done next.
"""

from .awards import MAX_AWARDS, Award
from .commands import (
    KINDS,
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
    command_schema,
    parse_command,
)
from .model import (
    HOST,
    Actor,
    BuzzTime,
    Final,
    Invite,
    Live,
    Pin,
    Player,
    Quiz,
    Room,
    Shown,
    Snapshot,
    State,
    Tile,
    Wager,
    player_actor,
)
from .rules import (
    GUEST,
    INVITE_MINUTES,
    UNDO_LIMIT,
    CommandError,
    Context,
    Forbidden,
    GameData,
    PinResult,
    Queries,
    Refused,
    Stale,
    allowed_actions,
    apply,
    distance_km,
    distance_text,
    game_over,
    new_state,
    pick_daily_doubles,
)

__all__ = [
    "GUEST", "HOST", "INVITE_MINUTES", "KINDS", "MAX_AWARDS", "UNDO_LIMIT", "Actor", "AdjustScore",
    "Award", "Buzz", "BuzzTime", "CloseLobby", "Command", "CommandError",
    "ConnectDevice", "Context", "Final", "FinishFinal", "Forbidden", "GameData", "Invite", "InviteDevice", "Judge",
    "JudgeFinal", "Live", "Pin", "PinResult", "PlacePin", "PlaceWager", "Player", "Queries", "Quiz", "Refused",
    "Register", "Reset", "RevealAward", "RevealFinal", "RevealPins", "Room", "SetFinalWagers", "Show",
    "ShowFinalQuestion", "Shown", "Snapshot", "Stale", "StartFinalBets", "State", "SubmitFinal", "Tile", "Undo",
    "Wager", "allowed_actions", "apply", "command_schema", "distance_km", "distance_text", "game_over", "new_state",
    "parse_command", "pick_daily_doubles", "player_actor",
]
