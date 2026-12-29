"""The rules in kviss.game, without Flask or a database: commands applied to a game in memory."""

import copy
import itertools
import json
import random
import unittest
from datetime import UTC, datetime, timedelta
from typing import ClassVar

from kviss.game import (
    GUEST,
    HOST,
    INVITE_MINUTES,
    KINDS,
    MAX_AWARDS,
    UNDO_LIMIT,
    AdjustScore,
    Buzz,
    CloseLobby,
    CommandError,
    ConnectDevice,
    Context,
    FinishFinal,
    Forbidden,
    GameData,
    InviteDevice,
    Judge,
    JudgeFinal,
    PlacePin,
    PlaceWager,
    Refused,
    Register,
    Reset,
    RevealAward,
    RevealFinal,
    RevealPins,
    SetFinalWagers,
    Show,
    ShowFinalQuestion,
    Stale,
    StartFinalBets,
    State,
    SubmitFinal,
    Tile,
    Undo,
    allowed_actions,
    apply,
    command_schema,
    new_state,
    parse_command,
    player_actor,
)

QUIZ = {
    "title": "Test",
    "categories": [
        {"name": "A", "questions": [{"value": 100, "question": "Q1", "answer": "A1"},
                                    {"value": 200, "question": "Q2", "answer": "A2"}]},
        {"name": "B", "questions": [{"value": 100, "question": "Q3", "answer": "A3"}]},
    ],
    "final": {"category": "F", "question": "FQ", "answer": "FA"},
}
WITH_MAP = {**QUIZ, "categories": [  # the same board, where the questions worth 100 are about a location
    {**cat, "questions": [{**q, "location": {"lat": 60.0, "lng": 10.0, "radius_km": 50}} if q["value"] == 100 else q
                          for q in cat["questions"]]} for cat in QUIZ["categories"]]}
NOW = datetime(2026, 12, 13, 20, 0, tzinfo=UTC)


_tokens = (f"turn-{i}" for i in itertools.count())  # every buzzer turn gets a token no other turn had


def ctx(actor=HOST, now=NOW, seed=0):
    return Context(actor=actor, now=now, rng=random.Random(seed), token=lambda: next(_tokens))


def make_game(players=("Ada", "Bo"), daily_doubles=(), final_seconds=0, room=False):
    state = State.fresh(len(players), list(daily_doubles), final_seconds)
    game = GameData({**QUIZ, "players": list(players)}, state)
    if room:
        game = GameData({**QUIZ, "players": []}, new_state(QUIZ, 0, final_seconds=final_seconds, dynamic=True))
        for name in players:
            game = apply(game, Register(name=name, device=f"dev-{name}"), ctx(GUEST))
        game = apply(game, CloseLobby(), ctx())
    return game


