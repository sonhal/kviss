"""/statistikk, and the numbers behind it in stats.py."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

import stats
from app import create_app
from tests.test_app import QUIZ


def row(players, state, finished=True, code="G1", name="Spill", started="2026-05-01T18:00:00+00:00", quiz=None):
    """A games row as the database has it, for parse_game and build."""
    return {"quiz": json.dumps(quiz or QUIZ), "players": json.dumps(players), "code": code, "name": name,
            "state": json.dumps({"used": {}, "wrong": {}, "history": [], **state}), "started_at": started,
            "finished_at": started if finished else None, "ended_at": None if finished else started}


class StatsPageTest(unittest.TestCase):
    """/statistikk through the app: which games count, and the player filter."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.client = self.make_client()
        self.client.post("/api/quizzes", json=QUIZ)
        self.start("test", ["A", "B"])

    def make_client(self, password=""):
        self.app = create_app(self.tmp / "kviss.db", password=password, media_dir=self.tmp / "media", seed=[])
        return self.app.test_client()

    @property
    def code(self):
        return self.app.config["KVISS"].latest().code

    def start(self, slug, players):
        self.client.post(f"/nytt/{slug}", data={"players": "\n".join(players)})

    def end(self):
        self.client.post(f"/rom/{self.code}/avslutt", data={"confirm": "yes"})

    def judge(self, c, r, result, player=None):
        data = {"result": result, **({"player": str(player)} if player is not None else {})}
        self.client.post(f"/rom/{self.code}/sporsmal/{c}/{r}/judge", data=data)

    # The board in QUIZ: Cat1 has 100 (0-0) and 200 (0-1), Cat2 has 100 (1-0).

    def play_first_game(self):
        """A beats B, 300 to -200; then the game is finished."""
        self.judge(0, 0, "correct", 0)
        self.judge(0, 1, "wrong", 1)
        self.judge(0, 1, "correct", 0)
        self.judge(1, 0, "nobody")

    def stats(self, query=""):
        response = self.client.get("/statistikk" + query)
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def test_the_start_page_links_here_from_a_card(self):
        home = self.client.get("/").get_data(as_text=True)
        self.assertEqual(home.count('href="/statistikk"'), 1)
        self.assertLess(home.index("<h2>Nytt spill</h2>"), home.index("<h2>Statistikk</h2>"))
        self.assertLess(home.index("<h2>Statistikk</h2>"), home.index('href="/statistikk"'))

    def test_no_games_yet(self):
        self.judge(0, 0, "correct", 0)  # the game in progress doesn't count
        self.assertIn("Ingen statistikk ennå", self.stats())

    def test_names_merge_and_ended_games_count_without_a_winner(self):
        self.play_first_game()
        self.start("test", [" a ", "C"])  # the same A, spelled differently
        self.judge(1, 0, "correct", 0)
        self.end()
        self.start("test", ["A", "B"])  # in progress: left out
        self.judge(0, 0, "correct", 1)

        result = stats.build(self.app.config["KVISS"].store.past_games())
        self.assertEqual(result["games"], 2)
        players = {p.key: p for p in result["everyone"]}
        self.assertEqual(set(players), {"a", "b", "c"})
        a = players["a"]
        self.assertEqual(a.name, "a")  # the latest spelling
        self.assertEqual((a.played, a.wins, a.total, a.correct, a.wrong), (2, 1, 400, 3, 0))
        self.assertEqual([(c.name, c.net) for c in a.categories], [("Cat1", 300), ("Cat2", 100)])
        self.assertEqual(players["c"].wins, 0)  # C finished behind; an ended game has no winner anyway
        self.assertEqual(players["b"].worst_category.net, -200)
        self.assertEqual(a.form, [{"place": 1, "of": 2, "finished": True, "title": a.form[0]["title"]},
                                  {"place": 1, "of": 2, "finished": False, "title": a.form[1]["title"]}])

        page = self.stats()
        self.assertIn("Kvissmester", page)
        self.assertIn('name="spiller" value="a"', page)

    def test_filter(self):
        self.play_first_game()
        page = self.stats("?spiller=B")
        self.assertIn('value="B" checked', page)
        self.assertNotIn('value="A" checked', page)
        self.assertIn("Nullstill", page)
        self.assertNotIn("Hvem slår hvem", page)  # needs two players
        self.assertIn("Hvem slår hvem", self.stats("?spiller=a&spiller=b"))
        # Unknown names are ignored: that is everyone, as with no filter.
        self.assertNotIn("Nullstill", self.stats("?spiller=Nobody"))

    def test_names_are_escaped(self):
        self.start("test", ["<b>x</script>", "B"])
        self.judge(0, 0, "correct", 0)
        self.judge(0, 1, "nobody")
        self.judge(1, 0, "nobody")
        page = self.stats()
        self.assertNotIn("<b>x", page)
        self.assertNotIn("x</script>", page)  # nor in the chart data

    def test_needs_the_password(self):
        client = self.make_client(password="hemmelig")
        self.assertEqual(client.get("/statistikk").status_code, 401)


