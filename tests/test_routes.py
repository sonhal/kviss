"""URL ownership, live navigation and the host's JSON commands."""

import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit

from app import create_app
from kviss.web.players import ENDPOINTS
from schemas import SLUG
from tests.test_app import QUIZ


class RoutesTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def app(self, key="", password=""):
        return create_app(self.root / "games.db", media_dir=self.root, seed=[], join_key=key, password=password)

    def test_every_generated_url_matches_its_handler(self):
        for key in ("", "K7XQ2M"):
            app = self.app(key)
            adapter = app.url_map.bind("kviss.example.com")
            rules = list(app.url_map.iter_rules())
            # Any literal added to the app might also be a perfectly good quiz name.
            words = {part for rule in rules for part in rule.rule.split("/") if SLUG.fullmatch(part)}
            values = {"slug": sorted(words | {"lyd", "bilde", "2026"}), "code": ["NYTT", "ATGH"],
                      "name": ["Øst og vest/No. 1 #3.mp3", "bilde.jpg"], "filename": ["build/builder.js"],
                      "token": ["sample-token"], "c": [0], "r": [1], "player": [0]}
            seen = set()
            for rule in rules:
                args = {k: values[k][0] for k in rule.arguments}
                variants = [args] + [{**args, k: v} for k in args for v in values[k][1:]]
                for method in rule.methods - {"HEAD", "OPTIONS"}:
                    self.assertNotIn((method, rule.rule), seen)
                    seen.add((method, rule.rule))
                    for variant in variants:
                        url = adapter.build(rule.endpoint, variant, method=method)
                        path = unquote(urlsplit(url).path)
                        self.assertEqual(adapter.match(path, method=method), (rule.endpoint, variant), (method, url))

    def test_only_phones_under_spill(self):
        for key in ("", "K7XQ2M"):
            app = self.app(key)
            adapter = app.url_map.bind("kviss.example.com")
            routes = [r for r in app.url_map.iter_rules() if r.rule.startswith("/spill/")]
            self.assertEqual({r.endpoint for r in routes}, ENDPOINTS)
            methods = {r.rule: r.methods - {"HEAD", "OPTIONS"} for r in routes}
            self.assertEqual(methods, {
                "/spill/<invitation:code>": {"GET", "POST"},
                "/spill/<invitation:code>/status": {"GET"},
                "/spill/<invitation:code>/buzz": {"POST"},
                "/spill/<invitation:code>/plassering": {"POST"},
                "/spill/<invitation:code>/finale": {"POST"},
                "/spill/<invitation:code>/ny-enhet/<token>": {"GET", "POST"},
            })
            invitation = "K7XQ2M-NYTT" if key else "NYTT"
            for r in routes:
                for method in r.methods - {"HEAD", "OPTIONS"}:
                    args = {"code": "NYTT"}
                    if "token" in r.arguments:
                        args["token"] = "transfer"
                    url = adapter.build(r.endpoint, args, method=method)
                    self.assertTrue(url.startswith("/spill/" + invitation))
                    compact = url.replace(invitation, invitation.lower().replace("-", ""))
                    self.assertEqual(adapter.match(compact, method=method)[0], r.endpoint)
            self.assertEqual(adapter.match("/nytt")[0], "library.new_game")

    def test_preview_reload_and_stale_actions_preserve_the_new_buzzer(self):
        app = self.app()
        host, phone = app.test_client(), app.test_client()
        host.post("/api/quizzes", json=QUIZ)
        board = host.post("/nytt/test", data={"dynamic": "yes"}).location
        game = app.config["KVISS"].latest()
        room, invite = f"/rom/{game.code}", f"/spill/{game.code}"
        phone.post(invite, data={"name": "Liv"})
        host.post(room + "/start")
        a, b = room + "/sporsmal/0/0", room + "/sporsmal/0/1"
        self.assertEqual(host.post(a).status_code, 303)
        old = game.turn
        host.post(b)
        self.assertTrue(phone.post(invite + "/buzz", data={"turn": game.turn}).json["mine"])
        version = game.version
        for url in (board, b, b + "?reveal=1", a, a + "?test=1"):
            for method in ("GET", "HEAD"):
                self.assertEqual(host.open(url, method=method, follow_redirects=True).status_code, 200)
        for path in ("/judge", "/vis-svar", "/tilbake"):
            response = host.post(a + path, data={"result": "nobody", "turn": old}, follow_redirects=True)
            self.assertEqual(response.request.path, b)
        self.assertEqual(game.version, version)
        self.assertEqual(game.state.scores, [0])
        self.assertEqual(game.buzzer, 0)
        self.assertFalse(game.revealed)
        host.post(b + "/vis-svar", data={"turn": game.turn})
        self.assertTrue(game.revealed)
        self.assertNotEqual(game.version, version)

    def test_host_commands_are_versioned_and_private(self):
        client = self.app(password="host").test_client()
        auth = ("", "host")
        client.post("/api/quizzes", json=QUIZ, auth=auth)
        client.post("/nytt/test", data={"players": "Liv\nBo"}, auth=auth)
        url = client.get("/api/games", auth=auth).json[0]["url"]
        for page in ("/api/games", url):
            self.assertEqual(client.get(page).status_code, 401)
        commands = url + "/commands"
        self.assertEqual(client.post(commands).status_code, 401)
        self.assertEqual(client.post(commands, json={}, auth=auth).status_code, 400)
        version = client.get(url, auth=auth).json["version"]
        body = {"expected_version": version, "command": {"kind": "show", "tile": {"c": 0, "r": 1}}}
        response = client.post(commands, json=body, auth=auth)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["current"], {"c": 0, "r": 1})
        self.assertNotIn("A2", response.text)
        self.assertEqual(client.post(commands, json=body, auth=auth).status_code, 409)
        body = {"expected_version": response.json["version"], "command": {"kind": "buzz", "turn": "x", "player": 0}}
        self.assertEqual(client.post(commands, json=body, auth=auth).status_code, 403)
        for invalid in ({"kind": "adjust_score", "player": 0, "delta": 100001},
                        {"kind": "submit_final", "phase": "question", "player": 0, "value": " "}):
            body["command"] = invalid
            self.assertEqual(client.post(commands, json=body, auth=auth).status_code, 400)
        self.assertEqual(client.get(url, auth=auth).json, response.json)
