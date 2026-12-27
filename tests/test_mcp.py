"""The MCP endpoint (/mcp): access tokens, the JSON-RPC protocol and the quiz tools.

Tokens are signed here with keys made for the test, standing in for the authorization server's (Authelia's).
"""

import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import jwt
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from PIL import Image

from app import create_app
from kviss import download
from kviss import mcp as mcp_server
from kviss.mcp import TokenVerifier
from kviss.oauth import KEYS_REFRESH_GAP, AuthError, ConfigurationError, KeysUnavailable, PublishedKeys

ISSUER = "https://auth.example.com"
URL = "https://kviss.example.com/mcp"
QUIZ = {"title": "Test", "slug": "test", "categories": [
    {"name": "Cat", "questions": [{"value": 100, "question": "Q1", "answer": "A1"}]}]}


def public_jwk(private, kid, alg):
    jwk = json.loads(jwt.algorithms.get_default_algorithms()[alg].to_jwk(private.public_key()))
    return {**jwk, "kid": kid, "alg": alg, "use": "sig"}


RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_RSA_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
EC_KEY = ec.generate_private_key(ec.SECP256R1())
JWKS = {"keys": [public_jwk(RSA_KEY, "main", "RS256"), public_jwk(EC_KEY, "ec", "ES256")]}


class StaticKeys:
    """PublishedKeys without the network."""

    def __init__(self, jwks=JWKS):
        self.keys = {k.key_id: k for k in jwt.PyJWKSet.from_dict(jwks).keys}

    def get(self, kid):
        if kid not in self.keys:
            raise AuthError("unknown key")
        return self.keys[kid]


def token(key=RSA_KEY, alg="RS256", kid="main", typ="at+jwt", **claims):
    now = int(time.time())
    body = {"iss": ISSUER, "aud": [URL], "sub": "user-1", "client_id": "claude", "iat": now, "nbf": now,
            "exp": now + 3600, "scp": ["offline_access"], **claims}
    body = {k: v for k, v in body.items() if v is not None}
    headers = {k: v for k, v in {"kid": kid, "typ": typ}.items() if v is not None}
    return jwt.encode(body, key, algorithm=alg, headers=headers)


class McpTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.media = self.tmp / "media"
        self.media.mkdir()
        (self.media / "song.mp3").write_bytes(b"")
        (self.media / "photo.jpg").write_bytes(b"")
        self.verifier = TokenVerifier(ISSUER, URL, keys=StaticKeys())
        app = create_app(self.tmp / "kviss.db", password="host", media_dir=self.media, seed=[], mcp=self.verifier)
        self.client = app.test_client()
        self.auth = {"Authorization": f"Bearer {token()}"}
        self.ids = iter(range(1, 1000))

    def rpc(self, method, params=None, headers=None, status=200):
        message = {"jsonrpc": "2.0", "id": next(self.ids), "method": method}
        if params is not None:
            message["params"] = params
        r = self.client.post("/mcp", json=message, headers=self.auth if headers is None else headers)
        self.assertEqual(r.status_code, status, r.get_data(as_text=True))
        return r.get_json()

    def call(self, tool, /, **args):
        result = self.rpc("tools/call", {"name": tool, "arguments": args})["result"]
        if not result.get("isError"):
            self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])
        return result

    def ok(self, tool, /, **args):
        result = self.call(tool, **args)
        self.assertFalse(result.get("isError"), result)
        return result["structuredContent"]

    def error(self, tool, /, **args):
        result = self.call(tool, **args)
        self.assertTrue(result.get("isError"), result)
        return result["content"][0]["text"]