class ApplyTest(unittest.TestCase):
    def test_apply_returns_a_new_game_and_leaves_the_old_one(self):
        game = make_game()
        before = copy.deepcopy(game)
        after = apply(game, Judge(tile=Tile(0, 0), result="correct", player=0), ctx())
        self.assertEqual(game, before)
        self.assertEqual(after.state.scores, [100, 0])
        self.assertEqual(after.state.used, {Tile(0, 0): 0})

    def test_a_late_close_or_reveal_cannot_replace_the_current_question(self):
        game = make_game(room=True)
        a, b = Tile(0, 0), Tile(0, 1)
        game = apply(game, Show(tile=a), ctx())
        turn = game.live.turn
        game = apply(game, Show(tile=b), ctx())
        for command in (Show(tile=a, reveal=True), Show(expected=a), Show(expected=b, turn=turn),
                        Show(tile=Tile(-1, 0))):
            with self.assertRaises(Stale):
                apply(game, command, ctx())
        self.assertIsNotNone(game.live.turn)
        self.assertFalse(game.live.revealed)

    def test_wrong_then_right(self):
        game = make_game()
        game = apply(game, Judge(tile=Tile(0, 1), result="wrong", player=0), ctx())
        with self.assertRaises(Stale):  # one try each
            apply(game, Judge(tile=Tile(0, 1), result="correct", player=0), ctx())
        game = apply(game, Judge(tile=Tile(0, 1), result="correct", player=1), ctx())
        self.assertEqual(game.state.scores, [-200, 200])
        self.assertEqual(game.state.wrong, {Tile(0, 1): [0]})

    def test_each_step_is_an_undo_step_recorded_with_its_actor(self):
        game = make_game()
        game = apply(game, Judge(tile=Tile(0, 0), result="correct", player=1), ctx())
        game = apply(game, AdjustScore(player=0, delta=50), ctx())
        self.assertEqual([s.actor for s in game.state.history], [HOST, HOST])
        game = apply(game, Undo(), ctx())
        self.assertEqual(game.state.scores, [0, 100])
        game = apply(game, Undo(), ctx())
        self.assertEqual(game.state.scores, [0, 0])
        self.assertEqual(game.state.used, {})
        with self.assertRaises(Stale):
            apply(game, Undo(), ctx())

    def test_undo_keeps_the_last_steps_only(self):
        game = make_game()
        for _ in range(UNDO_LIMIT + 5):
            game = apply(game, AdjustScore(player=0, delta=1), ctx())
        self.assertEqual(len(game.state.history), UNDO_LIMIT)

    def test_daily_double(self):
        game = make_game(daily_doubles=[Tile(1, 0)])
        with self.assertRaises(Refused) as e:
            apply(game, PlaceWager(tile=Tile(1, 0), player=0, amount=500), ctx())  # the board's top value
        self.assertEqual(str(e.exception), "Ada kan satse fra 100 til 200.")
        with self.assertRaises(Stale):  # not a Daily Double
            apply(game, PlaceWager(tile=Tile(0, 0), player=0, amount=100), ctx())
        game = apply(game, PlaceWager(tile=Tile(1, 0), player=0, amount=150), ctx())
        with self.assertRaises(Stale):  # only the player who bet answers
            apply(game, Judge(tile=Tile(1, 0), result="correct", player=1), ctx())
        game = apply(game, Judge(tile=Tile(1, 0), result="wrong", player=0), ctx())
        self.assertEqual(game.state.scores, [-150, 0])
        self.assertTrue(game.is_used(Tile(1, 0)))

    def test_reset_moves_the_daily_doubles_and_keeps_the_final(self):
        game = make_game(daily_doubles=[Tile(0, 0)], final_seconds=30)
        game = apply(game, AdjustScore(player=0, delta=100), ctx())
        game = apply(game, Reset(), ctx(seed=3))
        self.assertEqual(game.state.scores, [0, 0])
        self.assertEqual(len(game.state.daily_doubles), 1)
        self.assertEqual(game.state.final.seconds, 30)
        self.assertEqual(game.state.history, [])