class StatsTest(unittest.TestCase):
    def test_daily_doubles_and_final(self):
        state = {
            "scores": [900, -200], "used": {"0-0": 0, "0-1": None, "1-0": None},
            "wrong": {"0-1": [1]}, "daily_doubles": ["0-1"], "wagers": {"0-1": {"player": 1, "amount": 200}},
            "final": {"seconds": 30, "phase": "done", "order": [0], "wagers": {"0": 800},
                      "results": {"0": True}, "question_at": None},
        }
        game = stats.parse_game(row(["A", "B"], state))
        a, b = game.players
        self.assertEqual([(x.points, x.correct, x.daily_double) for x in a.answers], [(100, True, False)])
        self.assertEqual([(x.points, x.correct, x.daily_double) for x in b.answers], [(200, False, True)])
        self.assertEqual((a.final_wager, a.final_correct, b.final_correct), (800, True, None))
        self.assertEqual((a.place, b.place), (1, 2))

        result = stats.build([row(["A", "B"], state)])
        awards = {x["title"]: x for x in result["awards"]}
        self.assertEqual(awards["Gambleren"]["who"], "A")
        self.assertEqual(awards["Gambleren"]["detail"], "Satset 800 på finalen – og vant")
        self.assertEqual(awards["Dyreste bom"]["detail"], "−200 i Cat1")
        self.assertEqual(awards["Kaldeste kveld"]["who"], "B")
        self.assertEqual(result["leaderboard"][0].row()["finals"], "1 av 1")

    def test_dates_in_the_given_time_zone(self):
        game = row(["A"], {"scores": [100]}, started="2026-05-01T22:30:00+00:00")
        self.assertEqual(stats.parse_game(game).date, "01.05.26")
        self.assertEqual(stats.parse_game(game, ZoneInfo("Europe/Oslo")).date, "02.05.26")

    def test_games_without_any_scoring_are_skipped(self):
        self.assertIsNone(stats.parse_game(row(["A"], {"scores": [0]})))

    def test_ties_share_a_place_and_a_win(self):
        state = {"scores": [100, 100, 0], "used": {"0-0": 0, "1-0": 1}}
        result = stats.build([row(["A", "B", "C"], state)])
        self.assertEqual({p.name: p.wins for p in result["everyone"]}, {"A": 1, "B": 1, "C": 0})
        kvissmester = next(x for x in result["awards"] if x["title"] == "Kvissmester")
        self.assertEqual(kvissmester["who"], "A og B")

    def test_colours_follow_the_player(self):
        games = [row(["A", "B", "C"], {"scores": [100, 200, 300]}, code="G1"),
                 row(["C", "D"], {"scores": [100, 200]}, code="G2", started="2026-05-02T18:00:00+00:00")]
        slots = {p.name: p.slot for p in stats.build(games)["everyone"]}
        self.assertEqual(slots, {"A": 1, "B": 2, "C": 3, "D": 4})
        only = stats.build(games, ["c", "d"])
        self.assertEqual([(p.name, p.slot) for p in only["charted"]], [("C", 3), ("D", 4)])

    def test_head_to_head_and_rivals(self):
        games = [row(["A", "B"], {"scores": [s, 100]}, code=f"G{i}", started=f"2026-05-0{i + 1}T18:00:00+00:00")
                 for i, s in enumerate([200, 0, 300])]
        result = stats.build(games)
        self.assertEqual(result["head_to_head"][0][1]["ahead"], 2)  # A, who played first, comes first
        self.assertEqual(result["head_to_head"][1][0]["ahead"], 1)
        self.assertEqual(result["rivals"]["detail"], "2–1 til A")

    def test_trend_charts(self):
        games = [row(["A", "B"], {"scores": [100, 300]}, code="G1"),
                 row(["B"], {"scores": [-50]}, code="G2", started="2026-05-02T18:00:00+00:00"),
                 row(["A"], {"scores": [200]}, code="G3", started="2026-05-03T18:00:00+00:00")]
        result = stats.build(games)
        cumulative = {s["name"]: s["values"] for s in result["cumulative"]["data"]["series"]}
        self.assertEqual(cumulative, {"A": [100, 100, 300], "B": [300, 250, 250]})
        per_game = {s["name"]: s["values"] for s in result["per_game"]["data"]["series"]}
        self.assertEqual(per_game, {"A": [100, None, 200], "B": [300, -50, None]})
        self.assertIn(0, [t["value"] for t in result["per_game"]["y_ticks"]])

    def test_nice_ticks(self):
        self.assertEqual(stats.nice_ticks(0, 1000), [0, 250, 500, 750, 1000])
        self.assertEqual(stats.nice_ticks(-300, 900), [-500, 0, 500, 1000])
        self.assertEqual(stats.nice_ticks(0, 0), [-1, -0.5, 0, 0.5, 1])


if __name__ == "__main__":
    unittest.main()
