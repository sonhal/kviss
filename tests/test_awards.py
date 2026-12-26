"""Spillets utmerkelser (kviss/game/awards.py): who gets which award, and when they are shown."""

import json
import random
import unittest
from datetime import UTC, datetime, timedelta

from kviss.game import (
    MAX_AWARDS,
    AdjustScore,
    Buzz,
    BuzzTime,
    CloseLobby,
    Context,
    Final,
    GameData,
    Judge,
    Register,
    Reset,
    RevealAward,
    Show,
    Stale,
    State,
    Tile,
    Undo,
    Wager,
    apply,
    new_state,
    player_actor,
)

NOW = datetime(2026, 12, 13, 20, 0, tzinfo=UTC)
ADA, BO, CY = range(3)
QUIZ = {
    "title": "Test", "players": ["Ada", "Bo", "Cy"],
    "categories": [{"name": f"K{c}", "questions": [{"value": v, "question": "Q", "answer": "A"}
                                                   for v in (100, 200, 300)]} for c in range(3)],
    "final": {"category": "F", "question": "FQ", "answer": "FA"},
}


def ctx(actor="host", now=NOW):
    return Context(actor=actor, now=now, rng=random.Random(0))


def finished(plays, final=None, wagers=None, quiz=QUIZ):
    """A finished game. plays: (tile, who was right, who was wrong first), in order; the other tiles come first,
    and nobody answered them. final: {player: (wager, right)}. wagers: {tile: (player, amount)}."""
    state = State.fresh(len(quiz["players"]))
    state.awards = True
    game = GameData(quiz, state)
    played = [Tile(*t) for t, _, _ in plays]
    state.used = {t: None for t in game.tiles() if t not in played}
    for t, amount in (wagers or {}).items():
        state.wagers[Tile(*t)] = Wager(*amount)
        state.daily_doubles.append(Tile(*t))
    for (t, right, wrong), tile in zip(plays, played, strict=True):
        value = state.wagers[tile].amount if tile in state.wagers else game.question(tile)["value"]
        state.used[tile] = right
        if wrong:
            state.wrong[tile] = list(wrong)
        for p in wrong:
            state.scores[p] -= value
        if right is not None:
            state.scores[right] += value
    if final:
        state.final = Final(30, "done", list(final), {p: w for p, (w, _) in final.items()},
                            {p: ok for p, (_, ok) in final.items()})
        for p, (wager, ok) in final.items():
            state.scores[p] += wager if ok else -wager
    return game


def won(game):
    return {a.title: (a.players, a.detail) for a in game.awards()}


class AwardsTest(unittest.TestCase):
    def test_none_before_the_game_is_over_or_without_awards(self):
        game = finished([((0, 0), ADA, [BO])] + [((c, 2), ADA, []) for c in range(3)])
        self.assertTrue(game.awards())
        game.state.awards = False
        self.assertEqual(game.awards(), [])
        game.state.awards = True
        game.state.used.pop(Tile(0, 0))
        self.assertEqual(game.awards(), [])

    def test_nobody_answered(self):
        self.assertEqual(finished([]).awards(), [])

    def test_comeback_streak_and_rescue(self):
        game = finished([((0, 0), ADA, [BO]), ((0, 1), ADA, [BO]),  # Bo is down at -300
                         ((1, 0), BO, []), ((1, 1), BO, []), ((1, 2), BO, []), ((2, 2), BO, [])])
        awards = won(game)
        self.assertEqual(awards["Tidenes comeback"], ((BO,), "Hentet inn 900 poeng fra bunnen på −300"))
        self.assertEqual(awards["På hugget"], ((BO,), "4 riktige på rad uten en eneste bom"))
        self.assertEqual(awards["Redningsmannen"], ((ADA,), "Svarte riktig 2 ganger etter at andre bommet"))

    def test_the_lead_says_when_it_did_not_last(self):
        game = finished([((0, 0), ADA, []), ((0, 1), None, []), ((1, 0), None, []), ((2, 2), BO, [])])
        self.assertEqual(won(game)["Lengst i ledelsen"],
                         ((ADA,), "Ledet etter 3 av 9 spørsmål – men det holdt ikke helt inn"))

    def test_the_final_and_the_bets(self):
        game = finished([((0, 2), ADA, []), ((1, 2), BO, []), ((2, 0), CY, [])],
                        final={CY: (100, True), ADA: (150, True), BO: (300, False)})
        awards = won(game)
        self.assertEqual(awards["Iskald i finalen"], ((CY,), "Satset alt på finalen – og svarte riktig"))
        self.assertEqual(awards["Gambleren"], ((BO,), "Satset 300 på finalen – og tapte"))
        self.assertEqual(awards["Dyreste bom"], ((BO,), "−300 i finalen"))

    def test_a_daily_double_counts_with_its_bet(self):
        game = finished([((0, 0), None, [CY])], wagers={(0, 0): (CY, 300)})
        self.assertEqual(won(game)["Gambleren"], ((CY,), "Satset 300 på Dagens dobbel – og tapte"))
        self.assertEqual(won(game)["Dyreste bom"], ((CY,), "−300 i K0"))

    def test_shared_by_two_but_not_by_three(self):
        two = finished([((0, 0), None, [ADA]), ((1, 0), None, [BO])])
        self.assertEqual(won(two)["Dyreste bom"], ((ADA, BO), "Tapte like mye på ett eneste svar"))
        three = finished([((0, 0), None, [ADA, BO, CY])])
        self.assertNotIn("Dyreste bom", won(three))

    def test_the_fastest_needs_three_buzzes(self):
        game = finished([])
        times = [(ADA, 900), (ADA, 1000), (BO, 1500), (BO, 1600), (BO, 1700)]
        game.state.buzzes = {t: BuzzTime(*b) for t, b in zip(game.tiles(), times, strict=False)}
        self.assertEqual(won(game), {"Kjappest på knappen": ((BO,), "1,6 sekunder i snitt")})

    def test_spread_and_at_most_six(self):
        plays = [((c, r), ADA, []) for c in range(3) for r in range(3)][:-1] + [((2, 2), None, [BO])]
        game = finished(plays, final={ADA: (1000, True)})
        found = game.awards()
        self.assertEqual(len(found), MAX_AWARDS)
        self.assertIn((BO,), [a.players for a in found])  # though Ada has more than six better ones
        self.assertEqual(found[-1].title, "Lengst i ledelsen")  # the best one last


