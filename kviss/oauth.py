"""What kviss needs to trust tokens from an outside OAuth 2.1 / OpenID Connect server: its published signing keys,
and the rules for its addresses. Shared by the MCP endpoint (kviss/mcp.py) and the login (kviss/oidc.py)."""

import json
import threading
import time
import urllib.request
from urllib.parse import urlsplit

import jwt

# Asymmetric algorithms only: "none" and the HMAC ones (a key shared with the client) are never accepted.
ALGORITHMS = ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA")
LEEWAY = 30  # seconds of clock difference allowed between kviss and the authorization server
KEYS_MAX_AGE = 600  # seconds before the published keys are fetched again
KEYS_REFRESH_GAP = 60  # an unknown key id fetches the keys again at most this often (forged tokens can't hammer it)


class ConfigurationError(ValueError):
    """Settings that belong together are not all there, or are not usable: kviss doesn't start."""


class AuthError(Exception):
    """The token is missing or not to be trusted: the client signs in again."""

    def __init__(self, description, error="invalid_token"):
        super().__init__(description)
        self.error = error  # None when no token was sent at all (RFC 6750 section 3.1)


class KeysUnavailable(Exception):
    """The authorization server's keys could not be fetched, so no token can be checked: 503."""


def https_url(name, value):
    parts = urlsplit(value)
    local = parts.hostname in {"localhost", "127.0.0.1", "::1"}
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise ConfigurationError(f"{name} must be an https:// URL, got {value!r}")
    if not parts.hostname or parts.query or parts.fragment:
        raise ConfigurationError(f"{name} must be a plain URL without a query or fragment, got {value!r}")
    return value


def fetch_json(url, timeout):
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "kviss"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read(1024 * 1024))


class PublishedKeys:
    """The authorization server's signing keys (its JWKS), found through its metadata and kept for a while."""

    def __init__(self, issuer, timeout=5):
        self.issuer = issuer
        self.timeout = timeout
        self._lock = threading.Lock()
        self._keys = {}  # kid -> jwt.PyJWK
        self._fetched = 0.0

    def _jwks_uri(self):
        # RFC 8414 metadata first, then OpenID Connect discovery: Authelia publishes both.
        problems = []
        for path in ("/.well-known/oauth-authorization-server", "/.well-known/openid-configuration"):
            try:
                uri = fetch_json(self.issuer + path, self.timeout).get("jwks_uri")
            except (OSError, ValueError, AttributeError) as e:
                problems.append(f"{path}: {e}")  # e.g. a TLS error or a timeout: the log should say which
                continue
            if isinstance(uri, str):
                return https_url("jwks_uri", uri)
            problems.append(f"{path}: no jwks_uri")
        raise KeysUnavailable(f"can't find the signing keys of {self.issuer} ({'; '.join(problems)})")

    def _refresh(self):
        try:
            jwks = jwt.PyJWKSet.from_dict(fetch_json(self._jwks_uri(), self.timeout))
        except (OSError, ValueError, ConfigurationError, jwt.PyJWKSetError) as e:
            raise KeysUnavailable(f"can't fetch the signing keys of {self.issuer}: {e}") from e
        self._keys = {key.key_id: key for key in jwks.keys if key.public_key_use in (None, "sig")}
        self._fetched = time.monotonic()

    def get(self, kid):
        with self._lock:
            age = time.monotonic() - self._fetched
            if not self._fetched or age > KEYS_MAX_AGE or (kid not in self._keys and age > KEYS_REFRESH_GAP):
                self._refresh()
            if kid is None and len(self._keys) == 1:
                return next(iter(self._keys.values()))
            key = self._keys.get(kid)
        if key is None:
            raise AuthError("the token is signed with a key the authorization server doesn't publish")
        return key