class TokenTest(McpTest):
    def unauthorized(self, header, error="invalid_token"):
        r = self.client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                             headers={"Authorization": header} if header else {})
        self.assertEqual(r.status_code, 401, r.get_data(as_text=True))
        challenge = r.headers["WWW-Authenticate"]
        self.assertTrue(challenge.startswith('Bearer resource_metadata="https://kviss.example.com/'
                                             '.well-known/oauth-protected-resource/mcp"'), challenge)
        if error:
            self.assertIn(f'error="{error}"', challenge)
        else:
            self.assertNotIn("error=", challenge)
        return r.get_json()["error_description"]

    def test_a_valid_token_is_accepted(self):
        self.assertEqual(self.rpc("ping")["result"], {})
        self.auth = {"Authorization": f"bearer {token(key=EC_KEY, alg='ES256', kid='ec')}"}
        self.assertEqual(self.rpc("ping")["result"], {})

    def test_no_token_asks_the_client_to_sign_in(self):
        self.unauthorized(None, error=None)
        self.unauthorized("Bearer ", error=None)

    def test_the_host_password_does_not_open_mcp(self):
        self.unauthorized("Basic Omhvc3Q=", error=None)  # ":host", the right password

    def test_a_token_does_not_open_the_rest_of_the_app(self):
        self.assertEqual(self.client.get("/api/quizzes", headers=self.auth).status_code, 401)
        self.assertEqual(self.client.get("/", headers=self.auth).status_code, 401)

    def test_expired(self):
        self.assertIn("expired", self.unauthorized(f"Bearer {token(exp=int(time.time()) - 120)}"))

    def test_clock_difference_within_the_leeway(self):
        self.auth = {"Authorization": f"Bearer {token(exp=int(time.time()) - 5)}"}
        self.rpc("ping")

    def test_issued_for_another_app(self):
        self.assertIn("not issued for this kviss", self.unauthorized(f"Bearer {token(aud=['https://other/mcp'])}"))
        self.unauthorized(f"Bearer {token(aud=None)}")

    def test_issued_by_another_server(self):
        self.unauthorized(f"Bearer {token(iss='https://evil.example.com')}")
        self.unauthorized(f"Bearer {token(iss=None)}")

    def test_an_id_token_is_not_an_access_token(self):
        self.assertIn("at+jwt", self.unauthorized(f"Bearer {token(typ='JWT')}"))
        self.unauthorized(f"Bearer {token(typ=None)}")

    def test_signed_with_another_key(self):
        self.assertIn("not valid", self.unauthorized(f"Bearer {token(key=OTHER_RSA_KEY)}"))
        self.unauthorized(f"Bearer {token(kid='unknown')}")

    def test_a_key_for_another_algorithm(self):
        # The EC key's id on an RSA signature, and an HMAC signature (a shared secret, never accepted).
        self.unauthorized(f"Bearer {token(kid='ec')}")
        hmac = jwt.encode(jwt.decode(token(), options={"verify_signature": False}), "a" * 32, algorithm="HS256",
                          headers={"kid": "main", "typ": "at+jwt"})
        self.assertIn("'HS256' is not accepted", self.unauthorized(f"Bearer {hmac}"))

    def test_unsigned(self):
        header = jwt.utils.base64url_encode(json.dumps({"alg": "none", "typ": "at+jwt", "kid": "main"}).encode())
        claims = jwt.decode(token(), options={"verify_signature": False})
        body = jwt.utils.base64url_encode(json.dumps(claims).encode())
        self.unauthorized(f"Bearer {header.decode()}.{body.decode()}.")

    def test_required_claims(self):
        self.unauthorized(f"Bearer {token(sub=None)}")
        self.unauthorized(f"Bearer {token(exp=None)}")

    def test_garbage(self):
        self.assertIn("not a JWT", self.unauthorized("Bearer not-a-token"))

    def test_keys_unavailable(self):
        self.verifier.keys = mock.Mock(get=mock.Mock(side_effect=KeysUnavailable("down")))
        with self.assertLogs("app", level="ERROR"):
            r = self.client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}, headers=self.auth)
        self.assertEqual(r.status_code, 503)