class PickerTest(unittest.TestCase):
    """Who chooses the next question."""

    def test_the_last_right_answer_chooses(self):
        game = make_game()
        self.assertIsNone(game.next_picker())  # nobody has answered yet
        game = apply(game, Judge(tile=Tile(0, 0), result="wrong", player=0), ctx())
        self.assertIsNone(game.next_picker())
        game = apply(game, Judge(tile=Tile(0, 0), result="correct", player=1), ctx())
        self.assertEqual(game.next_picker(), 1)
        game = apply(game, Judge(tile=Tile(0, 1), result="nobody"), ctx())
        self.assertEqual(game.next_picker(), 1)  # nobody got it: the choice stays
        game = apply(apply(game, Undo(), ctx()), Undo(), ctx())
        self.assertIsNone(game.next_picker())

    def test_nothing_left_to_choose(self):
        game = make_game()
        for tile in game.tiles():
            game = apply(game, Judge(tile=tile, result="correct", player=0), ctx())
        self.assertIsNone(game.next_picker())

    def test_a_daily_double_leaves_the_choice_with_its_finder(self):
        game = make_game(daily_doubles=[Tile(1, 0)])
        game = apply(game, PlaceWager(tile=Tile(1, 0), player=0, amount=100), ctx())
        game = apply(game, Judge(tile=Tile(1, 0), result="wrong", player=0), ctx())
        self.assertEqual(game.next_picker(), 0)

    def test_the_game_draws_who_starts(self):
        drawn = {new_state(QUIZ, 3, draw_starter=True, rng=random.Random(seed)).picker for seed in range(50)}
        self.assertEqual(drawn, {0, 1, 2})
        self.assertIsNone(new_state(QUIZ, 3).picker)

    def test_with_devices_the_draw_waits_for_the_lobby_to_close(self):
        game = GameData({**QUIZ, "players": []}, new_state(QUIZ, 0, dynamic=True, draw_starter=True))
        for name in ("Ada", "Bo", "Cy"):
            game = apply(game, Register(name=name, device=f"dev-{name}"), ctx(GUEST))
        self.assertIsNone(game.next_picker())
        drawn = {apply(game, CloseLobby(), ctx(seed=seed)).next_picker() for seed in range(50)}
        self.assertEqual(drawn, {0, 1, 2})

    def test_reset_draws_again(self):
        game = make_game()
        game.state.draw_starter = True
        self.assertEqual({apply(game, Reset(), ctx(seed=seed)).next_picker() for seed in range(50)}, {0, 1})
        game = apply(game, Judge(tile=Tile(0, 0), result="correct", player=1), ctx())
        game.state.draw_starter = False
        self.assertIsNone(apply(game, Reset(), ctx()).next_picker())

    def test_saved_with_the_game(self):
        game = make_game()
        game.state.draw_starter, game.state.picker = True, 0
        game = apply(game, Judge(tile=Tile(0, 0), result="correct", player=1), ctx())
        state = State.from_json(json.loads(json.dumps(game.state.to_json())))
        self.assertEqual(state, game.state)
        self.assertEqual(apply(GameData(game.quiz, state), Undo(), ctx()).next_picker(), 0)


class ActorTest(unittest.TestCase):
    def test_a_device_acts_only_for_its_own_player(self):
        game = make_game(room=True)
        game = apply(game, Show(tile=Tile(0, 0)), ctx())
        with self.assertRaises(Forbidden):
            apply(game, Buzz(player=1, turn=game.live.turn), ctx(player_actor(0)))
        with self.assertRaises(Forbidden):
            apply(game, AdjustScore(player=0, delta=100), ctx(player_actor(0)))
        with self.assertRaises(Forbidden):  # the host doesn't buzz
            apply(game, Buzz(player=0, turn=game.live.turn), ctx())
        with self.assertRaises(Forbidden):  # a device that hasn't joined may only join
            apply(game, Buzz(player=0, turn=game.live.turn), ctx(GUEST))
        game = apply(game, Buzz(player=1, turn=game.live.turn), ctx(player_actor(1)))
        self.assertEqual(game.live.buzzer, 1)

    def test_buzz_then_judge(self):
        game = make_game(room=True)
        game = apply(game, Show(tile=Tile(0, 0)), ctx())
        turn = game.live.turn
        with self.assertRaises(Stale):  # judged before anyone buzzed
            apply(game, Judge(tile=Tile(0, 0), result="correct", player=0, turn=turn), ctx())
        game = apply(game, Buzz(player=0, turn=turn), ctx(player_actor(0)))
        with self.assertRaises(Stale):  # someone else was first
            apply(game, Buzz(player=1, turn=turn), ctx(player_actor(1)))
        game = apply(game, Judge(tile=Tile(0, 0), result="wrong", player=0, turn=turn), ctx())
        self.assertNotEqual(game.live.turn, turn)  # a new turn for the others
        self.assertIsNone(game.available_turn(0))
        self.assertEqual(game.available_turn(1), game.live.turn)

    def test_the_lobby_takes_players_and_nothing_else(self):
        game = GameData({**QUIZ, "players": []}, new_state(QUIZ, 0, dynamic=True))
        with self.assertRaises(Stale):
            apply(game, CloseLobby(), ctx())  # nobody yet
        game = apply(game, Register(name="Ada", device="a"), ctx(GUEST))
        with self.assertRaises(Refused):
            apply(game, Register(name="ADA", device="b"), ctx(GUEST))
        with self.assertRaises(Stale):
            apply(game, Judge(tile=Tile(0, 0), result="nobody"), ctx())
        game = apply(game, CloseLobby(), ctx())
        with self.assertRaises(Refused):
            apply(game, Register(name="Bo", device="b"), ctx(GUEST))
        self.assertEqual(game.players, ["Ada"])
        self.assertEqual(game.state.room.devices, {"a": 0})


