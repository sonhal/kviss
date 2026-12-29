"""Location questions ("Hvor er dette?"): the rules for the pins, the quiz format, and what each screen is told."""

import copy
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import create_app
from kviss.config import OSM_TILES, map_tiles
from kviss.game import (
    GUEST,
    CloseLobby,
    Forbidden,
    Judge,
    Pin,
    PlacePin,
    PlaceWager,
    Register,
    RevealPins,
    Show,
    Stale,
    State,
    Tile,
    Undo,
    allowed_actions,
    apply,
    distance_km,
    distance_text,
    new_state,
    player_actor,
)
from kviss.game.rules import GameData
from schemas import ConfigError, parse_quiz
from stats import parse_game
from tests.test_game import ctx

PLACE = {"lat": 60.0, "lng": 10.0, "radius_km": 100}
QUIZ = {
    "title": "Kart",
    "categories": [{"name": "Steder", "questions": [
        {"value": 400, "question": "Hvor er dette?", "answer": "Et sted", "location": PLACE},
        {"value": 100, "question": "Q", "answer": "A"},
    ]}],
}
HERE, THERE = Tile(0, 0), Tile(0, 1)
NEAR, NEARER, FAR = (60.5, 10.0), (60.1, 10.0), (0.0, 0.0)  # 56 km, 11 km and thousands


def play(players=("Ada", "Bo", "Cy"), daily_doubles=()):
    state = new_state(QUIZ, 0, dynamic=True)
    state.daily_doubles = list(daily_doubles)
    game = GameData({**copy.deepcopy(QUIZ), "players": []}, state)
    for name in players:
        game = apply(game, Register(name=name, device=name), ctx(GUEST))
    return apply(game, CloseLobby(), ctx())


def pin(game, player, place, turn=None):
    return apply(game, PlacePin(player=player, turn=turn or game.live.turn, lat=place[0], lng=place[1]),
                 ctx(player_actor(player)))


def reveal(game):
    return apply(game, RevealPins(tile=HERE, turn=game.live.turn), ctx())


