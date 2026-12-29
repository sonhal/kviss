"""Login with OpenID Connect: the sign-in, what a stranger and a player can reach, and the settings that turn it on.

The provider is tests/provider.py, a real HTTP server; the browser is Flask's test client, sent back and forth by hand.
"""

import logging
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from app import create_app, main
from kviss.mcp import TokenVerifier
from kviss.oauth import ConfigurationError
from kviss.oidc import Client, Config
from kviss.web import PLAYER_STATIC, players
from kviss.web.auth import local_page
from tests.provider import CLIENT_ID, CLIENT_SECRET, OTHER_KEY, Provider

ROOT = Path(__file__).resolve().parents[1]
SITE = "https://kviss.example.com"
SESSION, LOGIN = "__Host-kviss_session", "__Host-kviss_login"
QUIZ = {"title": "Test", "categories": [{"name": "C", "questions": [{"value": 100, "question": "Q", "answer": "A"}]}]}
HTML = {"Accept": "text/html,*/*"}


class Stay(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

    def http_error_302(self, req, fp, code, msg, headers):
        return fp


class LoginTest(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.provider = Provider(SITE + "/logg-inn/retur")
        self.addCleanup(self.provider.close)
        self.db = Path(tempfile.mkdtemp()) / "kviss.db"
        self.client = self.make()

    def make(self, groups=(), **settings):
        config = Config(settings.pop("issuer", self.provider.issuer), CLIENT_ID,
                        settings.pop("secret", CLIENT_SECRET), SITE, frozenset(groups))
        self.app = create_app(self.db, password="", media_dir=self.db.parent, seed=[], login=Client(config),
                              **settings)
        return self.browser()

    def browser(self):
        client = self.app.test_client()
        client.environ_base["HTTP_ACCEPT"] = HTML["Accept"]
        return client

    def get(self, path, client=None, **kwargs):
        return (client or self.client).get(path, base_url=SITE, **kwargs)

    def post(self, path, client=None, **kwargs):
        return (client or self.client).post(path, base_url=SITE, **kwargs)

    def at_provider(self, address):
        """Where the provider sends the browser back to."""
        with build_opener(Stay).open(address) as reply:
            return reply.headers["Location"]

    def sign_in(self, path="/logg-inn", client=None):
        """The provider's answer, delivered to kviss."""
        r = self.get(path, client)
        self.assertEqual(r.status_code, 302, r.get_data(as_text=True))
        back = self.at_provider(r.location)
        self.assertTrue(back.startswith(SITE + "/logg-inn/retur?"), back)
        return self.get(back.removeprefix(SITE), client)

    def rows(self, sql, *args):
        with closing(sqlite3.connect(self.db)) as db, db:
            return db.execute(sql, args).fetchall()

    def refused(self, status, text, **kwargs):
        r = self.sign_in(**kwargs)
        self.assertEqual(r.status_code, status)
        self.assertIn(text, r.get_data(as_text=True))
        self.assertIsNone(self.client.get_cookie(SESSION, domain="kviss.example.com"))
        self.assertEqual(self.rows("SELECT * FROM sessions"), [])
        self.assertEqual(self.get("/").status_code, 302)


class SignInTest(LoginTest):
    def test_signing_in_returns_to_the_page_asked_for(self):
        r = self.get("/statistikk?spiller=Kari&spiller=Ola")
        self.assertEqual(r.location, "/logg-inn?next=/statistikk?spiller%3DKari%26spiller%3DOla")
        r = self.sign_in(r.location)
        self.assertEqual((r.status_code, r.location), (302, "/statistikk?spiller=Kari&spiller=Ola"))
        home = self.get("/").get_data(as_text=True)
        self.assertIn("Kari Nordmann", home)
        self.assertIn("Logg ut", home)

    def test_the_request_to_the_provider(self):
        query = {k: v[0] for k, v in parse_qs(urlsplit(self.get("/logg-inn").location).query).items()}
        self.assertEqual(query["redirect_uri"], SITE + "/logg-inn/retur")
        self.assertEqual((query["response_type"], query["code_challenge_method"]), ("code", "S256"))
        self.assertEqual(query["scope"], "openid profile")  # nothing kviss doesn't use, such as the address

    def test_cookies(self):
        cookies = [c for c in self.sign_in().headers.getlist("Set-Cookie") if c.startswith(SESSION)]
        self.assertEqual(len(cookies), 1)
        for part in ("Secure", "HttpOnly", "SameSite=Lax", "Path=/", "Max-Age=604800"):
            self.assertIn(part, cookies[0])
        self.assertNotIn("Domain", cookies[0])
        self.assertIsNone(self.client.get_cookie(LOGIN, domain="kviss.example.com"))

    def test_the_database_has_only_the_hash(self):
        self.sign_in()
        secret = self.client.get_cookie(SESSION, domain="kviss.example.com").value
        stored = self.rows("SELECT token_hash FROM sessions")
        self.assertEqual(len(stored), 1)
        self.assertNotIn(secret, stored[0][0])

    def test_a_user_is_the_same_one_after_changing_name(self):
        self.sign_in()
        self.provider.user = {"sub": "id-kari", "preferred_username": "kari\nhansen"}
        self.sign_in(client=self.browser())
        self.assertEqual(self.rows("SELECT subject, name FROM users"), [("id-kari", "kari hansen")])
        self.provider.user = {"sub": "id-ola", "name": "kari hansen"}  # the same name is not the same user
        self.sign_in(client=self.browser())
        self.assertEqual(self.rows("SELECT COUNT(*) FROM users"), [(2,)])

    def test_signing_in_again_ends_the_browsers_old_session(self):
        self.sign_in()
        self.rows("UPDATE sessions SET expires_at = '2020-01-01T00:00:00+00:00'")
        self.assertEqual(self.get("/").status_code, 302)
        self.sign_in()
        self.assertEqual(self.rows("SELECT COUNT(*) FROM sessions"), [(1,)])
        self.assertEqual(self.get("/").status_code, 200)

    def test_a_session_survives_a_restart_but_not_another_provider(self):
        self.sign_in()
        cookie = self.client.get_cookie(SESSION, domain="kviss.example.com").value
        for issuer, status in ((self.provider.issuer, 200), ("https://auth.example.com", 302)):
            client = self.make(issuer=issuer)
            client.set_cookie(SESSION, cookie, domain="kviss.example.com", secure=True)
            self.assertEqual(self.get("/", client).status_code, status)

    def test_signing_out(self):
        self.sign_in()
        cookie = self.client.get_cookie(SESSION, domain="kviss.example.com").value
        self.assertEqual(self.post("/logg-ut", headers={"Origin": "https://evil.example.com"}).status_code, 403)
        self.assertEqual(self.get("/").status_code, 200)
        self.assertEqual(self.post("/logg-ut", headers={"Origin": SITE}).location, "/logg-ut")
        self.assertIn("Du er logget ut", self.get("/logg-ut").get_data(as_text=True))
        self.client.set_cookie(SESSION, cookie, domain="kviss.example.com", secure=True)  # a kept copy is worthless
        self.assertEqual(self.get("/").status_code, 302)

    def test_issuer_with_a_slash_at_the_end(self):  # Authentik
        self.provider.metadata = {"issuer": self.provider.issuer + "/"}
        self.assertEqual(self.sign_in().location, "/")
        self.assertEqual(self.get("/").status_code, 200)

    def test_secret_in_the_form_where_the_provider_wants_it_there(self):
        self.provider.metadata = {"token_endpoint_auth_methods_supported": ["client_secret_post"]}
        self.assertEqual(self.sign_in().location, "/")


class RefusedTest(LoginTest):
    def test_id_tokens_that_are_not_for_this_sign_in(self):
        for name, claims in {
            "nonce": {"nonce": "other"}, "no nonce": {"nonce": None}, "issuer": {"iss": "https://evil.example.com"},
            "audience": {"aud": "other"}, "expired": {"exp": 1}, "no expiry": {"exp": None},
            "azp": {"azp": "other"}, "several audiences": {"aud": [CLIENT_ID, "other"]}, "no user": {"sub": ""},
        }.items():
            with self.subTest(name):
                self.provider.claims = claims
                self.refused(400, "Innloggingen gikk ikke")

    def test_id_tokens_not_signed_by_the_provider(self):
        for name, signing in {
            "another key": {"key": OTHER_KEY, "algorithm": "RS256"}, "unsigned": {"key": None, "algorithm": "none"},
            "the client secret": {"key": CLIENT_SECRET * 2, "algorithm": "HS256"},
        }.items():
            with self.subTest(name):
                self.provider.signing = signing
                self.refused(400, "Innloggingen gikk ikke")

    def test_userinfo_about_someone_else(self):
        self.provider.userinfo = {"sub": "id-ola", "name": "Ola"}
        self.refused(400, "Innloggingen gikk ikke")

    def test_an_answer_only_works_in_the_browser_that_asked(self):
        back = self.at_provider(self.get("/logg-inn").location).removeprefix(SITE)
        other = self.browser()
        self.assertEqual(self.get(back, other).status_code, 400)
        self.get("/logg-inn", other)  # with an attempt of its own, it is still the wrong one
        self.assertEqual(self.get(back, other).status_code, 400)
        self.assertEqual(self.get(back).status_code, 302)
        self.assertEqual(self.get(back).location, "/")  # reloaded: already signed in, and the code isn't used again
        self.assertEqual(sum(path == "/token" for path, *_ in self.provider.requests), 1)

    def test_damaged_attempts(self):
        for value in ("x", "e30=", "W10=", "bnVsbA==", "æ"):
            self.client.set_cookie(LOGIN, value, domain="kviss.example.com", secure=True)
            self.assertEqual(self.get("/logg-inn/retur?state=&code=x").status_code, 400, value)

    def test_answer_from_another_issuer(self):
        back = self.at_provider(self.get("/logg-inn").location).removeprefix(SITE)
        self.assertEqual(self.get(back + "&iss=https://evil.example.com").status_code, 400)

    def test_denied_by_the_provider(self):
        self.provider.deny = True
        self.refused(403, "Du har ikke tilgang")

    def test_groups(self):
        for groups, status in (["family"], 302), ("family", 302), (["guests"], 403), (None, 403), (7, 403), ([], 403):
            with self.subTest(groups):
                self.client = self.make(groups=["admins", "family"])
                self.provider.user = {"sub": "id-kari", "groups": groups}
                self.assertEqual(self.sign_in().status_code, status)
                self.assertEqual(self.get("/").status_code, 200 if status == 302 else 302)
        self.assertIn("scope=openid%20profile%20groups", self.make(groups=["x"]).get("/logg-inn").location)

    def test_groups_in_the_signed_token_win(self):
        self.client = self.make(groups=["admins"])
        self.provider.user["groups"], self.provider.claims = ["admins"], {"groups": ["guests"]}
        self.refused(403, "Du har ikke tilgang")

    def test_wrong_client_secret(self):
        self.client = self.make(secret="wrong")
        self.refused(400, "Innloggingen gikk ikke")

    def test_provider_down(self):
        self.sign_in()
        self.provider.close()
        self.assertEqual(self.get("/").status_code, 200)  # whoever is signed in can carry on
        other = self.make()  # and kviss starts without it
        r = self.get("/logg-inn", other)
        self.assertEqual(r.status_code, 503)
        self.assertIn("Innloggingen svarer ikke", r.get_data(as_text=True))

    def test_discovery_for_another_issuer_or_without_tls(self):
        for metadata in ({"issuer": "https://evil.example.com"}, {"token_endpoint": "http://auth.example.com/token"}):
            self.provider.metadata = metadata
            self.assertEqual(self.make().get("/logg-inn").status_code, 503)

    def test_only_pages_on_this_site(self):
        for target in (None, "", "https://evil.example.com", "//evil.example.com", "/\\evil.example.com",
                       "/\t/evil.example.com", "javascript:alert(1)", "/logg-inn", "/logg-ut", "/" + "x" * 2000):
            self.assertEqual(local_page(target), "/", target)
        self.assertEqual(local_page("/rom/ATGH/brett?x=1"), "/rom/ATGH/brett?x=1")
        self.assertEqual(self.sign_in("/logg-inn?next=//evil.example.com").location, "/")


class GuardTest(LoginTest):
    def test_every_page_but_the_players_needs_a_login(self):
        # Goes through all routes, so a new one can't be left open by mistake.
        public = players.ENDPOINTS | {"auth.login", "auth.callback", "auth.logout", "auth.logged_out", "static"}
        adapter_values = {"code": "ATGH", "slug": "x", "name": "x", "c": 0, "r": 0, "token": "x", "p": 0}
        checked = 0
        with self.app.test_request_context(base_url=SITE):
            adapter = self.app.create_url_adapter(None) or self.app.url_map.bind("kviss.example.com")
            for rule in self.app.url_map.iter_rules():
                if rule.endpoint in public:
                    continue
                values = {name: adapter_values.get(name, 0 if type(rule._converters[name]).__name__ ==
                                                   "IntegerConverter" else "x") for name in rule.arguments}
                url = adapter.build(rule.endpoint, values, method=next(iter(rule.methods - {"OPTIONS"})))
                for method in rule.methods - {"HEAD", "OPTIONS"}:
                    r = self.browser().open(url, method=method, base_url=SITE)
                    self.assertIn(r.status_code, (302, 401), f"{method} {url}")
                    if r.status_code == 302:
                        self.assertTrue(r.location.startswith("/logg-inn?next="), f"{method} {url} -> {r.location}")
                    checked += 1
        self.assertGreater(checked, 40)

    def test_static_files(self):
        for name in PLAYER_STATIC:
            with self.get(f"/static/{name}") as r:
                # The bundles are only there after `npm run build`. Either way the login doesn't stop them.
                built = (ROOT / "static" / name).exists() or not name.startswith("build/")
                self.assertEqual(r.status_code, 200 if built else 404, name)
        self.assertEqual(self.get("/static/media.js").status_code, 302)

    def test_scripts_get_json_and_forms_get_a_page(self):
        r = self.post("/api/quizzes", json=QUIZ, headers={"Accept": "*/*"})
        self.assertEqual(r.status_code, 401)
        self.assertNotIn("WWW-Authenticate", r.headers)  # or the browser asks for a password nobody has
        self.assertIn("Logg inn", r.get_json()["error"])
        self.assertIn("Logg inn", r.get_json()["problems"][0]["message"])  # what the quiz builder shows
        r = self.post("/nytt/test", headers={"Referer": SITE + "/nytt?x=1"})
        self.assertEqual(r.status_code, 401)
        self.assertIn("/logg-inn?next=/nytt?x%3D1", r.get_data(as_text=True))
        r = self.post("/nytt/test", headers={"Referer": "https://evil.example.com/x"})
        self.assertIn('/logg-inn?next=/"', r.get_data(as_text=True))
        r = self.get("/statistikk", headers={"Sec-Fetch-Dest": "iframe"})  # the frame that keeps the music playing
        self.assertEqual(r.status_code, 401)

    def test_a_password_or_a_proxys_header_opens_nothing(self):
        for headers in ({"Authorization": "Basic Og=="}, {"Remote-User": "kari", "Remote-Groups": "admins"}):
            self.assertEqual(self.get("/", headers=headers).status_code, 302)

    def test_guests_join_and_play_without_a_login(self):
        self.client = self.make(join_key="K7XQ2M")
        self.sign_in()
        self.assertEqual(self.post("/api/quizzes", json=QUIZ).status_code, 201)
        self.assertEqual(self.post("/nytt/test", data={"dynamic": "yes"}).status_code, 302)
        code = self.app.config["KVISS"].latest().code
        guest, link = self.browser(), f"/spill/K7XQ2M-{code}"
        self.assertEqual(self.get(link, guest).status_code, 200)
        self.assertEqual(self.post(link, guest, data={"name": "Liv"}).status_code, 302)
        self.assertIn("Liv", self.get(link, guest).get_data(as_text=True))
        self.assertEqual(self.get(link + "/status", guest).status_code, 200)
        self.assertEqual(self.app.config["KVISS"].latest().players, ["Liv"])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM users"), [(1,)])  # only the host
        # The player's cookie opens nothing else, and a refusal doesn't tell the game's name.
        self.assertEqual(self.get(f"/rom/{code}/vert", guest).status_code, 302)
        r = self.post(f"/rom/{code}/brett", guest)
        self.assertNotIn("<h1>Test", r.get_data(as_text=True))


class SettingsTest(unittest.TestCase):
    ISSUER = "https://auth.example.com"
    OIDC = {"KVISS_AUTH": "oidc", "KVISS_OIDC_ISSUER": ISSUER, "KVISS_OIDC_CLIENT_ID": "kviss",  # noqa: RUF012
            "KVISS_OIDC_CLIENT_SECRET": "x", "KVISS_PUBLIC_URL": SITE}

    def app(self, **env):
        tmp = Path(tempfile.mkdtemp())
        with mock.patch.dict("os.environ", env, clear=True), self.assertLogs("app", "INFO") as logs:
            app = create_app(tmp / "kviss.db", media_dir=tmp, seed=[])
        self.logs = "\n".join(logs.output)
        return app

    def refused(self, message, **env):
        tmp = Path(tempfile.mkdtemp())
        with (self.subTest(env), mock.patch.dict("os.environ", env, clear=True),
              self.assertRaisesRegex(ConfigurationError, message)):
            create_app(tmp / "kviss.db", media_dir=tmp, seed=[])

    def test_none(self):
        client = self.app(KVISS_AUTH="none").test_client()
        self.assertEqual(client.get("/").status_code, 200)
        self.assertEqual(client.get("/logg-inn").status_code, 404)
        self.assertIn("Login: none, anyone who can reach this server can host", self.logs)

    def test_password(self):
        client = self.app(KVISS_AUTH=" Password ", KVISS_PASSWORD="hemmelig").test_client()
        self.assertEqual(client.get("/").status_code, 401)
        self.assertEqual(client.get("/", auth=("", "hemmelig")).status_code, 200)
        self.assertNotIn("hemmelig", self.logs)

    def test_oidc(self):
        app = self.app(**self.OIDC)
        self.assertEqual(app.test_client().get("/", headers=HTML).location, "/logg-inn?next=/")
        self.assertIsNone(app.config.get("KVISS_MCP"))

    def test_the_mode_is_never_guessed(self):
        self.refused("KVISS_AUTH: not set.*none .*password .*oidc")
        self.refused("KVISS_AUTH: not set", KVISS_AUTH=" ", KVISS_PASSWORD="x")
        self.refused("KVISS_AUTH: not set", **{k: v for k, v in self.OIDC.items() if k != "KVISS_AUTH"})
        self.refused("'odic' is not a mode", **self.OIDC | {"KVISS_AUTH": "odic"})

    def test_what_the_mode_needs(self):
        self.refused("needs KVISS_PASSWORD", KVISS_AUTH="password")
        self.refused("needs KVISS_PASSWORD", KVISS_AUTH="password", KVISS_PASSWORD="  ")
        for name in self.OIDC.keys() - {"KVISS_AUTH"}:
            self.refused(name, **{k: v for k, v in self.OIDC.items() if k != name})
        for wrong in ({"KVISS_PUBLIC_URL": "http://kviss.example.com"}, {"KVISS_PUBLIC_URL": SITE + "/kviss"},
                      {"KVISS_OIDC_ISSUER": "http://auth.example.com"}, {"KVISS_OIDC_GROUPS": " , "}):
            self.refused(next(iter(wrong)), **self.OIDC | wrong)

    def test_none_next_to_a_login_is_a_mistake(self):
        self.refused("KVISS_PASSWORD is set", KVISS_AUTH="none", KVISS_PASSWORD="x")
        self.refused("KVISS_OIDC_CLIENT_ID", **self.OIDC | {"KVISS_AUTH": "none"})

    def test_leftovers_from_the_other_login_are_ignored(self):
        client = self.app(**self.OIDC, KVISS_PASSWORD="gammelt").test_client()
        self.assertEqual(client.get("/", auth=("", "gammelt"), headers=HTML).status_code, 302)
        self.assertIn("KVISS_AUTH=oidc doesn't use KVISS_PASSWORD", self.logs)
        self.assertNotIn("gammelt", self.logs)
        client = self.app(**self.OIDC | {"KVISS_AUTH": "password", "KVISS_PASSWORD": "x"}).test_client()
        self.assertEqual(client.get("/", auth=("", "x")).status_code, 200)
        self.assertEqual(client.get("/logg-inn", auth=("", "x")).status_code, 404)
        self.assertIn("doesn't use KVISS_OIDC_CLIENT_ID", self.logs)

    def test_claudes_connector_works_in_every_mode(self):
        claude = {"KVISS_OIDC_ISSUER": self.ISSUER, "KVISS_MCP_URL": SITE + "/mcp"}
        for env in ({"KVISS_AUTH": "none"}, {"KVISS_AUTH": "password", "KVISS_PASSWORD": "x"}, self.OIDC):
            app = self.app(**env | claude)
            self.assertIsInstance(app.config["KVISS_MCP"].verifier, TokenVerifier)
            self.assertEqual(app.test_client().post("/mcp").status_code, 401)
        self.refused("KVISS_MCP_URL", KVISS_AUTH="none", KVISS_OIDC_ISSUER=self.ISSUER)

    def test_the_development_server_is_open_only_on_this_machine(self):
        for host, mode in ((None, "none"), ("localhost", "none"), ("0.0.0.0", None)):
            env = {} if host is None else {"HOST": host}
            with (self.subTest(host), mock.patch.dict("os.environ", env, clear=True),
                  mock.patch("app.create_app") as create):
                main([])
                self.assertEqual(os.environ.get("KVISS_AUTH"), mode)
                create.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