class FinalTest(unittest.TestCase):
    def judge(self, game, tile, result, player=None):
        if not game.room:
            return apply(game, Judge(tile=tile, result=result, player=player), ctx())
        game = apply(game, Show(tile=tile), ctx())  # with devices: on the TV, someone buzzes, the host judges
        turn = game.live.turn
        if player is not None:
            game = apply(game, Buzz(player=player, turn=turn), ctx(player_actor(player)))
        return apply(game, Judge(tile=tile, result=result, player=player, turn=turn), ctx())

    def play_board(self, game):
        game = self.judge(game, Tile(0, 0), "correct", 0)
        game = self.judge(game, Tile(0, 1), "correct", 1)
        return self.judge(game, Tile(1, 0), "nobody")

    def test_final_on_paper(self):
        game = self.play_board(make_game(final_seconds=30))
        game = apply(game, ShowFinalQuestion(), ctx())
        self.assertEqual(game.state.final.order, [0, 1])  # lowest score first
        game = apply(game, StartFinalBets(), ctx())
        with self.assertRaises(Refused):
            apply(game, SetFinalWagers(wagers={0: 100}), ctx())  # Bo has no bet
        game = apply(game, SetFinalWagers(wagers={0: 100, 1: 50}), ctx())
        self.assertIsNone(game.final_last_judged())
        game = apply(game, JudgeFinal(player=1, correct=False), ctx())
        self.assertEqual(game.final_last_judged(), 1)
        with self.assertRaises(Stale):
            apply(game, FinishFinal(), ctx())  # Ada isn't judged yet
        game = apply(game, JudgeFinal(player=0, correct=True), ctx())
        self.assertEqual(game.final_last_judged(), 0)
        self.assertEqual(apply(game, Undo(), ctx()).final_last_judged(), 1)
        game = apply(game, FinishFinal(), ctx())
        self.assertEqual(game.state.scores, [200, 150])
        self.assertTrue(game.is_over())

    def test_final_on_devices_holds_players_to_the_countdown_but_not_the_host(self):
        game = self.play_board(make_game(final_seconds=30, room=True))
        game = apply(game, SubmitFinal(player=0, phase="category", value="50"), ctx(player_actor(0)))
        game = apply(game, SubmitFinal(player=1, phase="category", value="200"), ctx(player_actor(1)))
        game = apply(game, ShowFinalQuestion(), ctx())
        late = NOW + timedelta(seconds=31)
        with self.assertRaises(Refused) as e:
            apply(game, SubmitFinal(player=0, phase="question", value="Svar"), ctx(player_actor(0), late))
        self.assertEqual(str(e.exception), "Tiden er ute.")
        game = apply(game, SubmitFinal(player=0, phase="question", value="Svar"), ctx(HOST, late))
        game = apply(game, RevealFinal(player=0), ctx(HOST, late))
        self.assertEqual(game.state.final.phase, "answer")
        self.assertEqual(game.state.final.revealed, 0)
        with self.assertRaises(Stale):  # only the answer on the TV is judged
            apply(game, JudgeFinal(player=1, correct=False), ctx())
        game = apply(game, JudgeFinal(player=0, correct=True), ctx())
        self.assertEqual(game.state.scores[0], 150)