class RulesTest(unittest.TestCase):
    def test_everyone_answers_and_all_are_scored_at_once(self):
        game = apply(play(("Ada", "Bo", "Cy", "Di")), Show(tile=HERE), ctx())
        game = pin(pin(pin(game, 0, NEAR), 1, NEARER), 2, FAR)
        self.assertEqual(game.state.scores, [0] * 4)
        game = reveal(game)
        self.assertEqual(game.state.scores, [400, 400, -400, 0])  # Di didn't answer
        self.assertEqual(game.winner(HERE), 1)  # the closest, who also chooses next
        self.assertEqual(game.next_picker(), 1)
        self.assertEqual(game.wrong_players(HERE), [2])
        self.assertEqual([(r.player, r.right, r.points) for r in game.pin_results(HERE)],
                         [(1, True, 400), (0, True, 400), (2, False, -400)])

    def test_nobody_right_or_nobody_answering_closes_the_question(self):
        opened = apply(play(), Show(tile=HERE), ctx())
        for game, scores in ((reveal(opened), [0, 0, 0]), (reveal(pin(opened, 2, FAR)), [0, 0, -400])):
            self.assertEqual(game.state.scores, scores)
            self.assertTrue(game.is_used(HERE))
            self.assertIsNone(game.winner(HERE))

    def test_a_pin_is_locked_and_belongs_to_the_open_turn(self):
        game = apply(play(), Show(tile=HERE), ctx())
        old = game.live.turn
        game = pin(game, 0, NEAR)
        with self.assertRaises(Stale):
            pin(game, 0, NEARER)
        with self.assertRaises(Forbidden):  # for another player, and by the host
            apply(game, PlacePin(player=1, turn=old, lat=1, lng=1), ctx(player_actor(0)))
        with self.assertRaises(Forbidden):
            apply(game, PlacePin(player=1, turn=old, lat=1, lng=1), ctx())
        # Back to the board and in again: a fresh question, without the old pins.
        game = apply(apply(game, Show(expected=HERE), ctx()), Show(tile=HERE), ctx())
        self.assertEqual(game.live.pins, {})
        with self.assertRaises(Stale):
            pin(game, 1, NEAR, old)
        with self.assertRaises(Stale):
            apply(game, RevealPins(tile=HERE, turn=old), ctx())
        with self.assertRaises(Stale):  # an ordinary question has no pins
            other = apply(game, Show(tile=THERE), ctx())
            pin(other, 0, NEAR)

    def test_the_buzzer_verdict_and_plain_reveal_are_not_for_pins(self):
        game = apply(play(), Show(tile=HERE), ctx())
        self.assertIsNone(game.available_turn(0))
        for command in (Judge(tile=HERE, result="correct", player=0, turn=game.live.turn),
                        Judge(tile=HERE, result="nobody", turn=game.live.turn), Show(tile=HERE, reveal=True)):
            with self.assertRaises(Stale):
                apply(game, command, ctx())
        self.assertEqual(allowed_actions(game, player_actor(0)), {"place_pin"})
        self.assertIn("reveal_pins", allowed_actions(game))
        self.assertNotIn("judge", allowed_actions(game))
        game = pin(game, 0, NEAR)
        self.assertEqual(allowed_actions(game, player_actor(0)), set())
        self.assertNotIn("reveal_pins", allowed_actions(reveal(game)))

    def test_daily_double_is_for_the_player_who_bet(self):
        game = apply(play(daily_doubles=[HERE]), Show(tile=HERE), ctx())
        self.assertIsNone(game.live.turn)
        self.assertNotIn("pin", game.buzz_status(0))
        game = apply(game, PlaceWager(tile=HERE, player=1, amount=250), ctx())
        with self.assertRaises(Stale):
            pin(game, 0, NEAR)
        self.assertEqual(game.buzz_status(0)["pin"]["only"], "Bo")
        self.assertEqual(reveal(pin(game, 1, NEAR)).state.scores, [0, 250, 0])
        self.assertEqual(reveal(pin(game, 1, FAR)).state.scores, [0, -250, 0])
        lost = reveal(game)  # no answer loses the bet
        self.assertEqual(lost.state.scores, [0, -250, 0])
        self.assertEqual([(r.player, r.pin, r.points) for r in lost.pin_results(HERE)], [(1, None, -250)])

    def test_undo_and_the_stored_state(self):
        game = reveal(pin(apply(play(), Show(tile=HERE), ctx()), 0, NEAR))
        self.assertEqual(State.from_json(game.state.to_json()), game.state)
        self.assertEqual(game.state.pins, {HERE: {0: Pin(*NEAR)}})
        game = apply(game, Undo(), ctx())
        self.assertEqual((game.state.scores, game.state.pins, game.state.used), ([0, 0, 0], {}, {}))

    def test_without_devices_the_host_judges_as_usual(self):
        game = GameData({**QUIZ, "players": ["Ada", "Bo"]}, State.fresh(2))
        self.assertFalse(game.pin_question(HERE))
        game = apply(game, Show(tile=HERE), ctx())
        game = apply(game, Show(tile=HERE, reveal=True), ctx())
        self.assertEqual(apply(game, Judge(tile=HERE, result="correct", player=1), ctx()).state.scores, [0, 400])

    def test_a_device_learns_nothing_before_the_reveal(self):
        game = pin(apply(play(), Show(tile=HERE), ctx()), 0, NEAR)
        status = game.buzz_status(1)["pin"]
        self.assertEqual(status, {"turn": game.live.turn, "only": None, "mine": None, "area": None, "result": None})
        self.assertEqual(game.buzz_status(0)["pin"]["mine"], {"lat": 60.5, "lng": 10.0})
        game = reveal(game)
        result = game.buzz_status(0)["pin"]["result"]
        self.assertEqual((result["lat"], result["right"], result["distance"], result["points"]), (60.0, True, "56 km", 400))
        self.assertIsNone(game.buzz_status(1)["pin"]["result"]["right"])

    def test_distances(self):
        self.assertAlmostEqual(distance_km(Pin(59.91, 10.75), Pin(60.39, 5.32)), 305, delta=3)  # Oslo to Bergen
        self.assertAlmostEqual(distance_km(Pin(0, 179.5), Pin(0, -179.5)), 111, delta=1)  # across the date line
        self.assertAlmostEqual(distance_km(Pin(90, 0), Pin(-90, 0)), 20015, delta=1)
        self.assertEqual([distance_text(km) for km in (0, 0.354, 0.999, 3.44, 9.96, 1240.4)],
                         ["0 m", "350 m", "1,0 km", "3,4 km", "10 km", "1\u00a0240 km"])


