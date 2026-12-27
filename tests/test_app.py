import base64
import io
import json
import os
import re
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from threading import Barrier
from typing import ClassVar
from unittest import mock

import flask
from markupsafe import escape
from PIL import Image

from app import BASE_DIR, ConfigError, create_app, load_quiz, main
from kviss.game import AdjustScore, Stale, Tile
from schemas import slugify

QUIZ = {
    "title": "Test",
    "players": ["A", "B"],
    "categories": [
        {"name": "Cat1", "questions": [
            {"value": 100, "question": "Q1", "answer": "A1"},
            {"value": 200, "question": "Q2", "answer": "A2"},
        ]},
        {"name": "Cat2", "questions": [
            {"value": 100, "question": "<script>x</script>", "answer": "A3"},
        ]},
    ],
}


class KvissTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.db = self.tmp / "kviss.db"
        self.media = self.tmp / "media"
        self.client = self.make_client()
        self.upload(QUIZ)
        self.start("test", ["A", "B"])

    def make_client(self, password="", seed=()):
        self.app = create_app(self.db, password=password, media_dir=self.media, seed=list(seed))
        return self.app.test_client()

    @property
    def game(self):
        return self.app.config["KVISS"].latest()

    @property
    def code(self):
        return self.game.code

    def upload(self, quiz, client=None):
        return (client or self.client).post("/api/quizzes", json=quiz)

    def start(self, slug, players, **form):
        return self.client.post(f"/nytt/{slug}", data={"players": "\n".join(players), **form})

    def end(self):
        """Avslutt: end the newest game early."""
        return self.client.post(f"/rom/{self.code}/avslutt", data={"confirm": "yes"})

    def judge(self, c, r, result, player=None):
        data = {"result": result}
        if player is not None:
            data["player"] = str(player)
        return self.client.post(f"/rom/{self.code}/sporsmal/{c}/{r}/judge", data=data)

    def test_example_quizzes_are_valid(self):
        load_quiz(BASE_DIR / "quiz.json")
        load_quiz(BASE_DIR / "quiz-example.json")

    def test_board_renders_and_escapes(self):
        self.assertEqual(self.client.get(f"/rom/{self.code}/brett").status_code, 200)
        page = self.client.post(f"/rom/{self.code}/sporsmal/1/0", follow_redirects=True).get_data(as_text=True)
        self.assertNotIn("<script>x", page)
        self.assertIn("&lt;script&gt;", page)

    def test_answer_hidden_until_revealed(self):
        self.assertIn('class="clue-answer" hidden>A1', self.client.post(f"/rom/{self.code}/sporsmal/0/0", follow_redirects=True).get_data(as_text=True))
        self.assertIn('class="clue-answer">A1', self.client.post(f"/rom/{self.code}/sporsmal/0/0/vis-svar", follow_redirects=True).get_data(as_text=True))

    def pictures(self, *names):
        """Small JPEGs in the media folder, as an upload would leave them."""
        self.media.mkdir(exist_ok=True)
        for name in names:
            Image.new("RGB", (40, 30), (200, 200, 200)).save(self.media / name, "JPEG")

    def test_picture_question(self):
        self.pictures("make.jpg", "make-svar.jpg", "annen.jpg")
        quiz = json.loads(json.dumps(QUIZ))
        quiz["slug"] = "bilder"
        quiz["categories"][0]["questions"][0].update(image="make.jpg", answer_image="make-svar.jpg")
        self.assertEqual(self.upload(quiz).status_code, 201)
        self.start("bilder", ["A", "B"])
        page = self.client.post(f"/rom/{self.code}/sporsmal/0/0", follow_redirects=True).text
        self.assertIn(f'<img class="clue-image" src="/files/games/{self.code}/make.jpg"', page)
        # The answer's picture is part of the hidden answer, and shows with it.
        self.assertRegex(page, r'class="clue-answer" hidden>A1<img class="clue-image" src="/files/games/\w{4}/make-svar.jpg"')
        self.assertIn('class="clue-answer">A1<img', self.client.post(f"/rom/{self.code}/sporsmal/0/0/vis-svar", follow_redirects=True).text)
        panel = self.client.get(f"/rom/{self.code}/vert/panel").text  # the question the TV shows
        self.assertIn(f'<img class="host-image" src="/files/games/{self.code}/make.jpg"', panel)
        self.assertIn(f'src="/files/games/{self.code}/make-svar.jpg"', panel)
        self.assertNotIn("clue-image", self.client.post(f"/rom/{self.code}/sporsmal/0/1", follow_redirects=True).text)
        # /media/ serves the game's own files only, as what they are.
        resp = self.client.get(f"/files/games/{self.code}/make.jpg")
        self.assertEqual((resp.status_code, resp.mimetype), (200, "image/jpeg"))
        self.assertEqual(resp.headers["X-Content-Type-Options"], "nosniff")
        resp.close()
        self.assertEqual(self.client.get(f"/files/games/{self.code}/annen.jpg").status_code, 404)
        self.assertRegex(self.client.get("/nytt").text, r'data-tags="[^"]*pictures')

    def test_standings_share_place_on_tie(self):
        self.judge(0, 0, "correct", 0)
        self.judge(1, 0, "correct", 1)
        self.assertEqual([p["place"] for p in self.game.standings()], [1, 1])

    def test_final_screen_podium(self):
        self.judge(0, 1, "correct", 1)
        for c, r in [(0, 0), (1, 0)]:
            self.judge(c, r, "nobody")
        page = self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True)
        self.assertIn("step rank-1", page)
        self.assertNotIn('class="scores"', page)
        self.assertNotIn("Uavgjort", page)

    def final_places(self, scores):
        """The final screen for these scores: the places on the podium from left to right, and the page."""
        self.start("test", [f"Lag {i}" for i in range(len(scores))])
        for c, r in [(0, 0), (0, 1), (1, 0)]:
            self.judge(c, r, "nobody")
        for i, score in enumerate(scores):
            self.client.post(f"/rom/{self.code}/admin/adjust", data={"player": str(i), "delta": str(score)})
        page = self.client.get(f"/rom/{self.code}/brett").text
        return [int(p) for p in re.findall(r'data-place="(\d+)"', page)], page

    def test_final_screen_ties(self):
        for scores, places, rest, shared in [
            ([300, 200, 100, 0], [2, 1, 3], 1, False),
            ([300, 300, 100, 0], [1, 1, 3], 1, True),
            ([300, 300, 300, 0], [1, 1, 1], 1, True),
            ([300] * 5, [1] * 5, 0, True),  # everyone is on the podium
            ([300, 200, 200, 0], [2, 1, 2], 1, False),
            ([300, 200, 100, 100, 0], [2, 1, 3, 3], 1, False),
        ]:
            with self.subTest(scores=scores):
                found, page = self.final_places(scores)
                self.assertEqual(found, places)
                self.assertEqual(page.count("rest-place"), rest)
                self.assertEqual("Uavgjort" in page, shared)

    def test_classic_scoring(self):
        self.judge(0, 1, "wrong", 0)
        self.assertEqual(self.game.state.scores, [-200, 0])
        self.judge(0, 1, "wrong", 0)  # same player can't answer twice
        self.assertEqual(self.game.state.scores, [-200, 0])
        resp = self.judge(0, 1, "correct", 1)
        self.assertEqual(resp.headers["Location"], f"/rom/{self.code}/brett")
        self.assertEqual(self.game.state.scores, [-200, 200])
        self.judge(0, 1, "correct", 0)  # question already used
        self.assertEqual(self.game.state.scores, [-200, 200])

    def lobby(self, **options):
        response = self.client.post("/nytt/test", data={"dynamic": "yes", **options})
        self.assertEqual(response.location, f"/rom/{self.code}/brett")
        self.assertEqual(self.game.quiz["players"], [])
        self.invite = f"/spill/{self.code}"
        self.begin = f"/rom/{self.code}/start"
        self.live = f"/api/games/{self.code}/live"

    def join(self, name):
        client = self.app.test_client()
        response = client.post(self.invite, data={"name": name}, follow_redirects=True)
        self.assertIn("data-handset", response.text)
        return client

    def test_the_board_shows_who_chooses(self):
        self.start("test", ["Ada", "Bo"])
        board = f"/rom/{self.code}/brett"
        self.assertNotIn("Velger", self.client.get(board).text)
        self.judge(0, 0, "correct", 1)
        self.assertRegex(self.client.get(board).text, r'(?s)class="score picks">\s*<span class="score-name">Bo<')
        self.start("test", ["Ada", "Bo"], draw_starter="yes")
        self.assertEqual(self.client.get(f"/rom/{self.code}/brett").text.count("Velger"), 1)

    def test_a_drawn_starter_with_devices_shows_when_the_game_starts(self):
        self.lobby(draw_starter="yes")
        self.join("Liv")
        self.join("Per")
        self.client.post(self.begin)
        self.assertEqual(self.client.get(f"/rom/{self.code}/brett").text.count("Velger"), 1)

    def test_a_refused_new_game_keeps_the_draw_ticked(self):
        page = self.start("test", [], draw_starter="yes").text
        self.assertRegex(page, r'name="draw_starter" value="yes" checked')

    def play_with_awards(self):
        """Every question to Ada, except one Bo misses: Ada answers 3 in a row, and led all the way."""
        self.judge(0, 1, "correct", 0)
        self.judge(0, 0, "correct", 0)
        self.judge(1, 0, "wrong", 1)
        self.judge(1, 0, "correct", 0)

    def test_awards_after_the_podium(self):
        self.start("test", ["Ada", "Bo"], awards="yes")
        page = f"/rom/{self.code}/utmerkelser"
        self.assertEqual(self.client.get(page).location, f"/rom/{self.code}/brett")  # not over yet
        self.play_with_awards()
        self.assertIn(f'href="{page}"', self.client.get(f"/rom/{self.code}/brett").text)
        first = self.client.get(page).text
        self.assertNotIn("Lengst i ledelsen", first)  # nothing on the page gives an award away
        total = first.count("Ikke avslørt")
        self.assertGreater(total, 1)
        for _ in range(2):  # a double tap
            self.assertEqual(self.client.post(page, data={"number": "1"}).location, page)
        self.assertEqual(self.client.get(page).text.count("Ikke avslørt"), total - 1)
        for n in range(2, total + 1):
            self.client.post(page, data={"number": str(n)})
        last = self.client.get(page).text
        self.assertIn("Lengst i ledelsen", last)
        self.assertNotIn("Ikke avslørt", last)
        self.assertEqual(self.client.post(page, data={"number": "x"}).status_code, 400)

    def test_a_game_without_awards(self):
        self.start("test", ["Ada", "Bo"])
        self.play_with_awards()
        self.assertNotIn("utmerkelser", self.client.get(f"/rom/{self.code}/brett").text)
        self.assertEqual(self.client.get(f"/rom/{self.code}/utmerkelser").location, f"/rom/{self.code}/brett")

    def test_awards_are_on_by_default_and_stay_as_chosen(self):
        ticked = r'name="awards" value="yes" checked'
        self.assertRegex(self.client.get("/nytt/test").text, ticked)
        self.assertNotRegex(self.start("test", []).text, ticked)  # refused: nobody plays
        self.assertRegex(self.start("test", [], awards="yes").text, ticked)

    def test_dynamic_lobby(self):
        self.assertEqual(self.client.post("/nytt/test").status_code, 400)
        self.lobby(players="ignored")
        self.assertIn(self.invite, self.client.get(f"/rom/{self.code}/brett").text)
        self.client.post(self.begin)
        self.assertEqual(self.client.get(f"/rom/{self.code}/sporsmal/0/0").location, f"/rom/{self.code}/brett")
        a = self.join(" Liv ")
        a.post(self.invite, data={"name": "Kari"})
        for name in ("", "  ", "LIV", "A" * 41, "a\nb"):
            self.assertEqual(self.client.post(self.invite, data={"name": name}).status_code, 400)
        self.assertEqual(self.client.get(self.live).json["players"], ["Liv"])
        self.assertTrue(a.get(self.invite + "/status").json["waiting"])
        self.client.post(self.begin)
        self.assertEqual(self.client.post(self.invite, data={"name": "Per"}).status_code, 403)
        token = a.get_cookie("kviss_player", path="/spill").value
        self.client = self.make_client()
        self.client.set_cookie("kviss_player", token, path="/spill")
        self.assertIn("Liv", self.client.get(self.invite).text)
        self.assertFalse(self.client.get(self.invite + "/status").json["waiting"])
        self.assertEqual(self.game.state.scores, [0])
        self.start("test", ["C"])  # another game doesn't end this one
        self.assertIn("Liv", self.client.get(self.invite).text)

    def test_a_player_can_come_back_after_closing_the_browser(self):
        self.lobby()
        a = self.join("Ada")
        self.client.post(self.begin)
        cookie = a.get_cookie("kviss_player", path="/spill")
        # A cookie without a lifetime is dropped when the browser closes.
        self.assertGreaterEqual(cookie.max_age or 0, 24 * 60 * 60)
        reopened = self.app.test_client()
        reopened.set_cookie("kviss_player", cookie.value, path="/spill")
        self.assertIn("<h1>Ada</h1>", reopened.get(self.invite).text)

    def test_invitation_does_not_require_host_login(self):
        self.lobby()
        self.client = self.make_client(password="host")
        a = self.join("A")
        self.assertNotIn("A1", a.get(self.invite).text)
        self.assertEqual(a.get(self.invite + "/status").status_code, 200)
        self.assertEqual(self.client.get(self.invite + "/status").status_code, 403)
        self.assertEqual(self.client.post(self.invite + "/buzz").status_code, 403)
        self.assertEqual(a.post(self.invite + "/buzz", headers={"Origin": "https://other.example"}).status_code, 403)
        for url in (f"/rom/{self.code}/vert", f"/rom/{self.code}/brett", self.live, "/api/quizzes", "/api/questions"):
            self.assertEqual(a.get(url).status_code, 401)
        self.assertEqual(a.post(self.begin).status_code, 401)

    def reconnect_link(self, player):
        resp = self.client.post(f"/rom/{self.code}/admin/ny-enhet/{player}")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.headers["Cache-Control"], "no-store")
        link = re.search(r'class="join-link" href="([^"]+)"', resp.text).group(1)
        self.assertIn('src="data:image/png;base64,', resp.text)  # its QR code
        return link.removeprefix("http://localhost")

    def test_a_player_moves_to_a_new_device_with_the_hosts_link(self):
        self.lobby()
        old, bo = self.join("Liv"), self.join("Bo")
        self.client.post(self.begin)
        self.client.post(f"/rom/{self.code}/admin/adjust", data={"player": 0, "delta": 100})
        phone = self.app.test_client()  # the cookie is gone: another browser, another phone
        self.assertEqual(phone.get(self.invite).status_code, 403)
        link = self.reconnect_link(0)
        self.assertTrue(link.startswith(self.invite + "/ny-enhet/"), link)
        # Opening the link (or a chat app's link preview) only asks.
        for _ in range(2):
            page = phone.get(link)
            self.assertEqual(page.status_code, 200)
            self.assertIn("Fortsett som Liv", page.text)
        self.assertEqual(old.get(self.invite + "/status").status_code, 200)
        resp = phone.post(link)
        self.assertEqual(resp.location, self.invite)
        self.assertIn('<h1>Liv</h1>', phone.get(self.invite).text)
        self.assertEqual(phone.get(self.invite + "/status").status_code, 200)
        self.assertEqual(old.get(self.invite + "/status").status_code, 403)  # let go
        self.assertEqual(bo.get(self.invite + "/status").status_code, 200)
        self.assertEqual(self.game.state.scores, [100, 0])
        # Once only.
        for client in (phone, self.app.test_client()):
            self.assertEqual(client.post(link).status_code, 410)
            self.assertIn("brukt eller utløpt", client.get(link).text)

    def test_a_new_reconnect_link_replaces_the_last(self):
        self.lobby()
        self.join("Liv")
        self.client.post(self.begin)
        first, second = self.reconnect_link(0), self.reconnect_link(0)
        phone = self.app.test_client()
        self.assertEqual(phone.post(first).status_code, 410)
        self.assertEqual(phone.post(second).status_code, 302)

    def test_a_reconnect_link_on_another_players_device(self):
        self.lobby()
        liv, bo = self.join("Liv"), self.join("Bo")
        self.client.post(self.begin)
        link = self.reconnect_link(0)
        self.assertIn("Denne enheten spiller nå som Bo", bo.get(link).text)
        self.assertEqual(liv.get(link).location, self.invite)  # already Liv's device: nothing to do
        bo.post(link)
        self.assertIn("<h1>Liv</h1>", bo.get(self.invite).text)
        self.assertEqual(liv.get(self.invite + "/status").status_code, 403)

    def test_reconnect_links_only_where_they_make_sense(self):
        self.lobby()
        self.join("Liv")
        self.assertIn("Ny enhet", self.client.get(f"/rom/{self.code}/admin").text)
        self.reconnect_link(0)  # in the lobby too: the name is taken, so joining again is refused
        self.assertEqual(self.client.post(f"/rom/{self.code}/admin/ny-enhet/1").status_code, 404)
        self.assertEqual(self.client.get(f"{self.invite}/ny-enhet/not-a-link").status_code, 410)
        self.client.post(f"/rom/{self.code}/avslutt", data={"confirm": "yes"})
        self.assertEqual(self.client.post(f"/rom/{self.code}/admin/ny-enhet/0").status_code, 409)
        self.start("test", ["A", "B"])  # typed-in players: no devices
        self.assertNotIn("Ny enhet", self.client.get(f"/rom/{self.code}/admin").text)
        self.assertEqual(self.client.post(f"/rom/{self.code}/admin/ny-enhet/0").status_code, 400)

    def test_reconnect_link_without_the_host_login(self):
        self.lobby()
        self.join("Liv")
        self.client = self.make_client(password="host")
        self.client.post(self.begin, auth=("", "host"))
        self.assertEqual(self.client.post(f"/rom/{self.code}/admin/ny-enhet/0").status_code, 401)
        resp = self.client.post(f"/rom/{self.code}/admin/ny-enhet/0", auth=("", "host"))
        link = re.search(r'class="join-link" href="http://localhost([^"]+)"', resp.text).group(1)
        phone = self.app.test_client()
        self.assertEqual(phone.get(link).status_code, 200)
        self.assertEqual(phone.post(link, headers={"Origin": "https://other.example"}).status_code, 403)
        self.assertEqual(phone.post(link).status_code, 302)

    def test_competing_buzzes_and_retry(self):
        self.lobby()
        devices = [self.join("Liv"), self.join("Per")]
        self.client.post(self.begin)
        self.client.post(f"/rom/{self.code}/sporsmal/0/0", follow_redirects=True)
        turn = devices[0].get(self.invite + "/status").json["turn"]
        ready = Barrier(2, timeout=5)

        def buzz(client):
            ready.wait()
            return client.post(self.invite + "/buzz", data={"turn": turn}).json["mine"]

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(buzz, devices))
        self.assertEqual(sum(results), 1)
        first, other = results.index(True), results.index(False)
        self.assertEqual(self.client.get(self.live).json["first"], first)
        self.assertIn(self.game.quiz["players"][first] + " svarer", self.client.get(f"/rom/{self.code}/vert").text)
        judge = f"/rom/{self.code}/sporsmal/0/0/judge"
        self.client.post(judge, data={"result": "correct", "player": other, "turn": turn})
        self.assertEqual(self.game.state.scores, [0, 0])
        self.client.post(judge, data={"result": "wrong", "player": first, "turn": turn}, follow_redirects=True)
        self.assertEqual(self.game.state.scores[first], -100)
        retry = devices[other].get(self.invite + "/status").json["turn"]
        self.assertTrue(retry)
        buzz_url = self.invite + "/buzz"
        self.assertFalse(devices[other].post(buzz_url, data={"turn": turn}).json["mine"])
        self.assertFalse(devices[first].post(buzz_url, data={"turn": retry}).json["mine"])
        self.assertTrue(devices[other].post(buzz_url, data={"turn": retry}).json["mine"])
        self.client.post(judge, data={"result": "correct", "player": other, "turn": retry})
        self.assertEqual(self.game.state.scores[other], 100)
        self.client.post(f"/rom/{self.code}/admin/undo")
        self.assertIsNone(devices[other].get(self.invite + "/status").json["turn"])
        self.client.post(f"/rom/{self.code}/admin/reset", data={"confirm": "yes"})
        self.client.post(f"/rom/{self.code}/sporsmal/0/0", follow_redirects=True)
        self.assertTrue(devices[first].get(self.invite + "/status").json["turn"])

    def test_buzz_only_on_live_unrevealed_regular_questions(self):
        self.lobby(daily_double="yes", daily_doubles="1")
        a = self.join("Liv")
        self.client.post(self.begin)
        dd = "{0.c}/{0.r}".format(self.game.state.daily_doubles[0])
        regular = next(q for q in ("0/0", "0/1") if q != dd)
        question = f"/rom/{self.code}/sporsmal/" + regular
        status = self.invite + "/status"
        for url in (f"/rom/{self.code}/brett", f"/rom/{self.code}/sporsmal/" + dd, question + "?test=1"):
            self.client.get(url)
            self.assertIsNone(a.get(status).json["turn"])
        self.client.post(question)
        turn = a.get(status).json["turn"]
        self.client.post(question + "/vis-svar")
        self.assertFalse(a.post(self.invite + "/buzz", data={"turn": turn}).json["mine"])
        self.client.post(question + "/judge", data={"result": "nobody", "turn": turn})
        self.assertIsNone(a.get(status).json["turn"])
        self.assertEqual(self.game.state.scores, [0])

    def test_undo_and_game_over(self):
        self.judge(0, 0, "correct", 0)
        self.client.post(f"/rom/{self.code}/admin/undo")
        self.assertEqual(self.game.state.scores, [0, 0])
        self.assertFalse(self.game.is_used(Tile(0, 0)))
        for c, r in [(0, 0), (0, 1), (1, 0)]:
            self.judge(c, r, "nobody")
        self.assertIn("Sluttresultat", self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True))

    def test_state_survives_restart(self):
        self.judge(0, 0, "correct", 1)
        self.make_client()
        self.assertEqual(self.game.state.scores, [0, 100])
        self.assertEqual(self.game.quiz["players"], ["A", "B"])

    def test_reset_requires_confirm(self):
        self.judge(0, 0, "correct", 0)
        self.assertEqual(self.client.post(f"/rom/{self.code}/admin/reset").status_code, 400)
        self.client.post(f"/rom/{self.code}/admin/reset", data={"confirm": "yes"})
        self.assertEqual(self.game.state.scores, [0, 0])

    def test_password_and_cross_site_post(self):
        client = self.make_client(password="s3cret")
        self.assertEqual(client.get("/").status_code, 401)
        auth = {"Authorization": "Basic " + base64.b64encode(b"host:s3cret").decode()}
        self.assertEqual(client.get("/", headers=auth).status_code, 200)
        resp = client.post(f"/rom/{self.code}/admin/undo", headers={**auth, "Origin": "https://evil.example"})
        self.assertEqual(resp.status_code, 403)

    def test_rules_page(self):
        page = self.client.get(f"/rom/{self.code}/regler").get_data(as_text=True)
        self.assertIn("Slik spiller vi", page)
        self.assertIn("2 kategorier · 3 spørsmål", page)
        self.assertIn(f'href="/rom/{self.code}/regler"', self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True))

    def test_host_view_qr_code(self):
        url = f"/rom/{self.code}/vertsvisning"
        self.assertIn(f'href="{url}"', self.client.get(f"/rom/{self.code}/brett").text)
        page = self.client.get(url, headers={"X-Forwarded-Proto": "https"}).text
        self.assertIn(f"<strong>https://localhost/rom/{self.code}/vert</strong>", page)
        self.assertIn('src="data:image/png;base64,', page)
        self.assertNotIn(f'href="/rom/{self.code}/vert"', page)  # a tap would show the answers on the TV
        self.assertIn(f'href="/rom/{self.code}/brett">← Brett', page)
        for c, r in [(0, 0), (0, 1), (1, 0)]:
            self.judge(c, r, "nobody")
        self.assertNotIn(f'href="{url}"', self.client.get(f"/rom/{self.code}/brett").text)  # the podium
        self.lobby()
        url = f"/rom/{self.code}/vertsvisning"
        self.assertIn(f'href="{url}"', self.client.get(f"/rom/{self.code}/brett").text)
        self.assertIn("← Påmelding", self.client.get(url).text)

    def test_host_view_qr_code_needs_the_password(self):
        client = self.make_client(password="hemmelig")
        for path in (f"/rom/{self.code}/vertsvisning", f"/rom/{self.code}/vert"):
            self.assertEqual(client.get(path).status_code, 401)

    def test_host_view_follows_tv(self):
        self.assertIn("Brettet vises", self.client.get(f"/rom/{self.code}/vert").get_data(as_text=True))
        self.client.post(f"/rom/{self.code}/sporsmal/0/1", follow_redirects=True)  # TV opens a question
        page = self.client.get(f"/rom/{self.code}/vert").get_data(as_text=True)
        self.assertIn("Q2", page)
        self.assertIn("A2", page)
        v = str(self.game.version)
        self.assertEqual(self.client.get(f"/rom/{self.code}/vert/panel?v={v}").status_code, 204)
        self.judge(0, 1, "wrong", 0)  # any change bumps the version
        panel = self.client.get(f"/rom/{self.code}/vert/panel?v={v}")
        self.assertEqual(panel.status_code, 200)
        self.assertIn("Feil: A", panel.get_data(as_text=True))
        self.client.post(f"/rom/{self.code}/sporsmal/0/1/tilbake")  # TV back on the board
        self.assertIn("Brettet vises", self.client.get(f"/rom/{self.code}/vert/panel").get_data(as_text=True))

    def test_bad_config_message(self):
        bad = self.tmp / "bad.json"
        bad.write_text(json.dumps({**QUIZ, "title": ""}))
        with self.assertRaisesRegex(ConfigError, "title"):
            load_quiz(bad)
        bad.write_text("{nope")
        with self.assertRaisesRegex(ConfigError, "invalid JSON"):
            load_quiz(bad)

    # --- music questions ---------------------------------------------------

    def music_quiz(self, *extra):
        """Upload and start a quiz whose first category has the given music questions."""
        self.media.mkdir(exist_ok=True)
        (self.media / "song.mp3").write_bytes(b"ID3" + bytes(range(256)) * 4)
        quiz = json.loads(json.dumps(QUIZ))
        for q in extra:
            quiz["categories"][0]["questions"].append({"value": 300, "question": "Låt?", "answer": "Svar", **q})
        resp = self.upload(quiz)
        if resp.status_code >= 400:
            raise ConfigError(resp.get_json()["error"])
        self.start("test", ["A", "B"])
        return self.client

    def assert_bad_music(self, fields, message):
        with self.assertRaisesRegex(ConfigError, message):
            self.music_quiz(fields)

    def test_music_validation(self):
        self.music_quiz({"youtube": "dQw4w9WgXcQ", "start": 30, "end": 45.5}, {"audio": "song.mp3"})
        self.assert_bad_music({"youtube": "https://youtu.be/dQw4w9WgXcQ"}, "11-character video ID")
        self.assert_bad_music({"youtube": "dQw4w9WgXc\"><x"}, "11-character video ID")
        self.assert_bad_music({"youtube": "dQw4w9WgXcQ", "audio": "song.mp3"}, "not both")
        self.assert_bad_music({"audio": "missing.mp3"}, "not found")
        self.assert_bad_music({"audio": "../kviss.db"}, "must be one of")
        self.assert_bad_music({"audio": "../media/song.mp3"}, "inside")
        self.assert_bad_music({"audio": "/etc/song.mp3"}, "inside")
        self.assert_bad_music({"youtube": "dQw4w9WgXcQ", "start": 20, "end": 10}, "'end'")
        self.assert_bad_music({"youtube": "dQw4w9WgXcQ", "start": -1}, "'start'")
        self.assert_bad_music({"youtube": "dQw4w9WgXcQ", "start": True}, "'start'")
        self.assert_bad_music({"start": 10}, "needs 'youtube' or 'audio'")
        self.assert_bad_music({"audio": "song\x00.mp3"}, "file name")
        self.assert_bad_music({"youtube": "dQw4w9WgXcQ", "start": "10"}, "'start' must be a number")

    def test_youtube_question_page(self):
        client = self.music_quiz({"youtube": "dQw4w9WgXcQ", "start": 30, "end": 45})
        page = client.post(f"/rom/{self.code}/sporsmal/0/2", follow_redirects=True).get_data(as_text=True)
        self.assertIn('data-youtube="dQw4w9WgXcQ"', page)
        self.assertIn('data-start="30" data-end="45"', page)
        self.assertNotIn("<iframe", page)  # the player is created hidden by app.js
        self.assertIn('class="clue-answer" hidden>Svar', page)
        self.assertNotIn("class=\"music", client.post(f"/rom/{self.code}/sporsmal/0/0", follow_redirects=True).get_data(as_text=True))

    def test_audio_question_and_media_route(self):
        client = self.music_quiz({"audio": "song.mp3", "start": 5})
        page = client.post(f"/rom/{self.code}/sporsmal/0/2", follow_redirects=True).get_data(as_text=True)
        self.assertIn(f'data-audio="/files/games/{self.code}/song.mp3"', page)
        self.assertIn(f'src="/files/games/{self.code}/song.mp3#t=5"', page)  # no-JS fallback starts at `start`
        resp = client.get(f"/files/games/{self.code}/song.mp3", headers={"Range": "bytes=0-9"})
        self.assertEqual(resp.status_code, 206)  # Safari needs Range support for audio
        self.assertEqual(resp.data, b"ID3" + bytes(range(7)))
        resp.close()
        # Only files the quiz uses are served.
        (self.media / "other.mp3").write_bytes(b"x")
        self.assertEqual(client.get(f"/files/games/{self.code}/other.mp3").status_code, 404)
        self.assertEqual(client.get(f"/files/games/{self.code}/../kviss.db").status_code, 404)

    def test_audio_name_is_normalized(self):
        client = self.music_quiz({"audio": "./song.mp3"})
        self.assertIn(f'data-audio="/files/games/{self.code}/song.mp3"', client.post(f"/rom/{self.code}/sporsmal/0/2", follow_redirects=True).get_data(as_text=True))
        resp = client.get(f"/files/games/{self.code}/song.mp3")
        self.assertEqual(resp.status_code, 200)
        resp.close()

    def test_media_needs_password(self):
        self.music_quiz({"audio": "song.mp3"})
        client = self.make_client(password="s3cret")
        self.assertEqual(client.get(f"/files/games/{self.code}/song.mp3").status_code, 401)

    def test_music_on_host_view_and_admin(self):
        client = self.music_quiz({"youtube": "dQw4w9WgXcQ", "start": 75, "end": 90})
        client.post(f"/rom/{self.code}/sporsmal/0/2", follow_redirects=True)
        self.assertIn("♪ YouTube dQw4w9WgXcQ,\n    1:15–1:30", client.get(f"/rom/{self.code}/vert").get_data(as_text=True))
        admin = client.get(f"/rom/{self.code}/admin").get_data(as_text=True)
        self.assertIn(f'href="/rom/{self.code}/sporsmal/0/2?test=1"', admin)
        self.assertIn("Svar", admin)

    def test_version_in_home_footer(self):
        with mock.patch.dict(os.environ, {"KVISS_VERSION": "v1.2.3"}):
            client = self.make_client()
        self.assertIn('<footer class="home-version muted">Kviss v1.2.3</footer>', client.get("/").get_data(as_text=True))
        self.assertNotIn("home-version", client.get(f"/rom/{self.code}/admin").get_data(as_text=True))

    def test_no_footer_without_version(self):
        with mock.patch.dict(os.environ, {"KVISS_VERSION": ""}), mock.patch("subprocess.run", side_effect=OSError):
            client = self.make_client()
        self.assertNotIn("home-version", client.get("/").get_data(as_text=True))

    def test_version_from_git_checkout(self):
        done = mock.Mock(stdout="v0.5.0-2-gabc1234\n")
        with mock.patch.dict(os.environ, {"KVISS_VERSION": ""}), mock.patch("subprocess.run", return_value=done):
            client = self.make_client()
        self.assertIn("Kviss v0.5.0-2-gabc1234</footer>", client.get("/").get_data(as_text=True))

    # --- quiz library and games ----------------------------------------------

    def test_no_game_goes_to_landing_page(self):
        self.db.unlink()
        client = self.make_client()
        self.assertIsNone(self.game)
        for url in ("/brett", "/vert", "/rom/ABCD/brett", "/rom/ABCD/vert", "/rom/ABCD/sporsmal/0/0", "/rom/ABCD/admin"):
            self.assertEqual(client.get(url).headers["Location"], "/", url)
        self.assertEqual(client.post("/rom/ABCD/admin/undo").headers["Location"], "/")
        home = client.get("/").get_data(as_text=True)
        self.assertIn("Ingen spill pågår", home)
        self.assertIn('href="/nytt"', home)
        self.assertIn("Ingen ferdige spill", home)
        self.assertIn("Ingen kviss er lagt inn", client.get("/nytt").get_data(as_text=True))
        self.assertIn("Ingen spill ennå", client.get("/admin").get_data(as_text=True))
        self.assertEqual(client.get("/files/games/ABCD/song.mp3").status_code, 404)
        self.assertEqual(client.get("/rom/ABCD/resultat").status_code, 404)

    def test_new_game_screen_lists_quizzes(self):
        self.upload({**QUIZ, "title": "Fredagskviss på Bærum"})
        page = self.client.get("/nytt").get_data(as_text=True)
        self.assertIn('href="/nytt/fredagskviss-pa-baerum"', page)
        self.assertIn('<td class="wide number">3</td>', page)  # questions
        self.assertEqual(page.count("Aldri spilt</span></td>"), 1)  # not the quiz started in setUp, which has a date:
        self.assertRegex(page, r'<td class="date">\d{1,2}\. [a-z]+\.? \d{4}\s+<small>1 gang</small></td>')
        # The last game's players are pre-filled.
        self.assertIn(">A\nB</textarea>", self.client.get("/nytt/fredagskviss-pa-baerum").get_data(as_text=True))
        self.assertEqual(self.client.get("/nytt/nope").status_code, 404)

    def test_rerun_quiz_with_other_players_keeps_history(self):
        self.judge(0, 0, "correct", 0)
        for c, r in [(0, 1), (1, 0)]:
            self.judge(c, r, "nobody")
        self.assertIn("Nytt spill", self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True))  # podium links to it
        first = self.game.code
        resp = self.start("test", ["Ola", "Kari", "Per"])
        self.assertEqual(resp.headers["Location"], f"/rom/{self.code}/brett")
        self.assertNotEqual(self.code, first)
        self.assertEqual(self.game.quiz["players"], ["Ola", "Kari", "Per"])
        self.assertEqual(self.game.state.scores, [0, 0, 0])
        self.assertIn("Ola", self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True))
        admin = self.client.get(f"/rom/{self.code}/admin").get_data(as_text=True)
        self.assertIn("1. A <strong>100</strong> · 2. B <strong>0</strong>", admin)
        self.assertIn(">Pågår</span>", admin)
        with sqlite3.connect(self.db) as db:  # the first game was played to the end, so it isn't ended early
            ended = db.execute("SELECT ended_at IS NOT NULL, finished_at IS NOT NULL FROM games ORDER BY id")
            self.assertEqual(ended.fetchall(), [(0, 1), (0, 0)])
        self.assertEqual(self.client.get(f"/rom/{first}/brett").status_code, 200)  # its podium can still be opened

    def test_landing_page_shows_current_and_past_games(self):
        home = self.client.get("/").get_data(as_text=True)
        self.assertIn("Pågående spill", home)
        self.assertIn("0 av 3 spørsmål spilt", home)
        self.assertIn(f'href="/rom/{self.code}/brett">Fortsett →', home)
        self.assertIn(f'href="/rom/{self.code}/vert"', home)
        self.assertIn('href="/nytt"', home)
        self.assertIn("Ingen ferdige spill", home)  # the current game isn't listed as a past one
        self.judge(0, 0, "correct", 1)
        first = self.game.code
        self.start("test", ["C", "D"])
        home = self.client.get("/").get_data(as_text=True)  # both games are in progress
        self.assertIn(f'href="/rom/{first}/brett">Fortsett →', home)
        self.assertIn(f'href="/rom/{self.code}/brett">Fortsett →', home)
        self.assertIn("Ingen ferdige spill", home)
        self.client.post(f"/rom/{first}/avslutt", data={"confirm": "yes"})
        home = self.client.get("/").get_data(as_text=True)
        self.assertNotIn(f'href="/rom/{first}/brett">Fortsett →', home)
        self.assertNotIn(f'href="/rom/{first}/vert"', home)
        self.assertIn(f'href="/rom/{first}/resultat"', home)
        self.assertIn("🏆 B", home)
        self.assertIn("1 av 3 spørsmål</td>", home)
        for c, r in [(0, 0), (0, 1), (1, 0)]:
            self.judge(c, r, "nobody")
        # Played to the end: no longer ongoing, listed with the past games, its podium still a click away.
        home = self.client.get("/").get_data(as_text=True)
        self.assertIn("Ingen spill pågår", home)
        self.assertIn(f'href="/rom/{self.code}/brett">Se sluttresultat for Test →', home)
        self.assertIn(f'href="/rom/{self.code}/resultat"', home)
        self.assertIn("Hele spillet</td>", home)

    def finished_at(self, game_id=None):
        with sqlite3.connect(self.db) as db:
            return db.execute("SELECT finished_at FROM games WHERE id = ?",
                              (game_id or self.game.id,)).fetchone()[0]

    def test_game_is_finished_when_the_winner_is_announced(self):
        self.judge(0, 0, "correct", 0)
        self.judge(0, 1, "nobody")
        self.assertIsNone(self.finished_at())
        self.judge(1, 0, "correct", 1)
        finished = self.finished_at()
        self.assertIsNotNone(finished)
        self.assertEqual(self.game.finished_at, finished)
        self.assertEqual(self.game.status(), "finished")
        page = self.client.get(f"/rom/{self.code}/resultat").get_data(as_text=True)
        self.assertIn(", ferdig ", page)
        self.assertNotIn("pågår", page)
        self.assertIn(f'href="/rom/{self.code}/brett">Til brettet</a>', page)  # still on the TV
        self.assertNotIn(">Pågår</span>", self.client.get(f"/rom/{self.code}/admin").get_data(as_text=True))
        self.assertNotIn("Avslutt spillet som pågår", self.client.get("/nytt/test").get_data(as_text=True))
        # Undo takes the last answer back, so the game is on again; finishing it again sets a new time.
        self.client.post(f"/rom/{self.code}/admin/undo")
        self.assertIsNone(self.finished_at())
        self.assertEqual(self.game.status(), "ongoing")
        self.assertIn("pågår", self.client.get(f"/rom/{self.code}/resultat").get_data(as_text=True))
        self.judge(1, 0, "nobody")
        self.assertIsNotNone(self.finished_at())
        self.client.post(f"/rom/{self.code}/admin/reset", data={"confirm": "yes"})
        self.assertIsNone(self.finished_at())
        # It survives a restart, and a newer game doesn't change when it finished.
        self.judge(0, 0, "nobody")
        self.judge(0, 1, "nobody")
        self.judge(1, 0, "nobody")
        finished, first = self.finished_at(), self.game.id
        self.client = self.make_client()
        self.assertEqual(self.game.finished_at, finished)
        self.start("test", ["C", "D"])
        self.assertEqual(self.finished_at(first), finished)
        self.assertIsNone(self.finished_at())

    def test_game_with_a_final_is_finished_after_the_final(self):
        self.start_with_final()
        for c, r in [(0, 0), (0, 1), (1, 0)]:
            self.judge(c, r, "nobody")
        self.assertTrue(self.game.board_done())
        self.assertIsNone(self.finished_at())  # the final is still to come
        self.assertIn("pågår", self.client.get(f"/rom/{self.code}/resultat").get_data(as_text=True))
        self.client.post(f"/rom/{self.code}/finale/sporsmal")  # nobody above 0: straight to the podium
        self.assertIsNotNone(self.finished_at())

    def test_abandoned_game_is_not_finished(self):
        self.judge(0, 0, "correct", 0)
        first, first_id = self.code, self.game.id
        self.end()
        self.assertIsNone(self.finished_at(first_id))
        page = self.client.get(f"/rom/{first}/resultat").get_data(as_text=True)
        self.assertIn(", avsluttet ", page)
        self.assertNotIn(", ferdig ", page)

    def test_landing_page_names_every_tied_winner(self):
        self.judge(0, 0, "correct", 0)
        self.judge(1, 0, "correct", 1)
        self.end()
        self.assertIn("🏆 A og B", self.client.get("/").get_data(as_text=True))
        self.start("test", ["A", "B", "C"])
        for player, (c, r) in enumerate([(0, 0), (1, 0)]):
            self.judge(c, r, "correct", player)
        self.client.post(f"/rom/{self.code}/admin/adjust", data={"player": "2", "delta": "100"})
        self.end()
        self.assertIn("🏆 A, B og C", self.client.get("/").get_data(as_text=True))

    def test_results_page(self):
        self.judge(0, 0, "wrong", 0)
        self.judge(0, 0, "correct", 1)
        self.judge(0, 1, "nobody")
        first = self.code
        page = self.client.get(f"/rom/{first}/resultat").get_data(as_text=True)
        self.assertIn("pågår", page)  # the current game, read live
        self.assertIn(f'href="/rom/{first}/brett">Fortsett', page)
        self.end()
        self.start("test", ["C", "D"])
        page = self.client.get(f"/rom/{first.lower()}/resultat").get_data(as_text=True)  # any letter case
        self.assertIn("avsluttet", page)
        self.assertIn(f'href="/rom/{first}/brett">Fortsett', page)  # an ended game can still be played on
        self.assertIn("1.</span> B", page)
        self.assertIn('class="negative">-100', page)
        self.assertIn("✓ B", page)
        self.assertIn("✗ A", page)
        self.assertIn("Ingen", page)  # (0, 1): nobody
        self.assertIn('class="unplayed"', page)  # (1, 0) was never played
        self.assertIn("&lt;script&gt;", page)  # question text is escaped in the tooltip
        self.assertIn(f'href="/rom/{first}/resultat"', self.client.get(f"/rom/{self.code}/admin").get_data(as_text=True))
        self.assertEqual(self.client.get("/rom/NOPE1/resultat").status_code, 404)

    def test_game_name(self):
        page = self.client.get("/nytt/test").get_data(as_text=True)
        self.assertRegex(page, r'name="name" type="text" maxlength="80" value="Test · \d\d\.\d\d\.\d{4}"')
        self.judge(0, 0, "correct", 0)
        first = self.code
        self.start("test", ["C", "D"], name="  Julebord <2026>  ")
        self.assertEqual(self.game.name, "Julebord <2026>")  # trimmed, stored as typed
        for url in (f"/rom/{self.code}/brett", "/", f"/rom/{self.code}/vert", f"/rom/{self.code}/admin", f"/rom/{self.code}/resultat"):
            page = self.client.get(url).get_data(as_text=True)
            self.assertIn("Julebord &lt;2026&gt;", page, url)
            self.assertNotIn("Julebord <2026>", page, url)
        self.assertIn("<title>Julebord &lt;2026&gt;</title>", self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True))
        self.assertIn('<span class="muted">Test</span>', self.client.get("/").get_data(as_text=True))  # the quiz
        # Left empty, the game is named after the quiz.
        self.assertEqual(self.client.get(f"/rom/{first}/resultat").status_code, 200)
        self.start("test", ["E", "F"], name="   ")
        self.assertEqual(self.game.name, "Test")
        with sqlite3.connect(self.db) as db:
            names = db.execute("SELECT name FROM games ORDER BY id").fetchall()
        # setUp's game (no name given), Julebord and the new one.
        self.assertEqual(names, [(None,), ("Julebord <2026>",), (None,)])

    def test_game_name_too_long(self):
        resp = self.start("test", ["C", "D"], name="x" * 81)
        self.assertEqual(resp.status_code, 400)
        page = resp.get_data(as_text=True)
        self.assertIn("maks 80 tegn", page)
        self.assertIn('value="' + "x" * 81 + '"', page)  # what was typed is kept
        self.assertEqual(self.game.quiz["players"], ["A", "B"])

    def test_database_from_before_game_names(self):
        self.db.unlink()
        with sqlite3.connect(self.db) as db:  # the version 1 schema, with a game in progress
            db.executescript("""
                CREATE TABLE quizzes (id INTEGER PRIMARY KEY, slug TEXT NOT NULL UNIQUE, title TEXT NOT NULL,
                    data TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE games (id INTEGER PRIMARY KEY, quiz_id INTEGER REFERENCES quizzes(id) ON DELETE SET NULL,
                    quiz TEXT NOT NULL, players TEXT NOT NULL, state TEXT NOT NULL, started_at TEXT NOT NULL,
                    ended_at TEXT);
                PRAGMA user_version = 1;
            """)
            db.execute("INSERT INTO games (quiz, players, state, started_at) VALUES (?, ?, ?, ?)",
                       (json.dumps({k: v for k, v in QUIZ.items() if k != "players"}), '["A", "B"]',
                        json.dumps({"scores": [100, 0], "used": {"0-0": 0}, "wrong": {}, "history": [{}]}),
                        "2026-01-01T20:00:00+00:00"))
        client = self.make_client()
        self.assertEqual(self.game.name, "Test")
        self.assertIn("<h1>Test</h1>", client.get(f"/rom/{self.code}/brett").get_data(as_text=True))
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 7)
        self.make_client()  # opening it again doesn't try to add the column twice

    def test_quizzes_lose_their_suggested_players_and_games_keep_theirs(self):
        self.judge(0, 0, "correct", 0)
        code = self.code
        with sqlite3.connect(self.db) as db:  # as version 5 stored them
            old = json.dumps({**QUIZ, "title": "Blåbær", "players": ["Rød", "Blå"]}, ensure_ascii=False)
            db.execute("UPDATE quizzes SET title = 'Blåbær', data = ?", (old,))
            db.execute("INSERT INTO games (quiz, players, state, started_at, ended_at, code) "
                       "SELECT ?, players, state, started_at, started_at, 'GAML' FROM games", (old,))
            db.execute("PRAGMA user_version = 5")
            games = db.execute("SELECT * FROM games ORDER BY id").fetchall()
        for _ in range(2):  # opening it again changes nothing more
            client = self.make_client()
            quiz = client.get("/api/quizzes/test").get_json()
            self.assertEqual((quiz["title"], quiz["categories"]), ("Blåbær", QUIZ["categories"]))
            self.assertNotIn("players", quiz)
            with sqlite3.connect(self.db) as db:
                self.assertNotIn("players", json.loads(db.execute("SELECT data FROM quizzes").fetchone()[0]))
                self.assertEqual(db.execute("SELECT * FROM games ORDER BY id").fetchall(), games)
        for game in ("GAML", code):  # over, and in progress: both with their own players
            found = client.application.config["KVISS"].get(game)
            self.assertEqual((found.quiz["players"], found.state.scores), (["A", "B"], [100, 0]))

    def test_database_from_before_finished_games(self):
        self.db.unlink()
        quiz = json.dumps({k: v for k, v in QUIZ.items() if k != "players"})
        played = {"scores": [100, 0], "used": {"0-0": 0, "0-1": None, "1-0": None}, "wrong": {}, "history": [{}]}
        halfway = {"scores": [100, 0], "used": {"0-0": 0}, "wrong": {}, "history": [{}]}
        final_left = {**played, "final": {"phase": "answer"}}
        with sqlite3.connect(self.db) as db:  # the version 2 schema: no finished_at
            db.executescript("""
                CREATE TABLE quizzes (id INTEGER PRIMARY KEY, slug TEXT NOT NULL UNIQUE, title TEXT NOT NULL,
                    data TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE games (id INTEGER PRIMARY KEY, quiz_id INTEGER REFERENCES quizzes(id) ON DELETE SET NULL,
                    quiz TEXT NOT NULL, name TEXT, players TEXT NOT NULL, state TEXT NOT NULL,
                    started_at TEXT NOT NULL, ended_at TEXT);
                PRAGMA user_version = 2;
            """)
            for state, ended in [(played, "2026-01-01T22:00:00+00:00"), (halfway, "2026-01-02T22:00:00+00:00"),
                                 (final_left, "2026-01-03T22:00:00+00:00"), (played, None)]:
                db.execute("INSERT INTO games (quiz, players, state, started_at, ended_at) VALUES (?, ?, ?, ?, ?)",
                           (quiz, '["A", "B"]', json.dumps(state), "2026-01-01T20:00:00+00:00", ended))
        self.make_client()
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 7)
            rows = db.execute("SELECT finished_at FROM games ORDER BY id").fetchall()
        self.assertEqual(rows[:3], [("2026-01-01T22:00:00+00:00",), (None,), (None,)])
        self.assertIsNotNone(rows[3][0])  # the current game, played to the end
        self.assertEqual(self.game.status(), "finished")
        with sqlite3.connect(self.db) as db:  # every game got a code, and the one-current-game rule is gone
            codes = [row[0] for row in db.execute("SELECT code FROM games")]
            indexes = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'index'")]
        self.assertEqual(len(set(codes)), 4)
        self.assertTrue(all(len(code) == 4 for code in codes))
        self.assertNotIn("one_current_game", indexes)
        self.make_client()  # opening it again doesn't try to add the column twice

    def test_starting_a_game_keeps_a_lobby_with_players(self):
        self.lobby()
        first, invite = self.code, self.invite
        a = self.join("Ada")
        self.lobby()  # another game, on another TV
        self.assertEqual(self.client.get(f"/api/games/{first}/live").get_json(), {"players": ["Ada"]})
        self.assertEqual(a.get(invite + "/status").status_code, 200)
        self.assertNotIn("Ada", self.game.players)
        # Started, with the first question on the TV but nothing scored: still there after a third game.
        self.client.post(f"/rom/{first}/start")
        self.client.post(f"/rom/{first}/sporsmal/0/0", follow_redirects=True)
        self.start("test", ["C", "D"])
        turn = a.get(invite + "/status").get_json()["turn"]
        self.assertTrue(turn)
        self.assertTrue(a.post(invite + "/buzz", data={"turn": turn}).get_json()["mine"])

    def test_ending_a_lobby_nobody_joined(self):
        self.lobby()
        self.assertIn(f'href="/rom/{self.code}/admin"', self.client.get(f"/rom/{self.code}/brett").text)
        self.end()
        self.assertEqual(self.game.status(), "abandoned")
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn(f'href="/rom/{self.code}/resultat"', home.text)

    def test_game_codes_are_unique(self):
        with sqlite3.connect(self.db) as db, self.assertRaises(sqlite3.IntegrityError):
            db.execute("INSERT INTO games (quiz, players, state, started_at, code) VALUES ('{}', '[]', '{}', 'x', ?)",
                       (self.code,))

    def test_every_game_has_its_own_code_and_address(self):
        first = self.code
        self.assertRegex(first, r"^[A-HJ-NP-Z2-9]{4}$")
        self.judge(0, 0, "correct", 0)
        self.start("test", ["C", "D"])
        second = self.code
        self.assertNotEqual(first, second)
        # Without a code, the start pages lead to the newest game.
        self.assertEqual(self.client.get("/brett").headers["Location"], f"/rom/{second}/brett")
        self.assertEqual(self.client.get("/vert").headers["Location"], f"/rom/{second}/vert")
        self.assertEqual(self.client.get("/admin").headers["Location"], f"/rom/{second}/admin")
        # The old game is still there, at its own code, and its pages link to its own pages.
        board = self.client.get(f"/rom/{first.lower()}/brett").get_data(as_text=True)
        self.assertIn(f'action="/rom/{first}/sporsmal/0/1"', board)
        self.assertIn(f'href="/rom/{first}/admin"', board)
        self.assertIn("A</span>", board)
        self.judge(0, 1, "correct", 1)  # on the newest game
        self.client.post(f"/rom/{first}/sporsmal/0/1/judge", data={"result": "correct", "player": "0"})
        app = self.app.config["KVISS"]
        self.assertEqual(app.get(first).state.scores, [300, 0])
        self.assertEqual(app.get(second).state.scores, [0, 200])
        self.assertIs(app.get(first), app.get(first.lower()))  # one Game per code, shared by every request

    def test_old_game_shows_a_banner_for_the_newer_game(self):
        first = self.code
        self.assertIn(f'data-newer-poll="/api/games/{first}/newer" hidden>', self.client.get(f"/rom/{first}/brett").text)
        self.assertEqual(self.client.get(f"/api/games/{first}/newer").status_code, 204)
        self.judge(0, 0, "correct", 0)
        self.start("test", ["C", "D"], name="Runde 2")
        second = self.code
        self.assertEqual(self.client.get(f"/api/games/{first}/newer").get_json(),
                         {"name": "Runde 2", "url": f"/rom/{second}/brett"})
        for url in (f"/rom/{first}/brett", f"/rom/{first}/sporsmal/0/1", f"/rom/{first}/vert", f"/rom/{first}/admin"):
            page = self.client.get(url, follow_redirects=True).get_data(as_text=True)
            self.assertIn("Nytt spill startet: <strong data-newer-name>Runde 2</strong>", page, url)
            self.assertIn(f'href="/rom/{second}/brett">Åpne →', page, url)
        # Only a banner: the old board doesn't move on by itself, and the results page has none.
        self.assertNotIn("data-newer-poll", self.client.get(f"/rom/{first}/resultat").get_data(as_text=True))
        page = self.client.get(f"/rom/{second}/brett").get_data(as_text=True)
        self.assertIn('data-newer-poll="/api/games/' + second + '/newer" hidden>', page)
        self.assertEqual(self.client.get(f"/api/games/{second}/newer").status_code, 204)

    def test_avslutt_ends_a_game_without_starting_another(self):
        self.judge(0, 0, "correct", 0)
        code = self.code
        self.assertIn("Avslutt spill", self.client.get(f"/rom/{code}/admin").get_data(as_text=True))
        self.assertEqual(self.client.post(f"/rom/{code}/avslutt").status_code, 400)
        self.assertEqual(self.game.status(), "ongoing")
        resp = self.client.post(f"/rom/{code}/avslutt", data={"confirm": "yes"})
        self.assertEqual(resp.headers["Location"], f"/rom/{code}/resultat")
        self.assertEqual(self.game.status(), "abandoned")
        self.assertNotIn("Avslutt spill", self.client.get(f"/rom/{code}/admin").get_data(as_text=True))
        home = self.client.get("/").get_data(as_text=True)
        self.assertIn("Ingen spill pågår", home)
        self.assertIn("1 av 3 spørsmål</td>", home)
        # Nothing to cut short any more, so a new game starts without the checkbox.
        self.assertEqual(self.start("test", ["C", "D"]).status_code, 302)
        self.assertNotEqual(self.code, code)

    def test_slett_removes_a_game_for_good(self):
        first = self.code
        self.judge(0, 0, "correct", 0)
        self.start("test", ["Ola", "Kari"])
        code = self.code
        self.assertIn("Slett spill", self.client.get(f"/rom/{code}/admin").text)
        self.assertEqual(self.client.post(f"/rom/{code}/slett").status_code, 400)  # not confirmed
        self.assertEqual(self.code, code)
        self.assertEqual(self.client.post(f"/rom/{code}/slett", data={"confirm": "yes"}).location, "/")
        self.assertEqual(self.code, first)  # /brett and the start page lead to the game before it
        self.assertEqual(self.client.get("/api/games").json[0]["code"], first)
        self.assertNotIn(code, self.client.get("/").text)
        self.assertEqual(self.client.get(f"/rom/{code}/resultat").status_code, 404)
        self.assertEqual(self.client.get(f"/rom/{code}/vert/panel").status_code, 410)
        self.assertEqual(self.client.get(f"/rom/{code}/brett").location, "/")
        self.assertEqual(self.client.post(f"/rom/{code}/slett", data={"confirm": "yes"}).location, "/")
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT code FROM games").fetchall(), [(first,)])
        self.assertEqual(self.game.state.scores, [100, 0])
        self.assertEqual(self.client.get("/api/quizzes/test").status_code, 200)  # the quiz stays

    def test_slett_removes_an_ended_game_from_history_and_statistics(self):
        self.judge(0, 0, "correct", 0)
        self.end()
        code = self.code
        self.assertIn(code, self.client.get("/").text)
        self.assertNotIn("Ingen statistikk ennå", self.client.get("/statistikk").text)
        for page in ("admin", "resultat"):
            self.assertIn(f'action="/rom/{code}/slett"', self.client.get(f"/rom/{code}/{page}").text)
        self.client.post(f"/rom/{code}/slett", data={"confirm": "yes"})
        self.assertIsNone(self.game)
        self.assertIn("Ingen ferdige spill", self.client.get("/").text)
        self.assertIn("Ingen statistikk ennå", self.client.get("/statistikk").text)
        self.assertEqual(self.client.get("/admin").status_code, 200)

    def test_a_late_change_to_a_deleted_game_leaves_the_next_game_alone(self):
        kviss, old = self.app.config["KVISS"], self.game
        kviss.delete(old)
        self.start("test", ["C", "D"])
        self.assertEqual(self.game.id, old.id)  # SQLite uses the id again
        with self.assertRaises(Stale):
            old.execute(AdjustScore(player=0, delta=100))
        kviss.end(old)
        kviss.delete(old)
        row = kviss.store.game_by_code(self.code)
        self.assertEqual((json.loads(row["state"])["scores"], row["ended_at"]), ([0, 0], None))

    def test_player_link_is_gone_once_the_game_is_deleted(self):
        self.lobby()
        a = self.join("Ada")
        self.client.post(f"/rom/{self.code}/slett", data={"confirm": "yes"})  # also from the lobby
        self.assertEqual(a.get(self.invite).status_code, 410)
        self.assertEqual(a.get(self.invite + "/status").status_code, 410)

    def test_starting_a_game_leaves_the_others_in_progress(self):
        self.judge(0, 0, "correct", 0)
        first = self.game
        self.assertNotIn("Avslutt spillet som pågår", self.client.get("/nytt/test").get_data(as_text=True))
        self.assertEqual(self.start("test", ["C", "D"]).status_code, 302)  # no checkbox to tick
        self.assertEqual(self.game.quiz["players"], ["C", "D"])
        self.assertEqual(first.status(), "ongoing")
        self.judge(0, 1, "correct", 1)  # on the new game; the first one carries on as it was
        self.client.post(f"/rom/{first.code}/sporsmal/0/1/judge", data={"result": "correct", "player": "0"})
        self.assertEqual(first.state.scores, [300, 0])
        # Also one where nothing is scored (any more).
        second = self.code
        self.client.post(f"/rom/{second}/admin/undo")
        self.start("test", ["E", "F"])
        self.assertEqual([g.code for g in self.app.config["KVISS"].ongoing()], [self.code, second, first.code])

    def test_player_link_is_gone_once_the_game_is_ended(self):
        self.lobby()
        a = self.join("Ada")
        self.assertEqual(a.get(self.invite).status_code, 200)
        self.client.post(f"/rom/{self.code}/avslutt", data={"confirm": "yes"})
        self.assertEqual(a.get(self.invite).status_code, 410)
        self.assertEqual(a.get(self.invite + "/status").status_code, 410)
        # A guessed code: no such game, or a game without players' devices.
        self.assertEqual(a.get("/spill/ZZZZZ").status_code, 410)
        self.start("test", ["C", "D"])
        self.assertEqual(a.get(f"/spill/{self.code}").status_code, 410)

    def test_join_key_in_the_players_link(self):
        self.app = create_app(self.db, password="host", media_dir=self.media, seed=[], join_key="k7xq2m")
        self.client = self.app.test_client()
        self.client.post("/nytt/test", data={"dynamic": "yes"}, auth=("", "host"))
        self.invite = f"/spill/K7XQ2M-{self.code}"
        lobby = self.client.get(f"/rom/{self.code}/brett", auth=("", "host")).text
        self.assertIn(f"http://localhost{self.invite}<", lobby)  # the link under the QR code
        a = self.join("Liv")
        page = a.get(self.invite)
        self.assertEqual(page.headers["Referrer-Policy"], "same-origin")
        self.assertIn(f'data-buzz-url="{self.invite}/buzz"', page.text)
        self.assertEqual(a.get(self.invite + "/status").status_code, 200)
        # Typed without the hyphen, or in lower case: the same game.
        for typed in (f"/spill/K7XQ2M{self.code}", f"/spill/k7xq2m-{self.code.lower()}"):
            self.assertIn("Liv", a.get(typed).text)
        # Without the key, or with a wrong one, there is no such page, whether or not the game exists: it is
        # behind the host password like any other unknown address.
        for url in (f"/spill/{self.code}", f"/spill/K7XQ2N-{self.code}", f"/spill/K7XQ2M-X{self.code}",
                    f"/spill/-{self.code}", f"/spill/{self.code}/status", "/spill/K7XQ2M"):
            self.assertEqual(a.get(url).status_code, 401, url)
            self.assertEqual(a.get(url, auth=("", "host")).status_code, 404, url)
        self.assertEqual(a.get("/spill/K7XQ2M-ZZZZ").status_code, 410)  # right key, no such game
        self.assertNotIn("Referrer-Policy", self.client.get("/", auth=("", "host")).headers)

    def test_join_key_must_be_typeable(self):
        for key in ("K7XQ2", "K7XQ2M/", "K7XQ2M-", "K7XQ0M", "K7X Q2M", "K7XQ2M*"):
            with self.assertRaises(ValueError, msg=key):
                create_app(self.db, password="", media_dir=self.media, seed=[], join_key=key)
        with mock.patch.dict(os.environ, {"KVISS_JOIN_KEY": " k7xq2m "}):
            app = create_app(self.db, password="", media_dir=self.media, seed=[])
        with app.test_request_context():
            self.assertEqual(flask.url_for("players.join", code="ABCD"), "/spill/K7XQ2M-ABCD")


    def test_player_names_are_checked(self):
        for names, message in [([" ", ""], "minst én"), (["Ola", "ola"], "samme navn"),
                               (["x" * 41], "maks 40"), ([str(i) for i in range(31)], "Maks 30")]:
            resp = self.start("test", names)
            self.assertEqual(resp.status_code, 400)
            self.assertIn(message, resp.get_data(as_text=True))
        self.start("test", ["  Ola  ", "", "Kari"])
        self.assertEqual(self.game.quiz["players"], ["Ola", "Kari"])

    def test_editing_a_quiz_does_not_change_running_game(self):
        self.judge(0, 0, "correct", 0)
        changed = json.loads(json.dumps(QUIZ))
        changed["categories"][0]["questions"][1]["question"] = "Changed"
        resp = self.upload(changed)
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.get_json()["created"])
        self.assertIn("Q2", self.client.post(f"/rom/{self.code}/sporsmal/0/1", follow_redirects=True).get_data(as_text=True))
        self.assertEqual(self.game.state.scores, [100, 0])
        self.start("test", ["A", "B"])
        self.assertIn("Changed", self.client.post(f"/rom/{self.code}/sporsmal/0/1", follow_redirects=True).get_data(as_text=True))

    def test_deleting_a_quiz_keeps_games(self):
        self.judge(0, 0, "correct", 1)
        self.assertEqual(self.client.delete("/api/quizzes/test").status_code, 204)
        self.assertEqual(self.client.delete("/api/quizzes/test").status_code, 404)
        self.assertIn("Q1", self.client.get(f"/rom/{self.code}/sporsmal/0/0").get_data(as_text=True))  # still playable
        self.make_client()
        self.assertEqual(self.game.state.scores, [0, 100])
        self.assertIn("<strong>Test</strong>", self.client.get(f"/rom/{self.code}/admin").get_data(as_text=True))

    # --- JSON API ------------------------------------------------------------

    def test_api_upload_list_and_download(self):
        resp = self.upload({**QUIZ, "title": "Ny kviss", "slug": "ny-1"})
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.get_json()["slug"], "ny-1")
        self.assertTrue(resp.get_json()["created"])
        listing = self.client.get("/api/quizzes").get_json()
        self.assertEqual([q["slug"] for q in listing], ["ny-1", "test"])
        self.assertEqual(listing[1]["plays"], 1)
        self.assertEqual(listing[1]["questions"], 3)
        quiz = self.client.get("/api/quizzes/ny-1").get_json()
        self.assertNotIn("players", quiz)  # QUIZ has them, as older files do: accepted, but not kept
        self.assertEqual(quiz["categories"], QUIZ["categories"])
        self.assertEqual(self.upload(quiz).status_code, 200)  # round trip: same slug, replaced
        self.assertEqual(self.client.get("/api/quizzes/nope").status_code, 404)

    def test_api_questions_across_quizzes(self):
        final = {"category": "Elver", "question": "Lengst?", "answer": "Nilen"}
        self.upload({"title": "Andre", "categories": [{"name": "Musikk", "questions": [
            {"value": 300, "question": "Artist?", "answer": "a-ha", "youtube": "dQw4w9WgXcQ", "start": 5}]}],
            "final": final})
        found = [q for q in self.client.get("/api/questions").get_json() if q["quiz"]["slug"] == "andre"]
        source = {"slug": "andre", "title": "Andre"}
        self.assertEqual(found, [
            {"quiz": source, "category": "Musikk", "category_index": 0, "final": False, "question": {
                "value": 300, "question": "Artist?", "answer": "a-ha", "youtube": "dQw4w9WgXcQ", "start": 5}},
            {"quiz": source, "category": "Elver", "category_index": None, "final": True,
             "question": {"question": "Lengst?", "answer": "Nilen"}}])
        everything = self.client.get("/api/questions").get_json()
        self.assertEqual({q["quiz"]["slug"] for q in everything}, {"andre", "test"})

    def test_api_rejects_bad_quizzes(self):
        resp = self.client.post("/api/quizzes", data="{nope")
        self.assertEqual(resp.status_code, 400)
        resp = self.client.post("/api/quizzes", data="{nope", content_type="application/json")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("invalid JSON", resp.get_json()["error"])
        for quiz, message in [([], "object"), ({**QUIZ, "title": ""}, "'title'"),
                              ({**QUIZ, "title": "!!"}, "slug"), ({**QUIZ, "slug": "Bad Slug"}, "'slug'"),
                              ({**QUIZ, "categories": []}, "categories")]:
            resp = self.upload(quiz)
            self.assertEqual(resp.status_code, 400, quiz)
            self.assertIn(message, resp.get_json()["error"])
        resp = self.client.post("/api/quizzes", data="[" * 100000, content_type="application/json")
        self.assertEqual(resp.status_code, 400)

    def test_api_quiz_types_are_strict(self):
        def question(**fields):
            return {"value": 100, "question": "Q", "answer": "A", **fields}
        quiz = {"title": "T", "categories": [{"name": "Sport", "questions": [
            question(value="100"), question(value=True), question(anwser="typo"), question(question="  ")]}]}
        resp = self.upload(quiz)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.get_json()["problems"], [  # every problem at once, located by category name
            "category 'Sport', question #1, 'value' must be a whole number",
            "category 'Sport', question #2, 'value' must be a whole number",
            "category 'Sport', question #3, 'anwser' is not a known field (check the spelling)",
            "category 'Sport', question #4, 'question' must not be empty",
        ])
        # Python's json module accepts these, but they are not numbers a clip can use.
        for number in ("Infinity", "NaN"):
            body = ('{"title": "T", "categories": [{"name": "S", "questions": [{"value": 1, "question": "q", '
                    f'"answer": "a", "youtube": "dQw4w9WgXcQ", "end": {number}}}]}}]}}')
            resp = self.client.post("/api/quizzes", data=body, content_type="application/json")
            self.assertEqual(resp.status_code, 400, number)
        resp = self.upload({**QUIZ, "title": "  Mellomrom  ", "slug": None})
        self.assertEqual(resp.get_json()["slug"], "mellomrom")
        self.assertEqual(self.client.get("/api/quizzes/mellomrom").get_json()["title"], "Mellomrom")

    def test_api_rejects_large_uploads(self):
        resp = self.client.post("/api/quizzes", data=b" " * (2 * 1024 * 1024), content_type="application/json")
        self.assertEqual(resp.status_code, 413)

    def test_tampered_forms_are_rejected(self):
        for path, data in [(f"/rom/{self.code}/sporsmal/0/0/judge", {"result": "steal"}), (f"/rom/{self.code}/sporsmal/0/0/judge", {"result": "correct"}),
                           (f"/rom/{self.code}/sporsmal/0/0/judge", {"result": "correct", "player": "x"}),
                           (f"/rom/{self.code}/admin/adjust", {"player": "0", "delta": "9" * 5000}), (f"/rom/{self.code}/admin/adjust", {"player": "-1", "delta": "1"}),
                           (f"/rom/{self.code}/admin/undo", {"next": "https://evil.example"})]:
            self.assertEqual(self.client.post(path, data=data).status_code, 400, (path, data))
        self.assertEqual(self.game.state.scores, [0, 0])
        self.assertFalse(self.game.can_undo())
        self.client.post(f"/rom/{self.code}/admin/adjust", data={"player": "1", "delta": "-100"})
        self.assertEqual(self.game.state.scores, [0, -100])
        self.assertEqual(self.client.post(f"/rom/{self.code}/admin/undo", data={"next": "admin"}).headers["Location"], f"/rom/{self.code}/admin")

    def upload_files(self, *files, client=None, **kwargs):
        data = {"files": [(io.BytesIO(body), name) for name, body in files]}
        return (client or self.client).post("/kviss/importer", data=data, content_type="multipart/form-data", **kwargs)

    def test_upload_page(self):
        page = self.client.get("/kviss/importer").get_data(as_text=True)
        self.assertIn('type="file"', page)
        self.assertIn("Slik lager du en kviss-fil", page)
        self.assertIn('href="/static/kviss-mal.json"', page)
        self.assertIn('id="finale"', page)
        for path in ("/", "/nytt", f"/rom/{self.code}/admin"):
            self.assertIn('href="/kviss/importer"', self.client.get(path).get_data(as_text=True), path)

    def test_upload_template_is_valid(self):
        quiz = load_quiz(BASE_DIR / "static" / "kviss-mal.json")
        self.assertEqual(quiz["slug"], "min-kviss")
        resp = self.upload_files(("min-kviss.json", (BASE_DIR / "static" / "kviss-mal.json").read_bytes()))
        self.assertEqual(resp.status_code, 200)

    def test_upload_quiz_files(self):
        good = json.dumps({**QUIZ, "title": "Fredagskviss"}).encode()
        bad = json.dumps({**QUIZ, "title": "Feil", "categories": [{"name": "Sport", "questions": [
            {"value": "100", "question": "Q", "anwser": "A"}]}]}).encode()
        resp = self.upload_files(("fredag.json", good), ("feil.json", bad), ("tull.json", b"{nope"))
        self.assertEqual(resp.status_code, 200)  # one of them was saved
        page = resp.get_data(as_text=True)
        self.assertIn("✓ Fredagskviss", page)
        self.assertIn("lagt til", page)
        self.assertIn('href="/nytt/fredagskviss"', page)
        self.assertIn("✗ feil.json", page)
        self.assertIn("category &#39;Sport&#39;, question #1, &#39;value&#39; must be a whole number", page)
        self.assertIn("&#39;anwser&#39; is not a known field", page)
        self.assertIn("✗ tull.json", page)
        self.assertIn("Ikke gyldig JSON", page)
        slugs = [q["slug"] for q in self.client.get("/api/quizzes").get_json()]
        self.assertEqual(slugs, ["fredagskviss", "test"])  # the broken files changed nothing
        # The same title again replaces it, as with the API.
        resp = self.upload_files(("fredag.json", good))
        self.assertIn("erstattet", resp.get_data(as_text=True))
        # Nothing saved at all is a 400.
        self.assertEqual(self.upload_files(("tull.json", b"[")).status_code, 400)
        self.assertEqual(self.upload_files(("tull.json", b"[" * 100000)).status_code, 400)

    def test_upload_needs_a_file(self):
        resp = self.client.post("/kviss/importer", data={}, content_type="multipart/form-data")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Velg minst én JSON-fil", resp.get_data(as_text=True))

    def test_upload_too_large(self):
        resp = self.upload_files(("stor.json", b" " * (2 * 1024 * 1024)))
        self.assertEqual(resp.status_code, 413)
        self.assertIn("for store", resp.get_data(as_text=True))

    def test_upload_needs_password_and_same_origin(self):
        client = self.make_client(password="s3cret")
        body = json.dumps({**QUIZ, "title": "Hemmelig"}).encode()
        self.assertEqual(self.upload_files(("q.json", body), client=client).status_code, 401)
        auth = {"Authorization": "Basic " + base64.b64encode(b":s3cret").decode()}
        resp = self.upload_files(("q.json", body), client=client,
                                 headers={**auth, "Origin": "https://evil.example"})
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(self.upload_files(("q.json", body), client=client, headers=auth).status_code, 200)

    # --- the quiz builder (/kviss) ---

    def build(self, quiz, client=None, **body):
        return (client or self.client).post("/api/quizzes?mode=editor", json={"quiz": quiz, **body})

    def test_builder_page(self):
        page = self.client.get("/kviss").get_data(as_text=True)
        self.assertIn('id="builder"', page)
        self.assertIn("/static/build/builder.js", page)
        self.assertIn('href="/kviss/rediger/test"', page)  # stored quizzes can be opened for editing
        self.assertNotIn('id="builder-source"', page)
        self.assertNotIn("/static/build/builder.js", self.client.get("/nytt").get_data(as_text=True))
        for path in ("/", "/nytt", f"/rom/{self.code}/admin", "/kviss/importer"):
            self.assertIn('href="/kviss"', self.client.get(path).get_data(as_text=True), path)

    def test_builder_embeds_the_quiz_to_edit(self):
        page = self.client.get("/kviss/rediger/test").get_data(as_text=True)
        start = page.index('<script type="application/json" id="builder-source">') + len(
            '<script type="application/json" id="builder-source">')
        source = json.loads(page[start:page.index("</script>", start)])
        self.assertEqual(source, self.client.get("/api/quizzes/test").get_json())
        self.assertNotIn("<script>x</script>", page)  # quiz text can't close the script tag
        self.assertEqual(self.client.get("/kviss/rediger/nope").status_code, 404)

    def test_builder_opens_quizzes_named_like_media_types(self):
        for title in ("Lyd", "Bilde"):
            with self.subTest(title=title):
                saved = self.build({**QUIZ, "title": title})
                self.assertEqual(saved.status_code, 201)
                edit = saved.get_json()["edit"]
                self.assertEqual(edit, f"/kviss/rediger/{title.lower()}")
                page = self.client.get(edit)
                self.assertEqual(page.status_code, 200)
                self.assertIn('id="builder-source"', page.text)

    def test_builder_saves_a_new_quiz(self):
        resp = self.build({**QUIZ, "title": "Bygd kviss"}, replaces=None)
        self.assertEqual(resp.status_code, 201)
        self.assertEqual(resp.get_json(), {"slug": "bygd-kviss", "title": "Bygd kviss", "created": True,
                                           "start": "/nytt/bygd-kviss", "edit": "/kviss/rediger/bygd-kviss"})
        self.assertEqual(self.client.get("/api/quizzes/bygd-kviss").get_json()["categories"], QUIZ["categories"])

    def test_builder_edits_the_quiz_it_was_opened_from(self):
        quiz = {**QUIZ, "slug": "test", "title": "Test, rettet"}
        resp = self.build(quiz, replaces="test")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.get_json()["created"])
        self.assertEqual(self.client.get("/api/quizzes/test").get_json()["title"], "Test, rettet")

    def test_builder_asks_before_replacing_another_quiz(self):
        resp = self.build({**QUIZ, "title": "Test"})  # a new draft that happens to get the slug "test"
        self.assertEqual(resp.status_code, 409)
        self.assertEqual(resp.get_json()["conflict"], {"slug": "test", "title": "Test"})
        self.assertNotIn("final", self.client.get("/api/quizzes/test").get_json())  # unchanged
        final = {"category": "K", "question": "Q", "answer": "A"}
        resp = self.build({**QUIZ, "title": "Test", "final": final}, replaces="annen", overwrite=True)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(self.client.get("/api/quizzes/test").get_json()["final"], final)

    def test_builder_lists_problems_with_where_they_are(self):
        quiz = {"title": "", "categories": [{"name": "Sport", "questions": [
            {"value": None, "question": "Q", "answer": ""},
            {"value": 100, "question": "Q", "answer": "A", "youtube": "dQw4w9WgXcQ", "start": 20, "end": 10},
        ]}]}
        resp = self.build(quiz)
        self.assertEqual(resp.status_code, 400)
        problems = {p["message"]: p["location"] for p in resp.get_json()["problems"]}
        self.assertEqual(problems, {
            "'title' must not be empty": ["title"],
            "category 'Sport', question #1, 'value' must be a whole number": ["categories", 0, "questions", 0, "value"],
            "category 'Sport', question #1, 'answer' must not be empty": ["categories", 0, "questions", 0, "answer"],
            "category 'Sport', question #2: 'end' must be a number of seconds after 'start'":
                ["categories", 0, "questions", 1],
        })
        self.assertEqual([q["slug"] for q in self.client.get("/api/quizzes").get_json()], ["test"])

    def test_builder_rejects_bad_requests(self):
        for body in (b"nope", b"[]", json.dumps({"quiz": QUIZ, "replaces": 3}).encode()):
            resp = self.client.post("/api/quizzes?mode=editor", data=body, content_type="application/json")
            self.assertEqual(resp.status_code, 400, body)
        resp = self.client.post("/api/quizzes?mode=editor", json={})
        self.assertEqual(resp.get_json()["problems"], [{"message": "top level must be an object", "location": []}])

    def test_builder_plays_any_audio_file_in_the_media_folder(self):
        (self.media / "80s").mkdir(parents=True)
        (self.media / "80s" / "take on me.mp3").write_bytes(b"ID3 song")
        (self.media / "notes.txt").write_text("secret")
        (self.tmp / "outside.mp3").write_bytes(b"ID3 outside")
        # Not in any quiz, so /media/ won't serve it, but the builder can test it before saving.
        self.assertEqual(self.client.get(f"/files/games/{self.code}/80s/take%20on%20me.mp3").status_code, 404)
        resp = self.client.get("/files/audio/80s/take%20on%20me.mp3")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.data, b"ID3 song")
        self.assertEqual(resp.mimetype, "audio/mpeg")
        resp.close()
        resp = self.client.get("/files/audio/80s/take%20on%20me.mp3", headers={"Range": "bytes=0-2"})
        self.assertEqual((resp.status_code, resp.data), (206, b"ID3"))  # Safari needs ranges to play and seek
        resp.close()
        for path in ("/files/audio/notes.txt", "/files/audio/missing.mp3", "/files/audio/../outside.mp3",
                     "/files/audio/%2e%2e/outside.mp3", "/files/audio/80s/..%2f..%2foutside.mp3"):
            self.assertEqual(self.client.get(path).status_code, 404, path)
        self.assertIn('data-audio-url="/files/audio/"', self.client.get("/kviss").get_data(as_text=True))

    def test_builder_lists_the_audio_files(self):
        self.assertEqual(self.client.get("/api/media/lyd").get_json(), [])  # no media folder yet
        (self.media / "80s").mkdir(parents=True)
        (self.media / "80s" / "take on me.mp3").write_bytes(b"ID3 song")
        (self.media / "Applaus.wav").write_bytes(b"RIFF")
        (self.media / "notes.txt").write_text("not audio")
        (self.media / ".upload-123.mp3").write_bytes(b"half")
        self.upload({**QUIZ, "title": "Med musikk", "categories": [{"name": "Musikk", "questions": [
            {"value": 100, "question": "Hvem?", "answer": "a-ha", "audio": "80s/take on me.mp3"}]}]})
        files = self.client.get("/api/media/lyd").get_json()
        self.assertEqual([f["name"] for f in files], ["80s/take on me.mp3", "Applaus.wav"])  # by name, any case
        self.assertEqual(files[0]["quizzes"], ["Med musikk"])
        self.assertEqual(files[1]["quizzes"], [])
        self.assertEqual(files[0]["size"], len(b"ID3 song"))
        self.assertEqual(set(files[0]), {"name", "size", "modified", "quizzes"})

    def test_builder_needs_password_and_same_origin(self):
        client = self.make_client(password="s3cret")
        auth = {"Authorization": "Basic " + base64.b64encode(b":s3cret").decode()}
        quiz = {"quiz": {**QUIZ, "title": "Hemmelig"}}
        self.assertEqual(client.get("/kviss").status_code, 401)
        self.assertEqual(client.get("/files/audio/song.mp3").status_code, 401)
        self.assertEqual(client.get("/api/media/lyd").status_code, 401)
        self.assertEqual(client.post("/api/quizzes?mode=editor", json=quiz).status_code, 401)
        resp = client.post("/api/quizzes?mode=editor", json=quiz, headers={**auth, "Origin": "https://evil.example"})
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(client.post("/api/quizzes?mode=editor", json=quiz, headers={**auth, "Origin": "http://localhost"}).status_code, 201)

    def test_api_needs_password(self):
        client = self.make_client(password="s3cret")
        self.assertEqual(client.get("/api/quizzes").status_code, 401)
        self.assertEqual(self.upload(QUIZ, client).status_code, 401)
        auth = {"Authorization": "Basic " + base64.b64encode(b":s3cret").decode()}
        self.assertEqual(client.post("/api/quizzes", json=QUIZ, headers=auth).status_code, 200)
        self.assertEqual(client.delete("/api/quizzes/test").status_code, 401)

    def test_slugify(self):
        self.assertEqual(slugify("Fredagskviss på Bærum!"), "fredagskviss-pa-baerum")
        self.assertEqual(slugify("Øl & Café 2"), "ol-cafe-2")

    # --- first start and command line ----------------------------------------

    def test_quiz_files_imported_on_first_start_only(self):
        self.db.unlink()
        broken = self.tmp / "broken.json"
        broken.write_text("{}")
        with self.assertLogs("app", "WARNING") as logs:
            self.make_client(seed=[BASE_DIR / "quiz.json", broken, self.tmp / "missing.json"])
        self.assertIn("'title' is required", logs.output[0])
        slugs = [q["slug"] for q in self.client.get("/api/quizzes").get_json()]
        self.assertEqual(len(slugs), 1)
        self.client.delete(f"/api/quizzes/{slugs[0]}")
        self.make_client(seed=[BASE_DIR / "quiz.json"])  # empty again: imports again
        self.assertEqual(len(self.client.get("/api/quizzes").get_json()), 1)
        self.upload(QUIZ)
        self.make_client(seed=[BASE_DIR / "quiz-example.json"])
        self.assertEqual(len(self.client.get("/api/quizzes").get_json()), 2)  # library not empty: no import

    def test_unknown_time_zone_falls_back_to_utc_with_warning(self):
        with mock.patch.dict(os.environ, {"KVISS_TZ": "Europe/Olso"}), self.assertLogs("app", "WARNING") as logs:
            app = create_app(db_path=self.db, password="", media_dir=self.media, seed=[])
        self.assertIn("Europe/Olso", logs.output[0])
        self.assertEqual(app.jinja_env.filters["when"]("2026-07-01T12:00:00+00:00"), "01.07.2026 12:00")

    def test_import_command(self):
        path = self.tmp / "q.json"
        path.write_text(json.dumps({**QUIZ, "title": "Fra fil"}))
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"KVISS_DB": str(self.db), "KVISS_MEDIA": str(self.media)}), \
                redirect_stdout(out):
            self.assertEqual(main(["import", str(path)]), 0)
            self.assertEqual(main(["import", str(path)]), 0)
            with mock.patch("sys.stderr", io.StringIO()):
                self.assertEqual(main(["import", str(self.tmp / "missing.json")]), 1)
        self.assertIn("added 'fra-fil'", out.getvalue())
        self.assertIn("replaced 'fra-fil'", out.getvalue())
        self.assertIsNotNone(self.client.get("/api/quizzes/fra-fil").get_json())


    # --- Daily Doubles ---------------------------------------------------------

    def start_with_daily_doubles(self, count=1):
        resp = self.start("test", ["A", "B"], daily_double="yes", daily_doubles=str(count))
        self.assertEqual(resp.status_code, 302)
        return [(tile.c, tile.r) for tile in self.game.state.daily_doubles]

    def wager(self, c, r, player, amount):
        return self.client.post(f"/rom/{self.code}/sporsmal/{c}/{r}/wager", data={"player": str(player), "amount": str(amount)})

    def test_no_daily_doubles_unless_switched_on(self):
        self.assertEqual(self.game.state.daily_doubles, [])
        self.start("test", ["A", "B"], daily_doubles="3")  # the number alone doesn't switch it on
        self.assertEqual(self.game.state.daily_doubles, [])
        self.assertIn("Q1", self.client.post(f"/rom/{self.code}/sporsmal/0/0", follow_redirects=True).get_data(as_text=True))

    def test_daily_doubles_are_hidden_in_different_categories(self):
        for _ in range(10):
            tiles = self.start_with_daily_doubles(2)
            self.assertEqual(len(tiles), 2)
            self.assertEqual({c for c, _ in tiles}, {0, 1})  # two categories, so one in each
        # More than there are categories: the rest go anywhere, never twice on one tile.
        self.assertEqual(len(set(self.start_with_daily_doubles(3))), 3)
        # Nothing shows where they are until a tile is opened.
        for page in (f"/rom/{self.code}/brett", f"/rom/{self.code}/vert", f"/rom/{self.code}/admin", "/"):
            self.assertNotIn("Dagens dobbel", self.client.get(page).get_data(as_text=True), page)
        self.assertNotIn('class="results-dd"', self.client.get(f"/rom/{self.code}/resultat").get_data(as_text=True))
        self.assertIn("3 ruter skjuler", self.client.get(f"/rom/{self.code}/regler").get_data(as_text=True))

    def test_daily_double_count_is_checked(self):
        for count, message in [("0", "fra 1 til 10"), ("11", "fra 1 til 10"), ("x", "helt tall"),
                               ("4", "bare 3 spørsmål")]:
            resp = self.start("test", ["C", "D"], daily_double="yes", daily_doubles=count)
            self.assertEqual(resp.status_code, 400, count)
            page = resp.get_data(as_text=True)
            self.assertIn(message, page)
            self.assertIn('name="daily_double" value="yes" checked', page)  # the form keeps what was typed
        self.assertEqual(self.game.quiz["players"], ["A", "B"])

    def test_daily_double_right_answer_wins_the_bet(self):
        [(c, r)] = self.start_with_daily_doubles()
        q = self.game.question(Tile(c, r))
        page = self.client.post(f"/rom/{self.code}/sporsmal/{c}/{r}", follow_redirects=True).get_data(as_text=True)
        self.assertIn("Dagens dobbel!", page)
        self.assertNotIn(q["question"].replace("<", "&lt;"), page)  # the clue waits for the bet
        self.assertNotIn(q["answer"], page)
        self.assertIn("Venter på innsats", self.client.get(f"/rom/{self.code}/vert").get_data(as_text=True))
        # No judging before the bet.
        self.judge(c, r, "correct", 0)
        self.assertEqual(self.game.state.scores, [0, 0])
        # A player with less than the top value (200) may still bet up to it.
        for player, amount in [(0, 201), (0, 99), ("", 100)]:
            resp = self.wager(c, r, player, amount)
            self.assertEqual(resp.status_code, 400, (player, amount))
        self.assertIn("A kan satse fra 100 til 200", self.wager(c, r, 0, 201).get_data(as_text=True))
        self.assertEqual(self.wager(c, r, 0, 150).status_code, 302)
        page = self.client.post(f"/rom/{self.code}/sporsmal/{c}/{r}", follow_redirects=True).get_data(as_text=True)
        self.assertIn("A satser", page)
        self.assertIn('name="player" value="0"', page)
        self.assertNotIn('name="player" value="1"', page)  # only the one who bet answers
        self.assertNotIn('value="nobody"', page)
        self.assertIn("A satser <span class=\"gold\">150", self.client.get(f"/rom/{self.code}/vert").get_data(as_text=True))
        self.judge(c, r, "correct", 1)
        self.assertEqual(self.game.state.scores, [0, 0])
        self.assertEqual(self.judge(c, r, "correct", 0).headers["Location"], f"/rom/{self.code}/brett")
        self.assertEqual(self.game.state.scores, [150, 0])
        self.assertTrue(self.game.is_used(Tile(c, r)))
        self.assertIn("vant\n    150 poeng", self.client.get(f"/rom/{self.code}/sporsmal/{c}/{r}").get_data(as_text=True))
        self.assertIn("Dagens dobbel · satset 150", self.client.get(f"/rom/{self.code}/resultat").get_data(as_text=True))

    def test_daily_double_wrong_answer_loses_the_bet_and_ends_the_question(self):
        [(c, r)] = self.start_with_daily_doubles()
        other = next((oc, orow) for oc, cat in enumerate(QUIZ["categories"])
                     for orow in range(len(cat["questions"])) if (oc, orow) != (c, r))
        self.judge(*other, "correct", 1)
        value = self.game.question(Tile(*other))["value"]
        self.wager(c, r, 1, value)  # a whole score
        self.judge(c, r, "wrong", 1)
        self.assertEqual(self.game.state.scores, [0, 0])
        self.assertTrue(self.game.is_used(Tile(c, r)))  # nobody else gets to try
        self.assertIsNone(self.game.winner(Tile(c, r)))
        # Undo takes back the answer, then the bet.
        self.client.post(f"/rom/{self.code}/admin/undo", data={"next": "board"})
        self.assertEqual(self.game.state.scores, [0, value])
        self.assertIsNotNone(self.game.wager(Tile(c, r)))
        self.client.post(f"/rom/{self.code}/admin/undo", data={"next": "board"})
        self.assertIsNone(self.game.wager(Tile(c, r)))
        self.assertIn("Dagens dobbel!", self.client.post(f"/rom/{self.code}/sporsmal/{c}/{r}", follow_redirects=True).get_data(as_text=True))

    def test_minimum_bet_is_never_above_the_board(self):
        small = {"title": "Små", "categories": [{"name": "C", "questions": [
            {"value": 10, "question": "Q", "answer": "A"}, {"value": 50, "question": "Q2", "answer": "A2"}]}]}
        self.upload(small)
        self.start("sma", ["A", "B"], daily_double="yes", daily_doubles="1")
        [tile] = self.game.state.daily_doubles
        c, r = tile.c, tile.r
        self.assertIn("fra 50 til 50", self.wager(c, r, 0, 51).get_data(as_text=True))
        self.assertEqual(self.wager(c, r, 0, 50).status_code, 302)

    def test_daily_double_survives_restart_and_moves_on_reset(self):
        self.start_with_daily_doubles(2)
        hidden = self.game.state.daily_doubles
        self.make_client()
        self.assertEqual(self.game.state.daily_doubles, hidden)
        self.client.post(f"/rom/{self.code}/admin/reset", data={"confirm": "yes"})
        self.assertEqual(len(self.game.state.daily_doubles), 2)

    def test_admin_music_check_does_not_give_away_a_daily_double(self):
        [(c, r)] = self.start_with_daily_doubles()
        page = self.client.get(f"/rom/{self.code}/sporsmal/{c}/{r}?test=1").get_data(as_text=True)
        self.assertNotIn("Dagens dobbel", page)
        self.assertNotIn('value="correct"', page)  # a check, not a turn
        self.assertNotIn("Dagens dobbel", self.client.get(f"/rom/{self.code}/vert").get_data(as_text=True))
        self.assertIn("Dagens dobbel!", self.client.post(f"/rom/{self.code}/sporsmal/{c}/{r}", follow_redirects=True).get_data(as_text=True))

    def test_finished_game_shows_every_daily_double(self):
        tiles = self.start_with_daily_doubles(2)
        normal = next((c, r) for c, cat in enumerate(QUIZ["categories"])
                      for r in range(len(cat["questions"])) if (c, r) not in tiles)
        self.judge(*normal, "correct", 0)
        results = f"/rom/{self.code}/resultat"
        self.assertEqual(self.client.get(results).get_data(as_text=True).count('class="results-dd"'), 0)
        self.end()  # with both still hidden
        self.assertEqual(self.client.get(results).get_data(as_text=True).count('class="results-dd"'), 2)

    # --- Final Jeopardy --------------------------------------------------------

    FINAL: ClassVar[dict] = {"category": "Norsk historie", "question": "Dette året ble Norge selvstendig.", "answer": "1905"}

    def start_with_final(self, players=("A", "B", "C"), seconds="30"):
        self.upload({**QUIZ, "slug": "finale", "final": self.FINAL})
        resp = self.start("finale", list(players), final="yes", final_seconds=seconds)
        self.assertEqual(resp.status_code, 302)

    def test_final_question_in_quiz(self):
        resp = self.upload({**QUIZ, "slug": "bad", "final": {"category": "X", "question": "Q"}})
        self.assertIn("'final', 'answer' is required", resp.get_json()["problems"])
        self.upload({**QUIZ, "slug": "finale", "final": self.FINAL})
        self.assertEqual(self.client.get("/api/quizzes/finale").get_json()["final"], self.FINAL)
        self.assertNotIn("final", self.client.get("/api/quizzes/test").get_json())

    def test_new_game_offers_the_final_only_when_the_quiz_has_one(self):
        page = self.client.get("/nytt/test").get_data(as_text=True)
        self.assertIn('name="final" value="yes" disabled>', page)  # greyed out, with the reason
        self.assertIn("har ikke et finalespørsmål", page)
        self.assertNotIn("<td class=\"wide\">Ja</td>", self.client.get("/nytt").get_data(as_text=True))
        self.upload({**QUIZ, "slug": "finale", "final": self.FINAL})
        self.assertIn("<td class=\"wide\">Ja</td>", self.client.get("/nytt").get_data(as_text=True))
        page = self.client.get("/nytt/finale").get_data(as_text=True)
        self.assertIn('name="final" value="yes">', page)  # offered, but the host opts in
        self.assertIn("«Norsk historie»", page)
        self.assertIn('name="final_seconds" min="5" max="600" step="1"\n          value="30"', page)
        self.start("finale", ["A", "B"], final_seconds="60")  # not ticked
        self.assertIsNone(self.game.state.final)
        self.start("test", ["A", "B"], final="yes", final_seconds="60")  # no final in that quiz
        self.assertIsNone(self.game.state.final)
        for seconds in ("4", "601", "x"):
            resp = self.start("finale", ["A", "B"], final="yes", final_seconds=seconds)
            self.assertEqual(resp.status_code, 400)
            self.assertIn('name="final" value="yes" checked>', resp.get_data(as_text=True))  # kept ticked
        self.start_with_final(seconds="60")
        self.assertEqual(self.game.state.final.seconds, 60)
        # The next game suggests the same time.
        self.assertIn('value="60"', self.client.get("/nytt/finale").get_data(as_text=True))

    def play_board(self):
        """A 200, B 100, C -100."""
        self.judge(0, 1, "correct", 0)
        self.judge(0, 0, "correct", 1)
        self.judge(1, 0, "wrong", 2)
        self.judge(1, 0, "nobody")

    def device_finalists(self):
        self.upload({**QUIZ, "final": self.FINAL})
        self.lobby(final="yes", final_seconds="30")
        a, b, c = self.join("Ada"), self.join("Bo"), self.join("Cam")
        self.client.post(self.begin)
        self.submit = self.invite + "/finale"
        self.reveal = f"/rom/{self.code}/finale/vis/"
        self.manual = f"/rom/{self.code}/finale/lever/"
        self.assertEqual(a.post(self.submit, data={"phase": "category", "value": "0"}).status_code, 400)
        for device, tile in ((a, "0/1"), (b, "0/0"), (None, "1/0")):
            url = f"/rom/{self.code}/sporsmal/" + tile
            self.client.post(url)
            turn = self.client.get(self.live).json["turn"]
            if device:
                device.post(self.invite + "/buzz", data={"turn": turn})
            self.client.post(url + "/judge", data={"result": "correct" if device else "nobody",
                                                   "player": self.game.buzzer, "turn": turn})
        self.assertEqual(self.game.state.scores, [200, 100, 0])
        return a, b, c

    def test_final_pictures_are_on_the_tv_only(self):
        self.media.mkdir(exist_ok=True)
        for name in ("flagg.jpg", "svar.jpg"):
            Image.new("RGB", (40, 30)).save(self.media / name, "JPEG")
        self.FINAL = {**self.FINAL, "image": "flagg.jpg", "answer_image": "svar.jpg"}
        a, b, _ = self.device_finalists()
        status = self.invite + "/status"
        for client, wager in ((a, "100"), (b, "50")):
            client.post(self.submit, data={"phase": "category", "value": wager})
        self.assertNotIn("flagg.jpg", self.client.get(f"/rom/{self.code}/brett").text)  # the category first
        self.client.post(f"/rom/{self.code}/finale/sporsmal")
        self.assertIn(f'src="/files/games/{self.code}/flagg.jpg"', self.client.get(f"/rom/{self.code}/brett").text)
        self.assertIn(f'src="/files/games/{self.code}/flagg.jpg"', self.client.get(f"/rom/{self.code}/vert/panel").text)
        final = a.get(status).json["final"]
        self.assertEqual(final["question"], self.FINAL["question"])
        self.assertNotIn(".jpg", a.get(status).text)
        self.assertNotIn(".jpg", a.get(self.invite).text)
        self.assertEqual(a.get(f"/files/games/{self.code}/flagg.jpg").status_code, 200)  # no password in these tests
        for client, answer in ((a, "1905"), (b, "1814")):
            client.post(self.submit, data={"phase": "question", "value": answer})
        self.client.post(self.reveal + str(self.game.state.final.order[0]))
        self.assertIn(f'src="/files/games/{self.code}/svar.jpg"', self.client.get(f"/rom/{self.code}/brett").text)
        self.assertNotIn(".jpg", a.get(status).text)

    def test_final_pictures_in_the_classic_final(self):
        self.media.mkdir(exist_ok=True)
        Image.new("RGB", (40, 30)).save(self.media / "flagg.jpg", "JPEG")
        self.FINAL = {**self.FINAL, "image": "flagg.jpg"}
        self.start_with_final()
        for c, r in ((0, 0), (0, 1), (1, 0)):
            self.judge(c, r, "correct", 0)
        self.client.get(f"/rom/{self.code}/brett")
        self.client.post(f"/rom/{self.code}/finale/sporsmal")
        self.assertIn(f'src="/files/games/{self.code}/flagg.jpg"', self.client.get(f"/rom/{self.code}/brett").text)
        self.client.post(f"/rom/{self.code}/finale/innsats")
        self.assertIn(f'class="clue-image clue-image-small" src="/files/games/{self.code}/flagg.jpg"', self.client.get(f"/rom/{self.code}/brett").text)

    def test_private_final_entries_and_ordered_reveal(self):
        a, b, c = self.device_finalists()
        status = self.invite + "/status"
        self.assertFalse(c.get(status).json["final"]["eligible"])
        self.assertNotIn("selvstendig", a.get(status).text)
        self.assertEqual(self.client.post(self.submit).status_code, 403)
        for client, value in [(c, "0"), (a, "-1"), (a, "1.5"), (a, "201")]:
            self.assertEqual(client.post(self.submit, data={"phase": "category", "value": value}).status_code, 400)
        self.assertEqual(a.post(self.submit, data={"phase": "category", "value": "173", "player": "1"}).status_code, 302)
        self.assertEqual(self.game.final_wager(0), 173)
        self.assertEqual(self.client.get(self.live).json["sent"], [0])
        self.client.post(f"/rom/{self.code}/finale/sporsmal")
        self.assertEqual(self.game.final_phase(), "category")
        self.assertEqual(a.post(self.submit, data={"phase": "category", "value": "0"}).status_code, 400)
        self.assertEqual(b.post(self.submit, data={"phase": "category", "value": "100"}).status_code, 302)
        self.client.post(f"/rom/{self.code}/finale/sporsmal")
        self.client.post(f"/rom/{self.code}/finale/innsats")  # paper route cannot bypass the timer
        self.assertEqual(self.game.final_phase(), "question")
        self.assertIn("selvstendig", b.get(status).text)
        self.assertNotIn("1905", b.get(status).text)
        self.assertEqual(b.post(self.submit, data={"phase": "question", "value": "   "}).status_code, 400)
        a.post(self.submit, data={"phase": "question", "value": "Ada's guess"})
        self.client.post(self.reveal + "1")
        self.assertEqual(self.game.final_phase(), "question")
        self.assertNotIn("Ada", b.get(status).text)
        b.post(self.submit, data={"phase": "question", "value": "<Bo>"})
        self.assertTrue(self.client.get(self.live).json["ready"])
        self.client = self.make_client()
        self.client.post(self.reveal + "0")  # can't jump ahead of Bo
        self.assertEqual(self.game.final_phase(), "question")
        pages = (f"/rom/{self.code}/brett", f"/rom/{self.code}/vert", f"/rom/{self.code}/resultat")
        for page in pages:
            html = self.client.get(page).text
            self.assertNotIn("&lt;Bo&gt;", html)
            self.assertNotIn("satset 173", html)
            self.assertNotIn("Ada&#39;s guess", html)
        self.client.post(self.reveal + "1")
        for page in pages:
            html = self.client.get(page).text
            self.assertIn("&lt;Bo&gt;", html)
            self.assertNotIn("Ada&#39;s guess", html)
        self.client.post(f"/rom/{self.code}/finale/svar", data={"player": "0", "result": "wrong"})
        self.assertEqual(self.game.state.scores, [200, 100, 0])
        self.client.post(f"/rom/{self.code}/finale/svar", data={"player": "1", "result": "correct"})
        self.assertNotIn("Ada&#39;s guess", self.client.get(f"/rom/{self.code}/brett").text)
        self.client.post(self.reveal + "0")
        for page in pages:
            html = self.client.get(page).text
            self.assertIn("Ada&#39;s guess", html)
            self.assertNotRegex(html, r"(?<!\d)173(?!\d)")
        self.client.post(f"/rom/{self.code}/finale/svar", data={"player": "0", "result": "wrong"})
        for page in (f"/rom/{self.code}/brett", f"/rom/{self.code}/vert"):
            html = self.client.get(page).text
            self.assertIn("✗ −173", html)
            self.assertRegex(html, r">27</strong> poeng|→ 27 poeng")
        self.assertIn("satset <strong>173</strong>", self.client.get(f"/rom/{self.code}/resultat").text)
        self.client.post(f"/rom/{self.code}/finale/ferdig")
        self.assertTrue(self.game.is_over())
        self.assertEqual(self.game.state.scores, [27, 200, 0])
        self.client.post(f"/rom/{self.code}/admin/undo")
        self.client.post(f"/rom/{self.code}/admin/undo")
        self.assertEqual(self.game.state.scores, [200, 200, 0])
        self.assertIn("Ada&#39;s guess", self.client.get(f"/rom/{self.code}/brett").text)
        self.assertNotIn("−173", self.client.get(f"/rom/{self.code}/brett").text)

    def test_private_host_view_can_supply_missing_final_entries(self):
        a, _, _ = self.device_finalists()
        self.client.get(f"/rom/{self.code}/brett")  # TV follows the redirect from the last question to the final
        url = self.manual + "1?view=host"
        self.assertIn(url, self.client.get(f"/rom/{self.code}/vert/panel").text)
        error = self.client.post(url, data={"phase": "category", "value": "101"})
        self.assertEqual(error.status_code, 400)
        self.assertIn("Vertsvisning", error.text)
        self.assertIn("fra 0 til 100", error.text)
        a.post(self.submit, data={"phase": "category", "value": "0"})
        self.assertNotIn(self.manual + "0", self.client.get(f"/rom/{self.code}/vert").text)
        wager = self.client.post(url, data={"phase": "category", "value": "76"})
        self.assertEqual(wager.location, f"/rom/{self.code}/vert")
        self.assertTrue(self.client.get(self.live).json["ready"])
        self.assertNotIn(url, self.client.get(f"/rom/{self.code}/vert").text)
        self.client.post(f"/rom/{self.code}/finale/sporsmal")
        self.assertIn(url, self.client.get(f"/rom/{self.code}/vert/panel").text)
        answer = self.client.post(url, data={"phase": "question", "value": "Private guess"})
        self.assertEqual(answer.location, f"/rom/{self.code}/vert")
        self.assertIn(1, self.client.get(self.live).json["sent"])
        for path in (f"/rom/{self.code}/vert", f"/rom/{self.code}/brett", self.live):
            self.assertNotIn("Private guess", self.client.get(path).text)

    def test_final_deadline_and_host_fallback(self):
        a, b, _ = self.device_finalists()
        a.post(self.submit, data={"phase": "category", "value": "0"})
        self.client.post(self.manual + "0", data={"phase": "category", "value": "100"})
        self.assertEqual(self.game.final_wager(0), 0)
        self.client.post(self.manual + "1", data={"phase": "category", "value": "90"})
        self.client.post(f"/rom/{self.code}/finale/sporsmal")
        self.game.state.final.question_at = "2000-01-01T00:00:00+00:00"
        self.assertEqual(b.get(self.invite + "/status").json["final"]["left"], 0)
        entry = {"phase": "question", "value": "1905"}
        self.assertEqual(b.post(self.submit, data=entry).status_code, 400)
        self.assertEqual(self.client.post(self.manual + "0", data=entry).status_code, 302)
        self.client.post(self.reveal + "1")
        self.assertIn("Ikke levert", self.client.get(f"/rom/{self.code}/brett").text)
        self.client.post(f"/rom/{self.code}/finale/svar", data={"player": "1", "result": "correct"})
        self.assertIsNone(self.game.final_result(1))
        self.client.post(f"/rom/{self.code}/finale/svar", data={"player": "1", "result": "wrong"})
        self.assertEqual(self.game.state.scores[1], 10)

    def test_final_round(self):
        self.start_with_final()
        self.play_board()
        self.assertTrue(self.game.board_done())
        self.assertFalse(self.game.is_over())
        # 1. The category, and who plays: C is out at -100.
        page = self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True)
        self.assertIn("Norsk historie", page)
        self.assertNotIn("selvstendig", page)
        self.assertIn('<li class="out"><span class="player-name">C</span>', page)
        self.assertIn("Fortsett", self.client.get("/").get_data(as_text=True))
        self.assertIn("1905", self.client.get(f"/rom/{self.code}/vert").get_data(as_text=True))  # the host sees the answer
        # 2. The question and the countdown.
        self.client.post(f"/rom/{self.code}/finale/sporsmal")
        self.assertEqual(self.game.state.final.order, [1, 0])  # lowest score first
        page = self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True)
        self.assertIn("selvstendig", page)
        self.assertIn('data-seconds="30" data-left="30"', page)
        self.assertNotIn("1905", page)
        # 3. Every bet is typed in before the answer is shown.
        self.client.post(f"/rom/{self.code}/finale/innsats")
        page = self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True)
        self.assertIn('name="wager-1"', page)
        self.assertIn('name="wager-0"', page)
        self.assertNotIn('name="wager-2"', page)  # C is out
        self.assertNotIn("1905", page)
        for bets, message in [({"wager-1": "100"}, "A kan ha satset fra 0 til 200"),
                              ({"wager-1": "101", "wager-0": "200"}, "B kan ha satset fra 0 til 100"),
                              ({"wager-1": "x", "wager-0": "200"}, "B kan ha satset")]:
            resp = self.client.post(f"/rom/{self.code}/finale/vis-svar", data=bets)
            self.assertEqual(resp.status_code, 400, bets)
            self.assertIn(message, resp.get_data(as_text=True))
        self.assertEqual(self.game.final_phase(), "bets")
        self.client.post(f"/rom/{self.code}/finale/vis-svar", data={"wager-1": "100", "wager-0": "200"})
        # 4. The answer, then each team right or wrong, in any order.
        page = self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True)
        self.assertIn("1905", page)
        self.assertNotIn("Se sluttresultat", page)
        self.client.post(f"/rom/{self.code}/finale/svar", data={"player": "0", "result": "wrong"})
        self.client.post(f"/rom/{self.code}/finale/svar", data={"player": "0", "result": "correct"})  # a double tap does nothing
        self.client.post(f"/rom/{self.code}/finale/svar", data={"player": "2", "result": "correct"})  # C isn't in the final
        self.assertEqual(self.game.state.scores, [0, 100, -100])
        self.client.post(f"/rom/{self.code}/finale/ferdig")  # B isn't judged yet
        self.assertFalse(self.game.is_over())
        self.client.post(f"/rom/{self.code}/finale/svar", data={"player": "1", "result": "correct"})
        self.assertEqual(self.game.state.scores, [0, 200, -100])
        # 5. Every result stays on the TV until the host moves on to the podium, with B the winner.
        page = self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True)
        self.assertIn('<li class="bad"><span class="player-name">A</span>', page)
        self.assertIn("Se sluttresultat", page)
        self.client.post(f"/rom/{self.code}/finale/ferdig")
        self.assertTrue(self.game.is_over())
        self.assertIn("Sluttresultat", self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True))
        self.assertEqual(self.game.standings()[0]["name"], "B")
        results = self.client.get(f"/rom/{self.code}/resultat").get_data(as_text=True)
        self.assertIn("✓ riktig,\n        satset <strong>100</strong>", results)
        self.assertIn("✗ feil,\n        satset <strong>200</strong>", results)
        # Undo goes back step by step.
        self.client.post(f"/rom/{self.code}/admin/undo", data={"next": "board"})
        self.assertFalse(self.game.is_over())
        self.client.post(f"/rom/{self.code}/admin/undo", data={"next": "board"})
        self.assertIsNone(self.game.final_result(1))
        self.assertEqual(self.game.state.scores, [0, 100, -100])
        self.client.post(f"/rom/{self.code}/admin/undo", data={"next": "board"})
        self.client.post(f"/rom/{self.code}/admin/undo", data={"next": "board"})
        self.assertEqual(self.game.final_phase(), "bets")

    def test_final_is_skipped_when_nobody_is_above_zero(self):
        self.start_with_final()
        self.judge(0, 0, "wrong", 0)
        for c, r in [(0, 0), (0, 1), (1, 0)]:
            self.judge(c, r, "nobody")
        self.assertIn("finalen spilles ikke", self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True))
        self.client.post(f"/rom/{self.code}/finale/sporsmal")
        self.assertTrue(self.game.is_over())
        self.assertIn("Sluttresultat", self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True))

    def test_final_countdown_carries_on_after_reload(self):
        self.start_with_final()
        self.play_board()
        self.client.post(f"/rom/{self.code}/finale/sporsmal")
        final = self.game.state.final
        final.question_at = "2000-01-01T00:00:00+00:00"
        self.assertEqual(self.game.final_seconds_left(), 0)
        self.assertIn("Tiden er ute!", self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True))

    def test_final_steps_out_of_order_do_nothing(self):
        self.start_with_final()
        self.client.post(f"/rom/{self.code}/finale/sporsmal")  # the board isn't empty yet
        self.client.post(f"/rom/{self.code}/finale/innsats")
        self.client.post(f"/rom/{self.code}/finale/vis-svar", data={"wager-0": "0"})
        self.assertEqual(self.game.final_phase(), "category")
        self.assertIn('class="board"', self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True))
        self.assertEqual(self.client.post(f"/rom/{self.code}/finale/svar", data={"player": "0", "result": "maybe"}).status_code, 400)

    def test_final_on_rules_page_and_survives_reset(self):
        self.start_with_final(seconds="45")
        self.assertIn("<h2>Finale</h2>", self.client.get(f"/rom/{self.code}/regler").get_data(as_text=True))
        self.play_board()
        self.client.post(f"/rom/{self.code}/admin/reset", data={"confirm": "yes"})
        self.assertEqual(self.game.state.final.seconds, 45)
        self.assertEqual(self.game.final_phase(), "category")