class ReconnectTest(unittest.TestCase):
    """A player whose device lost its cookie gets back in with a one-time link from the host."""

    def setUp(self):
        self.game = make_game(room=True)

    def invite(self, player=0, invite="link", now=NOW):
        self.game = apply(self.game, InviteDevice(player=player, invite=invite), ctx(now=now))

    def connect(self, invite="link", device="new-phone", now=NOW):
        self.game = apply(self.game, ConnectDevice(invite=invite, device=device), ctx(GUEST, now))

    def test_the_link_moves_the_player_to_the_new_device(self):
        self.invite()
        self.assertEqual(self.game.invited_player("link", NOW), 0)
        self.connect()
        # The old device is let go, the other players keep theirs, and the link is used up.
        self.assertEqual(self.game.state.room.devices, {"dev-Bo": 1, "new-phone": 0})
        self.assertIsNone(self.game.invited_player("link", NOW))
        with self.assertRaises(Refused):
            self.connect(device="another-phone")
        self.assertEqual(self.game.players, ["Ada", "Bo"])
        self.assertEqual(self.game.state.scores, [0, 0])

    def test_the_new_device_plays_on(self):
        self.invite()
        self.connect()
        self.game = apply(self.game, Show(tile=Tile(0, 0)), ctx())
        self.game = apply(self.game, Buzz(player=0, turn=self.game.live.turn), ctx(player_actor(0)))
        self.assertEqual(self.game.live.buzzer, 0)

    def test_the_link_runs_out(self):
        self.invite()
        late = NOW + timedelta(minutes=INVITE_MINUTES, seconds=1)
        self.assertIsNone(self.game.invited_player("link", late))
        with self.assertRaises(Refused):
            self.connect(now=late)
        self.connect(now=NOW + timedelta(minutes=INVITE_MINUTES - 1))
        self.assertEqual(self.game.state.room.devices["new-phone"], 0)

    def test_a_new_link_replaces_the_last_one_for_that_player(self):
        self.invite(invite="first")
        self.invite(player=1, invite="for-bo")
        self.invite(invite="second")
        with self.assertRaises(Refused):
            self.connect(invite="first")
        self.connect(invite="second")
        self.connect(invite="for-bo", device="bo-phone")
        self.assertEqual(self.game.state.room.devices, {"new-phone": 0, "bo-phone": 1})

    def test_links_out_of_time_are_dropped(self):
        self.invite(player=1, invite="old")
        self.invite(invite="new", now=NOW + timedelta(minutes=INVITE_MINUTES + 1))
        self.assertEqual(set(self.game.state.room.invites), {"new"})

    def test_only_the_host_makes_links_and_only_a_new_device_uses_them(self):
        for actor in (GUEST, player_actor(0), player_actor(1)):
            with self.assertRaises(Forbidden):
                apply(self.game, InviteDevice(player=0, invite="link"), ctx(actor))
        self.invite()
        for actor in (HOST, player_actor(0), player_actor(1)):
            with self.assertRaises(Forbidden):
                apply(self.game, ConnectDevice(invite="link", device="x"), ctx(actor))

    def test_in_the_lobby(self):
        game = GameData({**QUIZ, "players": []}, new_state(QUIZ, 0, dynamic=True))
        game = apply(game, Register(name="Ada", device="a"), ctx(GUEST))
        game = apply(game, InviteDevice(player=0, invite="link"), ctx())
        game = apply(game, ConnectDevice(invite="link", device="b"), ctx(GUEST))
        self.assertEqual(game.state.room.devices, {"b": 0})
        self.assertTrue(game.waiting)

    def test_not_in_a_game_without_devices_or_for_a_player_who_isnt_there(self):
        with self.assertRaises(Refused):
            apply(make_game(), InviteDevice(player=0, invite="link"), ctx())
        with self.assertRaises(Stale):
            self.invite(player=2)

    def test_undo_and_reset_leave_the_devices(self):
        self.game = apply(self.game, AdjustScore(player=1, delta=100), ctx())
        self.invite()
        self.connect()
        for command in (Undo(), Reset()):
            self.game = apply(self.game, command, ctx())
            self.assertEqual(self.game.state.room.devices, {"dev-Bo": 1, "new-phone": 0})