class EndpointTest(McpTest):
    def test_metadata_needs_no_login(self):
        for path in ("/.well-known/oauth-protected-resource/mcp", "/.well-known/oauth-protected-resource"):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.get_json()["resource"], URL)
            self.assertEqual(r.get_json()["authorization_servers"], [ISSUER])

    def test_off_unless_configured(self):
        app = create_app(self.tmp / "other.db", password="", media_dir=self.media, seed=[])
        client = app.test_client()
        self.assertEqual(client.post("/mcp", json={}, headers=self.auth).status_code, 404)
        self.assertEqual(client.get("/.well-known/oauth-protected-resource/mcp").status_code, 404)

    def test_settings(self):
        env = {"KVISS_OIDC_ISSUER": ISSUER + "/", "KVISS_MCP_URL": URL}
        with mock.patch.dict("os.environ", env):
            app = create_app(self.tmp / "env.db", password="", media_dir=self.media, seed=[])
        metadata = app.test_client().get("/.well-known/oauth-protected-resource/mcp").get_json()
        self.assertEqual(metadata["authorization_servers"], [ISSUER])
        for bad in ({"KVISS_OIDC_ISSUER": ISSUER}, {"KVISS_MCP_URL": URL},
                    {"KVISS_OIDC_ISSUER": "http://auth.example.com", "KVISS_MCP_URL": URL},
                    {"KVISS_OIDC_ISSUER": ISSUER, "KVISS_MCP_URL": "https://kviss.example.com/"},
                    {"KVISS_OIDC_ISSUER": ISSUER, "KVISS_MCP_URL": "https://kviss.example.com/mcp?x=1"}):
            with self.subTest(bad), mock.patch.dict("os.environ", bad), self.assertRaises(ConfigurationError):
                create_app(self.tmp / "bad.db", password="", media_dir=self.media, seed=[])
        self.assertEqual(mcp_server.check_config("http://localhost:9091", "http://localhost:8000/mcp"),
                         ("http://localhost:9091", "http://localhost:8000/mcp"))

    def test_only_post(self):
        self.assertEqual(self.client.get("/mcp", headers=self.auth).status_code, 405)
        self.assertEqual(self.client.delete("/mcp", headers=self.auth).status_code, 405)

    def test_cross_site_posts_are_refused(self):
        r = self.client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                             headers={**self.auth, "Origin": "https://evil.example.com"})
        self.assertEqual(r.status_code, 403)

    def test_initialize(self):
        result = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                         "clientInfo": {"name": "test", "version": "1"}})["result"]
        self.assertEqual(result["protocolVersion"], "2025-06-18")
        self.assertIn("tools", result["capabilities"])
        self.assertEqual(result["serverInfo"]["name"], "kviss")
        newest = self.rpc("initialize", {"protocolVersion": "2099-01-01"})["result"]["protocolVersion"]
        self.assertEqual(newest, mcp_server.PROTOCOL_VERSIONS[0])

    def test_protocol_version_header(self):
        self.rpc("ping", headers={**self.auth, "MCP-Protocol-Version": "2025-11-25"})
        self.rpc("ping", headers={**self.auth, "MCP-Protocol-Version": "1999-01-01"}, status=400)

    def test_notifications_get_no_answer(self):
        r = self.client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                             headers=self.auth)
        self.assertEqual((r.status_code, r.get_data()), (202, b""))

    def test_bad_messages(self):
        for body, code in ((b"{", -32700), (b"[]", -32600), (b'{"id": 1, "method": "ping"}', -32600),
                           (b'{"jsonrpc": "2.0", "id": true, "method": "ping"}', -32600)):
            with self.subTest(body):
                r = self.client.post("/mcp", data=body, headers={**self.auth, "Content-Type": "application/json"})
                self.assertEqual(r.status_code, 400)
                self.assertEqual(r.get_json()["error"]["code"], code)
        self.assertEqual(self.rpc("resources/list")["error"]["code"], -32601)

    def test_tool_list(self):
        tools = {t["name"]: t for t in self.rpc("tools/list")["result"]["tools"]}
        self.assertEqual(set(tools), {"list_quizzes", "get_quiz", "get_quiz_format", "list_media",
                                      "validate_quiz", "save_quiz", "delete_quiz", "add_media_from_url",
                                      "delete_media"})
        self.assertTrue(tools["delete_media"]["annotations"]["destructiveHint"])
        self.assertTrue(tools["delete_quiz"]["annotations"]["destructiveHint"])
        self.assertTrue(tools["get_quiz"]["annotations"]["readOnlyHint"])

        def refs(node):
            if isinstance(node, dict):
                yield from ([node["$ref"]] if "$ref" in node else [])
                for value in node.values():
                    yield from refs(value)
            elif isinstance(node, list):
                for value in node:
                    yield from refs(value)

        for tool in tools.values():  # every $ref must resolve from the root of the tool's own schema
            for ref in refs(tool["inputSchema"]):
                self.assertTrue(ref.startswith("#/$defs/"), ref)
                self.assertIn(ref.removeprefix("#/$defs/"), tool["inputSchema"]["$defs"], (tool["name"], ref))

    def test_unknown_tool_and_arguments(self):
        self.assertEqual(self.rpc("tools/call", {"name": "drop_tables"})["error"]["code"], -32602)
        r = self.rpc("tools/call", {"name": "get_quiz", "arguments": {"slug": "x", "extra": 1}})
        self.assertEqual(r["error"]["code"], -32602)
        r = self.rpc("tools/call", {"name": "get_quiz", "arguments": {}})
        self.assertEqual(r["error"]["code"], -32602)