class BackgroundMusicTest(KvissTest):
    """The YouTube playlist or video chosen on Nytt spill. What it does while playing is in tests/browser/test_playlist.py."""

    LIST = "PLabcdefghijklmnop-_12345"

    def test_a_link_or_an_id_starts_the_game_with_music(self):
        for given in (self.LIST, f"  https://www.youtube.com/playlist?list={self.LIST}  ",
                      f"https://www.youtube.com/watch?v=dQw4w9WgXcQ&list={self.LIST}&index=2",
                      f"https://music.youtube.com/playlist?list={self.LIST}&si=x", f"youtu.be/dQw4w9WgXcQ?list={self.LIST}"):
            with self.subTest(given):
                resp = self.start("test", ["A", "B"], music=given, shuffle="yes")
                self.assertEqual(resp.headers["Location"], f"/rom/{self.code}/musikk")
                self.assertEqual(self.game.music, {"playlist": self.LIST, "shuffle": True})
        page = self.client.get(f"/rom/{self.code}/musikk").get_data(as_text=True)
        self.assertIn(f'data-playlist="{self.LIST}" data-video=""', page)
        self.assertIn("🎵 Start musikk", self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True))

    def test_a_single_video_works_too(self):
        video = "dQw4w9WgXcQ"
        for given in (video, f"https://www.youtube.com/watch?v={video}&t=95s", f"https://youtu.be/{video}?si=x",
                      f"https://www.youtube.com/live/{video}", f"https://www.youtube.com/watch?v={video}&list=WL",
                      f"https://www.youtube.com/watch?v={video}&list=RD{video}&start_radio=1"):
            with self.subTest(given):
                self.start("test", ["A", "B"], music=given, shuffle="yes")
                self.assertEqual(self.game.music, {"video": video, "shuffle": True})
        page = self.client.get(f"/rom/{self.code}/musikk").get_data(as_text=True)
        self.assertIn(f'data-playlist="" data-video="{video}"', page)
        self.assertIn(f'value="{video}"', self.client.get("/nytt/test").get_data(as_text=True))

    def test_anything_else_is_refused_and_kept_in_the_form(self):
        for given in ("https://www.youtube.com/watch?v=kort", "https://youtube.com/playlist?list=WL",
                      "https://www.youtube.com/@kanal", "https://example.com/watch?v=dQw4w9WgXcQ",
                      f"https://example.com/playlist?list={self.LIST}", "https://[", "to ord",
                      'https://youtube.com/playlist?list="><script>alert(1)</script>'):
            with self.subTest(given):
                resp = self.start("test", ["A", "B"], music=given)
                self.assertEqual(resp.status_code, 400)
                self.assertIn("Bakgrunnsmusikken må være", resp.get_data(as_text=True))
                self.assertNotIn("<script>alert", resp.get_data(as_text=True))
                self.assertIn(str(escape(given)), resp.get_data(as_text=True))

    def test_without_a_playlist_there_is_no_music(self):
        self.assertEqual(self.start("test", ["A", "B"], shuffle="yes").headers["Location"], f"/rom/{self.code}/brett")
        self.assertIsNone(self.game.music)
        self.assertNotIn("Start musikk", self.client.get(f"/rom/{self.code}/brett").get_data(as_text=True))
        self.assertEqual(self.client.get(f"/rom/{self.code}/musikk").headers["Location"], f"/rom/{self.code}/brett")

    def test_shuffle_is_the_default_and_the_next_game_suggests_the_same_music(self):
        page = self.client.get("/nytt/test").get_data(as_text=True)
        self.assertIn('name="shuffle" value="yes" checked', page)
        self.start("test", ["A", "B"], music=self.LIST)
        page = self.client.get("/nytt/test").get_data(as_text=True)
        self.assertIn(f'value="{self.LIST}"', page)
        self.assertNotIn('name="shuffle" value="yes" checked', page)

    def test_the_music_survives_a_restart_and_needs_the_password(self):
        self.start("test", ["A", "B"], music=self.LIST)
        code = self.code
        client = self.make_client(password="hemmelig")
        self.assertEqual(self.app.config["KVISS"].get(code).music, {"playlist": self.LIST, "shuffle": False})
        self.assertEqual(client.get(f"/rom/{code}/musikk").status_code, 401)


if __name__ == "__main__":
    unittest.main()