class StoredStateTest(unittest.TestCase):
    """The JSON in games.state, as kviss has always written it."""

    DEVICE_GAME: ClassVar[dict] = {
        "scores": [300, -100],
        "used": {"0-0": 0, "0-1": None, "1-0": 0},
        "wrong": {"0-1": [1, 0]},
        "daily_doubles": ["1-0"],
        "wagers": {"1-0": {"player": 0, "amount": 100}},
        "final": {"seconds": 30, "phase": "answer", "order": [0], "wagers": {"0": 100}, "results": {},
                  "question_at": "2026-12-13T20:00:00.123456+00:00", "answers": {"0": "Svar"}, "revealed": 0},
        "history": [{"scores": [0, 0], "used": {}, "wrong": {}, "wagers": {}, "final": None, "actor": "host"}],
        "room": {"open": False, "devices": {"abc": 0, "def": 1}},
    }

    def test_written_back_as_it_was_read(self):
        self.assertEqual(State.from_json(json.loads(json.dumps(self.DEVICE_GAME))).to_json(), self.DEVICE_GAME)
        paper = {"scores": [0], "used": {}, "wrong": {}, "daily_doubles": [], "wagers": {},
                 "final": {"seconds": 30, "phase": "category", "order": [], "wagers": {}, "results": {},
                           "question_at": None},
                 "history": []}
        self.assertEqual(State.from_json(paper).to_json(), paper)

    def test_reconnect_links_are_saved(self):
        stored = {**self.DEVICE_GAME, "room": {"open": False, "devices": {"abc": 0},
                                               "invites": {"h": {"player": 1, "expires": NOW.isoformat()}}}}
        state = State.from_json(json.loads(json.dumps(stored)))
        self.assertEqual(state.room.invites["h"].player, 1)
        self.assertEqual(state.to_json(), stored)

    def test_games_from_before_daily_doubles_and_the_final(self):
        old = {"scores": [100, 0], "used": {"0-0": 0}, "wrong": {}, "history": [{"scores": [0, 0], "used": {}}]}
        state = State.from_json(old)
        self.assertEqual(state.daily_doubles, [])
        self.assertIsNone(state.final)
        # Undo goes back to what the old step recorded, and leaves the rest.
        game = apply(GameData({**QUIZ, "players": ["A", "B"]}, state), Undo(), ctx())
        self.assertEqual(game.state.scores, [0, 0])
        self.assertEqual(game.state.used, {})
        self.assertEqual(game.state.wrong, {})

    def test_new_state(self):
        state = new_state(QUIZ, 3, daily_doubles=2, final_seconds=45, dynamic=True)
        self.assertEqual(len(state.daily_doubles), 2)
        self.assertEqual(len({t.c for t in state.daily_doubles}), 2)  # in different categories
        self.assertEqual(state.final.seconds, 45)
        self.assertTrue(state.room.open)
        no_final = {k: v for k, v in QUIZ.items() if k != "final"}
        self.assertIsNone(new_state(no_final, 3, final_seconds=45).final)


class CommandSchemaTest(unittest.TestCase):
    def test_commands_from_json(self):
        command = parse_command({"kind": "judge", "tile": {"c": 1, "r": 0}, "result": "correct", "player": 0})
        self.assertEqual(command, Judge(tile=Tile(1, 0), result="correct", player=0))
        with self.assertRaises(ValueError):
            parse_command({"kind": "judge", "tile": {"c": 1, "r": 0}, "result": "maybe"})
        with self.assertRaises(ValueError):
            parse_command({"kind": "teleport"})

    def test_schema_names_every_kind(self):
        schema = command_schema()
        self.assertEqual(set(schema["discriminator"]["mapping"]), set(KINDS))