class ToolTest(McpTest):
    def test_save_read_list_delete(self):
        saved = self.ok("save_quiz", quiz=QUIZ)
        self.assertEqual((saved["slug"], saved["created"], saved["questions"]), ("test", True, 1))
        got = self.ok("get_quiz", slug="test")
        self.assertEqual(got["quiz"]["title"], "Test")
        self.assertEqual(self.ok("list_quizzes")["quizzes"][0]["slug"], "test")
        # What get_quiz gives can be saved again as it is.
        self.assertFalse(self.ok("save_quiz", quiz=got["quiz"])["created"])
        self.assertEqual(self.ok("delete_quiz", slug="test"), {"deleted": "test"})
        self.assertEqual(self.ok("list_quizzes"), {"quizzes": []})
        self.assertIn("no quiz", self.error("get_quiz", slug="test"))
        self.assertIn("no quiz", self.error("delete_quiz", slug="test"))

    def test_saved_quiz_is_the_one_the_app_uses(self):
        self.ok("save_quiz", quiz=QUIZ)
        r = self.client.get("/api/quizzes/test", headers={"Authorization": "Basic Omhvc3Q="})
        self.assertEqual(r.get_json()["categories"], QUIZ["categories"])

    def test_problems_are_listed_and_nothing_is_saved(self):
        bad = {"title": "Bad", "categories": [{"name": "C", "questions": [
            {"value": "100", "question": "Q", "anwser": "A"}]}]}
        text = self.error("save_quiz", quiz=bad)
        self.assertIn("'value' must be a whole number", text)
        self.assertIn("'anwser' is not a known field", text)
        self.assertIn("'answer' is required", text)
        self.assertEqual(self.ok("list_quizzes"), {"quizzes": []})
        self.assertIn("must be an object", self.error("save_quiz", quiz="not a quiz"))

    def test_validate(self):
        self.assertEqual(self.ok("validate_quiz", quiz=QUIZ), {"valid": True, "slug": "test", "replaces": False})
        result = self.ok("validate_quiz", quiz={"title": "x", "categories": []})
        self.assertFalse(result["valid"])
        self.assertTrue(result["problems"])
        self.assertEqual(self.ok("list_quizzes"), {"quizzes": []})
        self.ok("save_quiz", quiz=QUIZ)
        self.assertTrue(self.ok("validate_quiz", quiz=QUIZ)["replaces"])

    def test_an_edit_made_meanwhile_is_not_overwritten(self):
        self.ok("save_quiz", quiz=QUIZ)
        read = self.ok("get_quiz", slug="test")["updated_at"]
        changed = {**QUIZ, "title": "Changed"}
        with mock.patch("kviss.store.now", return_value="2099-01-01T00:00:00+00:00"):
            self.ok("save_quiz", quiz=changed)  # someone else, e.g. in the builder
        self.assertIn("changed or deleted since", self.error("save_quiz", quiz=QUIZ, expected_updated_at=read))
        self.assertEqual(self.ok("get_quiz", slug="test")["quiz"]["title"], "Changed")
        self.ok("save_quiz", quiz=QUIZ, expected_updated_at="2099-01-01T00:00:00+00:00")
        self.assertIn("changed or deleted", self.error("save_quiz", quiz={**QUIZ, "slug": "new"},
                                                       expected_updated_at=read))

    def test_create_only(self):
        self.ok("save_quiz", quiz=QUIZ, create_only=True)
        self.assertIn("already a quiz", self.error("save_quiz", quiz=QUIZ, create_only=True))
        self.assertIn("true or false", self.error("save_quiz", quiz=QUIZ, create_only="yes"))

    def test_media(self):
        listed = {f["name"]: f for f in self.ok("list_media")["files"]}
        self.assertEqual({n: f["kind"] for n, f in listed.items()}, {"song.mp3": "audio", "photo.jpg": "picture"})
        quiz = {"title": "M", "categories": [{"name": "C", "questions": [
            {"value": 100, "question": "Q", "answer": "A", "audio": "song.mp3", "image": "photo.jpg"}]}]}
        self.ok("save_quiz", quiz=quiz)
        listed = {f["name"]: f for f in self.ok("list_media")["files"]}
        self.assertEqual(listed["song.mp3"]["quizzes"], ["m"])
        missing = {**quiz, "categories": [{"name": "C", "questions": [
            {"value": 100, "question": "Q", "answer": "A", "audio": "nope.mp3"}]}]}
        self.assertIn("audio file not found", self.error("save_quiz", quiz=missing))

    def fake_download(self, body, filename="picture.png", error=None):
        def open_url(url, user_agent):
            self.assertIn("kviss/", user_agent)
            if error:
                raise download.DownloadError(error)
            d = io.BytesIO(body)
            d.filename, d.url = filename, url
            return d
        return mock.patch("kviss.download.open_url", side_effect=open_url)

    def test_add_a_picture_from_a_url_use_it_and_delete_it(self):
        png = io.BytesIO()
        Image.new("RGB", (40, 30), "red").save(png, "PNG")
        with self.fake_download(png.getvalue(), "Eiffel%20Tower.png"):
            added = self.ok("add_media_from_url", url="https://img.example.org/Eiffel%20Tower.png", name="Eiffeltårnet")
        self.assertEqual(added, {"file": "eiffeltarnet.jpg", "format": "JPEG, 40 × 30", "already_there": False})
        self.assertTrue((self.media / "eiffeltarnet.jpg").is_file())
        with self.fake_download(png.getvalue()):
            self.assertTrue(self.ok("add_media_from_url", url="https://img.example.org/x.png",
                                    name="eiffeltarnet")["already_there"])
        quiz = {"title": "P", "categories": [{"name": "C", "questions": [
            {"value": 100, "question": "Q", "answer": "A", "image": "eiffeltarnet.jpg"}]}]}
        self.ok("save_quiz", quiz=quiz)
        self.assertIn("in use (p)", self.error("delete_media", name="eiffeltarnet.jpg"))
        self.ok("delete_quiz", slug="p")
        self.assertEqual(self.ok("delete_media", name="eiffeltarnet.jpg"), {"deleted": "eiffeltarnet.jpg"})
        self.assertFalse((self.media / "eiffeltarnet.jpg").exists())
        self.assertIn("no media file", self.error("delete_media", name="eiffeltarnet.jpg"))
        self.assertIn("no media file", self.error("delete_media", name="../kviss.db"))

    def test_the_name_comes_from_the_url_when_none_is_given(self):
        png = io.BytesIO()
        Image.new("RGB", (4, 4)).save(png, "PNG")
        with self.fake_download(png.getvalue(), "Eiffel Tower.png"):
            self.assertEqual(self.ok("add_media_from_url", url="https://x.example.org/a")["file"], "eiffel-tower.jpg")

    def test_a_web_page_is_not_a_picture(self):
        with self.fake_download(b"<!doctype html><title>Eiffel Tower</title>"):
            text = self.error("add_media_from_url", url="https://example.org/wiki/Eiffel_Tower")
        self.assertIn("verken en lydfil eller et bilde", text)
        self.assertEqual(sorted(p.name for p in self.media.iterdir()), ["photo.jpg", "song.mp3"])

    def test_download_errors_are_explained(self):
        with self.fake_download(b"", error="only https:// URLs can be fetched"):
            self.assertIn("only https://", self.error("add_media_from_url", url="http://example.org/a.png"))

    def test_media_writes_are_logged(self):
        png = io.BytesIO()
        Image.new("RGB", (4, 4)).save(png, "PNG")
        with self.assertLogs("app", level="INFO") as logs, self.fake_download(png.getvalue()):
            self.ok("add_media_from_url", url="https://img.example.org/a.png", name="a")
        self.assertIn("add_media_from_url 'a.jpg from https://img.example.org/a.png' by user-1", logs.output[0])

    def test_format_example_is_a_valid_quiz(self):
        fmt = self.ok("get_quiz_format")
        self.assertIn("title", fmt["guide"])
        self.assertIn("Quiz", fmt["schema"]["$defs"])
        self.assertTrue(self.ok("validate_quiz", quiz=fmt["example"])["valid"])

    def test_writes_are_logged_with_the_user(self):
        with self.assertLogs("app", level="INFO") as logs:
            self.ok("save_quiz", quiz=QUIZ)
        self.assertIn("save_quiz 'test' by user-1 (client claude)", logs.output[0])


