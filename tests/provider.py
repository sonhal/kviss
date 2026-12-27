"""An OpenID Connect provider for the tests, on a free port: it signs in `provider.user` without asking. It checks what
a strict provider checks (the client's secret, the redirect address, PKCE, codes used once), and tests can break its
answers to see that kviss notices."""

import base64
import hashlib
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

CLIENT_ID, CLIENT_SECRET = "kviss", "s3cret:with/odd%chars"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class Provider:
    def __init__(self, redirect_uri=None):
        self.redirect_uri = redirect_uri
        self.user = {"sub": "id-kari", "name": "Kari Nordmann", "groups": ["family"]}
        self.claims = {}  # changes to the ID token; None removes a claim
        self.userinfo = None  # instead of the user's own
        self.signing = {"key": KEY, "algorithm": "RS256"}
        self.metadata = {}  # changes to the discovery document
        self.deny = False
        self.codes = {}
        self.requests = []  # (path, the form or query, headers)
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                provider.get(self)

            def do_POST(self):
                provider.post(self)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.issuer = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    @staticmethod
    def send(handler, body, status=200, **headers):
        data = json.dumps(body).encode()
        handler.send_response(status)
        for name, value in {"Content-Type": "application/json", "Content-Length": str(len(data)), **headers}.items():
            handler.send_header(name, value)
        handler.end_headers()
        handler.wfile.write(data)

    def get(self, handler):
        url = urlsplit(handler.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.requests.append((url.path, query, dict(handler.headers)))
        if url.path.startswith("/.well-known/"):
            self.send(handler, {
                "issuer": self.issuer, "authorization_endpoint": self.issuer + "/authorize",
                "token_endpoint": self.issuer + "/token", "userinfo_endpoint": self.issuer + "/userinfo",
                "jwks_uri": self.issuer + "/jwks", "scopes_supported": ["openid", "profile", "groups"],
                **self.metadata})
        elif url.path == "/jwks":
            jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key()))
            self.send(handler, {"keys": [{**jwk, "kid": "main", "alg": "RS256", "use": "sig"}]})
        elif url.path == "/authorize":
            answer = {"state": query["state"]}
            if self.deny:
                answer["error"] = "access_denied"
            else:
                answer["code"] = secrets.token_hex(8)
                self.codes[answer["code"]] = query
            self.send(handler, {}, 302, Location=f"{query['redirect_uri']}?{urlencode(answer)}")
        elif url.path == "/userinfo" and handler.headers["Authorization"] == "Bearer opaque":
            self.send(handler, self.user if self.userinfo is None else self.userinfo)
        else:
            self.send(handler, {"error": "not found"}, 404)

    def post(self, handler):
        body = handler.rfile.read(int(handler.headers["Content-Length"])).decode()
        form = {k: v[0] for k, v in parse_qs(body).items()}
        self.requests.append((handler.path, form, dict(handler.headers)))
        asked = self.codes.pop(form.get("code"), None)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(form.get("code_verifier", "").encode()).digest())
        given = (form.get("client_id"), form.get("client_secret"))
        if basic := handler.headers["Authorization"]:
            given = tuple(unquote(part) for part in base64.b64decode(basic.split()[1]).decode().split(":"))
        if given != (CLIENT_ID, CLIENT_SECRET):
            self.send(handler, {"error": "invalid_client"}, 401)
        elif (asked is None or asked["redirect_uri"] != form["redirect_uri"]
              or (self.redirect_uri and form["redirect_uri"] != self.redirect_uri)
              or asked["code_challenge"].encode() != challenge.rstrip(b"=")):
            self.send(handler, {"error": "invalid_grant"}, 400)
        else:
            now = int(time.time())
            # Like Authelia: the ID token has no name and no groups.
            claims = {"iss": self.metadata.get("issuer", self.issuer), "aud": CLIENT_ID, "sub": self.user["sub"],
                      "iat": now, "exp": now + 300, "nonce": asked["nonce"], **self.claims}
            token = jwt.encode({k: v for k, v in claims.items() if v is not None}, headers={"kid": "main"},
                               **self.signing)
            self.send(handler, {"access_token": "opaque", "token_type": "Bearer", "id_token": token})