class RevealTest(unittest.TestCase):
    def setUp(self):
        self.game = finished([((0, 0), ADA, [BO])] + [((c, 2), ADA, []) for c in range(3)])

    def test_one_at_a_time_and_on_the_phones_after_the_tv(self):
        awards = self.game.awards()
        self.assertNotIn("awards", self.game.buzz_status(ADA))
        for n in (0, 2):
            with self.assertRaises(Stale):
                apply(self.game, RevealAward(number=n), ctx())
        game = self.game
        for n, award in enumerate(awards, 1):
            game = apply(game, RevealAward(number=n), ctx())
            for p in range(3):
                shown = [a["title"] for a in game.buzz_status(p).get("awards", [])]
                self.assertEqual(shown, [a.title for a in awards[:n] if p in a.players], award)
        with self.assertRaises(Stale):
            apply(game, RevealAward(number=len(awards) + 1), ctx())

    def test_a_changed_game_starts_the_reveal_again(self):
        game = apply(self.game, AdjustScore(player=BO, delta=5000), ctx())
        game = apply(game, RevealAward(number=1), ctx())
        self.assertEqual(apply(game, AdjustScore(player=BO, delta=1), ctx()).state.awards_shown, 0)
        self.assertEqual(apply(game, Undo(), ctx()).state.awards_shown, 0)
        fresh = apply(game, Reset(), ctx()).state
        self.assertEqual((fresh.awards, fresh.awards_shown, fresh.buzzes), (True, 0, {}))


class BuzzTimeTest(unittest.TestCase):
    def setUp(self):
        self.game = GameData({**QUIZ, "players": []}, new_state(QUIZ, 0, dynamic=True, awards=True))
        for name in ("Ada", "Bo"):
            self.do(Register(name=name, device=name), "guest")
        self.do(CloseLobby())

    def do(self, command, actor="host", after=0):
        self.game = apply(self.game, command, ctx(actor, NOW + timedelta(milliseconds=after)))

    def answer(self, player, result, after):
        self.do(Buzz(player=player, turn=self.game.live.turn), player_actor(player), after)
        self.do(Judge(tile=Tile(0, 0), result=result, player=player, turn=self.game.live.turn), after=after + 5000)

    def test_only_the_first_buzz_counts_and_it_is_saved_and_undone(self):
        self.do(Show(tile=Tile(0, 0)))
        self.answer(BO, "wrong", 1234)
        self.answer(ADA, "correct", 7000)
        self.assertEqual(self.game.state.buzzes, {Tile(0, 0): BuzzTime(BO, 1234)})
        state = State.from_json(json.loads(json.dumps(self.game.state.to_json())))
        self.assertEqual(state, self.game.state)
        self.game = GameData(self.game.quiz, state)
        self.do(Undo())
        self.assertEqual(self.game.state.buzzes, {Tile(0, 0): BuzzTime(BO, 1234)})
        self.do(Undo())
        self.assertEqual(self.game.state.buzzes, {})


if __name__ == "__main__":
    unittest.main()