class AllowedActionsTest(unittest.TestCase):
    """allowed_actions lists a kind exactly when some command of that kind would be applied. Checked against apply
    with every plausible command, at every step of many random games, for the host, each player and a guest."""

    def candidates(self, game, kind):
        """Every command of a kind worth trying in this game."""
        players = range(len(game.players) + 1)  # one past the end: a player who doesn't exist
        tiles = game.tiles() + [Tile(5, 5)]
        turns = {"", "stale", game.live.turn or ""}
        values = ["0", "100", "999"]
        make = {
            "register": lambda: [Register(name=n, device=f"new-{n}") for n in (f"Ny{len(game.players)}", "Ada")],
            "invite_device": lambda: [InviteDevice(player=p, invite=f"link-{p}") for p in players],
            "connect_device": lambda: [ConnectDevice(invite=i, device="new-phone")
                                       for i in [*(game.room.invites if game.room else ()), "no-such-link"]],
            "close_lobby": lambda: [CloseLobby()],
            "show": lambda: [Show()],
            "buzz": lambda: [Buzz(player=p, turn=t) for p in players for t in turns],
            "place_pin": lambda: [PlacePin(player=p, turn=t, lat=lat, lng=10) for p in players for t in turns
                                  for lat in (60, 0)],
            "reveal_pins": lambda: [RevealPins(tile=t, turn=turn) for t in tiles for turn in turns],
            "place_wager": lambda: [PlaceWager(tile=t, player=p, amount=a)
                                    for t in tiles for p in players for a in (100, 10_000)],
            "judge": lambda: [Judge(tile=t, result=v, player=p, turn=turn) for t in tiles
                              for v in ("correct", "wrong", "nobody") for p in players for turn in turns],
            "adjust_score": lambda: [AdjustScore(player=p, delta=d) for p in players for d in (0, 50)],
            "undo": lambda: [Undo()],
            "reset": lambda: [Reset()],
            "show_final_question": lambda: [ShowFinalQuestion()],
            "submit_final": lambda: [SubmitFinal(player=p, phase=ph, value=v) for p in players
                                     for ph in ("category", "question") for v in values],
            "start_final_bets": lambda: [StartFinalBets()],
            "set_final_wagers": lambda: [SetFinalWagers(wagers=dict.fromkeys(game.state.final.order, 0))]
                                         if game.state.final else [SetFinalWagers(wagers={})],
            "reveal_final": lambda: [RevealFinal(player=p) for p in players],
            "judge_final": lambda: [JudgeFinal(player=p, correct=c) for p in players for c in (True, False)],
            "finish_final": lambda: [FinishFinal()],
            "reveal_award": lambda: [RevealAward(number=n) for n in range(MAX_AWARDS + 2)],
        }
        return make[kind]()

    def applies(self, game, command, context):
        try:
            apply(game, command, context)
        except CommandError:
            return False
        return True

    def check(self, game, now):
        actors = [HOST, GUEST] + [player_actor(p) for p in range(len(game.players))]
        for actor in actors:
            allowed = allowed_actions(game, actor, now)
            for kind in KINDS:
                works = any(self.applies(game, c, ctx(actor, now)) for c in self.candidates(game, kind))
                self.assertEqual(kind in allowed, works,
                                 f"{actor} {kind}: allowed={kind in allowed}, applies={works}\n{game}")

    def play(self, seed, room, final_seconds, daily_doubles, quiz=QUIZ):
        rng = random.Random(seed)
        if room:
            game = GameData({**quiz, "players": []}, new_state(quiz, 0, daily_doubles, final_seconds, dynamic=True, awards=True))
        else:
            game = GameData({**quiz, "players": ["Ada", "Bo", "Cy"]}, new_state(quiz, 3, daily_doubles, final_seconds,
                                                                                         awards=True))
        now = NOW
        for _ in range(30):
            self.check(game, now)
            moves = [(c, a) for a in [HOST, GUEST] + [player_actor(p) for p in range(len(game.players))]
                     for kind in allowed_actions(game, a, now) for c in self.candidates(game, kind)
                     if self.applies(game, c, ctx(a, now))]
            if not moves:
                break
            command, actor = rng.choice(moves)
            game = apply(game, command, ctx(actor, now, seed))
            now += timedelta(seconds=rng.choice([1, 5, 40]))  # sometimes the final's countdown runs out

    def test_allowed_actions_match_apply(self):
        for seed in range(6):
            for room, final_seconds, daily_doubles in [(False, 0, 0), (False, 30, 1), (True, 30, 1), (True, 0, 2)]:
                with self.subTest(seed=seed, room=room, final=final_seconds, doubles=daily_doubles):
                    self.play(seed, room, final_seconds, daily_doubles)
                with self.subTest("with a map", seed=seed, room=room, final=final_seconds, doubles=daily_doubles):
                    self.play(seed, room, final_seconds, daily_doubles, WITH_MAP)


if __name__ == "__main__":
    unittest.main()