class PublishedKeysTest(unittest.TestCase):
    def setUp(self):
        self.fetched = []
        self.metadata = {"issuer": ISSUER, "jwks_uri": ISSUER + "/jwks.json"}

        def fetch(url, timeout):
            self.fetched.append(url)
            if url.endswith("/.well-known/oauth-authorization-server"):
                return self.metadata
            if url == ISSUER + "/jwks.json":
                return JWKS
            raise OSError("not found")

        patcher = mock.patch("kviss.oauth.fetch_json", side_effect=fetch)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.keys = PublishedKeys(ISSUER)

    def test_keys_are_found_through_the_metadata_and_kept(self):
        self.assertEqual(self.keys.get("main").key_id, "main")
        self.assertEqual(self.keys.get("ec").key_id, "ec")
        self.assertEqual(self.fetched, [ISSUER + "/.well-known/oauth-authorization-server", ISSUER + "/jwks.json"])
        verifier = TokenVerifier(ISSUER, URL, keys=self.keys)
        self.assertEqual(verifier.verify(f"Bearer {token()}")["sub"], "user-1")

    def test_unknown_key_ids_fetch_again_at_most_once_a_minute(self):
        self.keys.get("main")
        for _ in range(5):
            with self.assertRaises(AuthError):
                self.keys.get("forged")
        self.assertEqual(len(self.fetched), 2)
        later = time.monotonic() + KEYS_REFRESH_GAP + 1
        with mock.patch("time.monotonic", return_value=later), self.assertRaises(AuthError):
            self.keys.get("forged")
        self.assertEqual(len(self.fetched), 4)

    def test_no_usable_jwks_uri(self):
        self.metadata = {"issuer": ISSUER}
        with self.assertRaisesRegex(KeysUnavailable, "oauth-authorization-server: no jwks_uri.*openid-configuration: "
                                                     "not found"):  # the log says why, e.g. a TLS error
            self.keys.get("main")
        self.metadata = {"issuer": ISSUER, "jwks_uri": "http://auth.example.com/jwks.json"}
        with self.assertRaises(KeysUnavailable):
            self.keys.get("main")


if __name__ == "__main__":
    unittest.main()