class FormatTest(unittest.TestCase):
    def parse(self, **location):
        quiz = copy.deepcopy(QUIZ)
        quiz["categories"][0]["questions"][0]["location"] = location
        return parse_quiz(quiz, ".")["categories"][0]["questions"][0]["location"]

    def test_a_location_is_checked(self):
        self.assertEqual(self.parse(**PLACE), PLACE)
        for bad in ({"lat": 91}, {"lng": -181}, {"radius_km": 0}, {"radius_km": 5001}, {"lat": "60"}, {"extra": 1}):
            with self.assertRaises(ConfigError, msg=bad) as e:
                self.parse(**{**PLACE, **bad})
            self.assertEqual(e.exception.locations[0][:5], ["categories", 0, "questions", 0, "location"])

    def test_the_area_the_map_starts_with(self):
        area = {"south": 59.5, "west": 9.5, "north": 60.5, "east": 11.0}
        self.assertEqual(self.parse(**PLACE, area=area)["area"], area)
        for bad in ({"south": 61}, {"west": 12}, {"north": 91}, {"south": 60.1}):  # the last: the place is outside
            with self.assertRaises(ConfigError, msg=bad):
                self.parse(**PLACE, area={**area, **bad})

    def test_the_tiles_setting(self):
        def tiles(url="", credit=""):
            with mock.patch.dict(os.environ, {"KVISS_MAP_TILES": url, "KVISS_MAP_ATTRIBUTION": credit}):
                return map_tiles()
        self.assertEqual(tiles()[0], OSM_TILES)
        self.assertIn("OpenStreetMap", tiles()[1])
        self.assertIn("Mapbox", tiles("https://api.mapbox.com/x/{z}/{x}/{y}?access_token=pk.made-up")[1])
        self.assertEqual(tiles("https://tiles.example.com/{z}/{x}/{y}.png", "Oss")[1], "Oss")
        for bad in ("http://tiles.example.com/{z}/{x}/{y}", "https://tiles.example.com/{z}/{x}?token=made-up"):
            with self.assertRaises(ValueError) as e:
                tiles(bad)
            self.assertNotIn("made-up", str(e.exception))


class PagesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = create_app(Path(folder.name) / "kviss.db", password="", media_dir=folder.name, seed=[])
        self.host = self.app.test_client()
        self.assertEqual(self.host.post("/api/quizzes", json=QUIZ).status_code, 201)

    def start(self, *names):
        self.host.post("/nytt/kart", data={"dynamic": "yes"})
        self.game = self.app.config["KVISS"].latest()
        self.room, self.invite = f"/rom/{self.game.code}", f"/spill/{self.game.code}"
        phones = [self.app.test_client() for _ in names]
        for phone, name in zip(phones, names):
            phone.post(self.invite, data={"name": name})
        self.host.post(self.room + "/start")
        return phones

    def test_a_whole_question(self):
        ada, bo = self.start("Ada", "Bo")
        question = self.room + "/sporsmal/0/0"
        self.host.post(question)
        page = self.host.get(question).get_data(as_text=True)
        self.assertNotIn("Et sted", page)  # neither the answer nor the place is in the page yet
        self.assertNotIn("data-place", page)
        turn = self.game.turn
        entry = {"turn": turn, "lat": "60.5", "lng": "10"}
        self.assertEqual(self.app.test_client().post(self.invite + "/plassering", data=entry).status_code, 403)
        for bad in ({"lat": "91"}, {"lng": "nan"}, {"lat": "x"}):
            self.assertEqual(ada.post(self.invite + "/plassering", data={**entry, **bad}).status_code, 400)
        self.assertIsNone(ada.post(self.invite + "/plassering", data=entry).json["pin"]["turn"])
        live = self.host.get(f"/api/games/{self.game.code}/live").json
        self.assertEqual((live["turn"], live["pinned"]), (turn, [0]))
        snapshot = self.host.get(f"/api/games/{self.game.code}")
        self.assertEqual(snapshot.json["pinned"], [0])
        self.assertNotIn("60.5", snapshot.text)
        panel = self.host.get(self.room + "/vert/panel").get_data(as_text=True)
        self.assertIn("1 av 2 har svart", panel)
        self.assertNotIn("60.5", panel)
        bo.post(self.invite + "/plassering", data={**entry, "lat": "0"})
        shown = self.host.post(question + "/vis-kart", data={"turn": turn}, follow_redirects=True)
        self.assertEqual(shown.request.path, question)
        page = shown.get_data(as_text=True)
        for text in ("Et sted", "data-place", "data-pins", "56 km", "✓ +400", "✗ −400"):
            self.assertIn(text, page)
        self.assertEqual(self.game.state.scores, [400, -400])
        self.host.post(question + "/vis-kart", data={"turn": turn})  # a double tap
        self.assertEqual(self.game.state.scores, [400, -400])
        self.assertIn("56 km", self.host.get(self.room + "/vert/panel").get_data(as_text=True))
        # The result stays on the phones until the host goes back to the board.
        self.assertTrue(ada.get(self.invite + "/status").json["pin"]["result"]["right"])
        self.host.post(question + "/tilbake", data={"turn": ""})
        self.assertNotIn("pin", ada.get(self.invite + "/status").json)

    def test_several_right_answers_count_in_the_results_and_the_statistics(self):
        phones = self.start("Ada", "Bo", "Cy")
        self.host.post(self.room + "/sporsmal/0/0")
        turn = self.game.turn
        for phone, lat in zip(phones, ("60.5", "60.1", "0")):
            phone.post(self.invite + "/plassering", data={"turn": turn, "lat": lat, "lng": "10"})
        self.host.post(self.room + "/sporsmal/0/0/vis-kart", data={"turn": turn})
        results = " ".join(self.host.get(self.room + "/resultat").get_data(as_text=True).split())
        self.assertIn("✓ Bo, Ada", results)
        self.assertIn("✗ Cy", results)
        facts = parse_game(self.app.config["KVISS"].store.game_by_code(self.game.code))
        self.assertEqual([[(a.points, a.correct) for a in p.answers] for p in facts.players],
                         [[(400, True)], [(400, True)], [(400, False)]])

    def test_the_final_is_not_hidden_behind_the_last_question(self):
        phones = self.start("Ada")
        self.host.post(self.room + "/sporsmal/0/1")
        self.host.post(self.room + "/sporsmal/0/1/judge", data={"result": "nobody", "turn": self.game.turn})
        self.host.post(self.room + "/sporsmal/0/0")
        self.host.post(self.room + "/sporsmal/0/0/vis-kart", data={"turn": self.game.turn})
        self.assertTrue(phones[0].get(self.invite + "/status").json["over"])
        self.assertIn("Spillet er ferdig", self.host.get(self.room + "/vert/panel").get_data(as_text=True))

    def test_without_devices(self):
        self.host.post("/nytt/kart", data={"players": "Ada\nBo"})
        game = self.app.config["KVISS"].latest()
        question = f"/rom/{game.code}/sporsmal/0/0"
        self.host.post(question)
        page = self.host.get(question).get_data(as_text=True)
        self.assertIn("data-tv-map", page)
        self.assertIn("/judge", page)
        self.assertIn("/vis-svar", page)


if __name__ == "__main__":
    unittest.main()
