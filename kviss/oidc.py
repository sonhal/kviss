"""Signing in with an outside OpenID Connect provider (Authelia, Authentik, Keycloak, ...): kviss is the client, the
"relying party". The provider checks who somebody is; kviss never sees a password.

This is the authorization code flow with PKCE:

1. `start` makes the address to send the browser to, and the secrets that tie the answer to this browser.
2. The provider signs the user in and sends the browser back with a one-time code.
3. `finish` trades the code for an ID token, directly with the provider, and checks it.

The addresses and keys come from the provider's discovery document. Who may sign in is decided by the provider, and
if KVISS_OIDC_GROUPS is set, also by the groups it says the user is in.
"""

import base64
import hashlib
import json
import secrets
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol, Self
from urllib.parse import quote, urlencode, urlsplit

import jwt

from .oauth import ALGORITHMS, LEEWAY, AuthError, ConfigurationError, KeysUnavailable, PublishedKeys, https_url

CALLBACK_PATH = "/logg-inn/retur"
METADATA_MAX_AGE = 3600  # seconds before the discovery document is fetched again
TIMEOUT = 5  # seconds for each request to the provider
MAX_REPLY = 1024 * 1024  # bytes
MAX_DISPLAY_NAME = 100

# Any of these means login with OIDC was meant, so a missing one stops the start instead of leaving kviss open.
LOGIN_SETTINGS = ("KVISS_OIDC_CLIENT_ID", "KVISS_OIDC_CLIENT_SECRET", "KVISS_OIDC_GROUPS", "KVISS_PUBLIC_URL")


class LoginFailed(Exception):
    """The provider's answer can't be used. Trying again may help."""


class NotAllowed(Exception):
    """The user is who they say, but is in none of the groups that may use kviss."""


class ProviderUnavailable(Exception):
    """The provider didn't answer, or not with something usable."""


class Keys(Protocol):
    def get(self, kid: str | None) -> Any: ...


@dataclass(frozen=True)
class Config:
    issuer: str
    client_id: str
    client_secret: str = field(repr=False)
    public_url: str  # where browsers reach kviss: https://kviss.example.com
    groups: frozenset[str] = frozenset()  # empty: everyone the provider signs in

    def __post_init__(self) -> None:
        https_url("KVISS_OIDC_ISSUER", self.issuer)
        https_url("KVISS_PUBLIC_URL", self.public_url)
        if urlsplit(self.public_url).path not in ("", "/"):
            raise ConfigurationError(f"KVISS_PUBLIC_URL must be the address without a path, got {self.public_url!r}")

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Self | None:
        """The login settings, or None when login with OIDC is off. Raises ConfigurationError."""
        values = {name: env.get(name, "").strip() for name in ("KVISS_OIDC_ISSUER", *LOGIN_SETTINGS)}
        if not any(values[name] for name in LOGIN_SETTINGS):
            return None
        if missing := [name for name, value in values.items() if not value and name != "KVISS_OIDC_GROUPS"]:
            raise ConfigurationError(f"login with OIDC also needs {', '.join(missing)}")
        groups = frozenset(g.strip() for g in values["KVISS_OIDC_GROUPS"].split(",") if g.strip())
        if values["KVISS_OIDC_GROUPS"] and not groups:
            raise ConfigurationError("KVISS_OIDC_GROUPS names no group")
        return cls(values["KVISS_OIDC_ISSUER"], values["KVISS_OIDC_CLIENT_ID"], values["KVISS_OIDC_CLIENT_SECRET"],
                   values["KVISS_PUBLIC_URL"], groups)

    @property
    def redirect_uri(self) -> str:
        return self.public_url.rstrip("/") + CALLBACK_PATH

    @property
    def secure(self) -> bool:
        """Whether browsers reach kviss over https. http is only accepted for localhost, for development."""
        return urlsplit(self.public_url).scheme == "https"


@dataclass(frozen=True)
class Attempt:
    """A sign-in in progress. The browser keeps it in a cookie, so an answer only works where it was asked for."""

    state: str
    nonce: str
    verifier: str
    next: str  # the page to show afterwards

    def dump(self) -> str:
        return base64.urlsafe_b64encode(json.dumps(asdict(self)).encode()).decode()

    @classmethod
    def load(cls, value: str) -> Self | None:
        try:
            data = json.loads(base64.urlsafe_b64decode(value.encode()))
            attempt = cls(**data)
        except (ValueError, TypeError):
            return None
        return attempt if all(isinstance(v, str) and v for v in data.values()) else None


@dataclass(frozen=True)
class Identity:
    issuer: str
    subject: str  # with the issuer, the user's lasting identity; names and addresses can change hands
    name: str  # for display only


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """The requests carry the client secret and the code, so they go only to the address that was looked up."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_opener = urllib.request.build_opener(_NoRedirects)


def _request_json(url: str, headers: dict[str, str], data: bytes | None = None) -> dict[str, Any]:
    request = urllib.request.Request(url, data, {"Accept": "application/json", "User-Agent": "kviss", **headers})
    try:
        with _opener.open(request, timeout=TIMEOUT) as response:
            reply = json.loads(response.read(MAX_REPLY))
    except urllib.error.HTTPError as e:
        with e:
            body = e.read(500).decode(errors="replace")
        # 4xx is an answer (a used code, a wrong client secret); the rest is a provider in trouble.
        kind = LoginFailed if 400 <= e.code < 500 else ProviderUnavailable
        raise kind(f"{url} answered {e.code}: {body}") from e
    except (OSError, ValueError) as e:
        raise ProviderUnavailable(f"{url}: {e}") from e
    if not isinstance(reply, dict):
        raise ProviderUnavailable(f"{url}: not a JSON object")
    return reply


def _display_name(claims: Mapping[str, Any]) -> str:
    for claim in ("name", "preferred_username", "nickname", "sub"):
        value = claims.get(claim)
        if isinstance(value, str) and (name := " ".join("".join(c if c.isprintable() else " " for c in value).split())):
            return name[:MAX_DISPLAY_NAME]
    return "?"


class Client:
    """Kviss's side of the sign-in. `keys` is anything with .get(kid) -> jwt.PyJWK."""

    def __init__(self, config: Config, keys: Keys | None = None) -> None:
        self.config = config
        self.keys: Keys = keys or PublishedKeys(config.issuer.rstrip("/"), TIMEOUT)
        self._lock = threading.Lock()
        self._metadata: dict[str, Any] = {}
        self._fetched = 0.0

    def metadata(self) -> dict[str, Any]:
        """The provider's discovery document. Fetched on the first sign-in, not at start, so kviss starts without it."""
        with self._lock:
            if self._metadata and time.monotonic() - self._fetched < METADATA_MAX_AGE:
                return self._metadata
            url = self.config.issuer.rstrip("/") + "/.well-known/openid-configuration"
            try:
                found = _request_json(url, {})
            except LoginFailed as e:  # a 404 here is a wrong or broken provider, not a failed attempt
                raise ProviderUnavailable(str(e)) from e
            # Some issuers end in a slash. Tokens are compared with the exact form the provider uses.
            if str(found.get("issuer", "")).rstrip("/") != self.config.issuer.rstrip("/"):
                raise ProviderUnavailable(f"{url} is for the issuer {found.get('issuer')!r}, not KVISS_OIDC_ISSUER")
            try:
                for name in ("authorization_endpoint", "token_endpoint"):
                    https_url(name, str(found.get(name, "")))
                if found.get("userinfo_endpoint"):
                    https_url("userinfo_endpoint", str(found["userinfo_endpoint"]))
            except ConfigurationError as e:
                raise ProviderUnavailable(f"{url}: {e}") from e
            self._metadata, self._fetched = found, time.monotonic()
            return found

    def start(self, next_page: str) -> tuple[str, Attempt]:
        """The provider's address to send the browser to, and the attempt the browser has to bring back."""
        metadata = self.metadata()
        attempt = Attempt(secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(48), next_page)
        scopes = ["openid", "profile"]
        # Asked for only where it exists: some providers refuse unknown scopes and send the groups without one.
        if self.config.groups and "groups" in (metadata.get("scopes_supported") or ()):
            scopes.append("groups")
        challenge = base64.urlsafe_b64encode(hashlib.sha256(attempt.verifier.encode()).digest()).rstrip(b"=").decode()
        query = urlencode({
            "response_type": "code", "client_id": self.config.client_id, "redirect_uri": self.config.redirect_uri,
            "scope": " ".join(scopes), "state": attempt.state, "nonce": attempt.nonce,
            "code_challenge": challenge, "code_challenge_method": "S256"}, quote_via=quote)
        return f"{metadata['authorization_endpoint']}?{query}", attempt

    def finish(self, code: str, attempt: Attempt) -> Identity:
        """Who signed in. Raises LoginFailed, NotAllowed or ProviderUnavailable."""
        metadata = self.metadata()
        tokens = self._trade(metadata, code, attempt.verifier)
        claims = self._check(tokens.get("id_token"), metadata["issuer"], attempt.nonce)
        # Many providers (Authelia since 4.39) leave the name and groups out of the ID token, and answer them here.
        if metadata.get("userinfo_endpoint") and isinstance(tokens.get("access_token"), str):
            info = _request_json(metadata["userinfo_endpoint"], {"Authorization": f"Bearer {tokens['access_token']}"})
            if info.get("sub") != claims["sub"]:
                raise LoginFailed("the userinfo answer is about another user")
            claims = {**info, **claims}  # the signed token wins
        if self.config.groups:
            groups = claims.get("groups")
            names = groups if isinstance(groups, list) else [groups]
            member = {name for name in names if isinstance(name, str)}
            if not member & self.config.groups:
                raise NotAllowed(f"user {claims['sub']!r} is in none of the groups in KVISS_OIDC_GROUPS")
        return Identity(metadata["issuer"], claims["sub"], _display_name(claims))

    def _trade(self, metadata: Mapping[str, Any], code: str, verifier: str) -> dict[str, Any]:
        form = {"grant_type": "authorization_code", "code": code, "redirect_uri": self.config.redirect_uri,
                "code_verifier": verifier}
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        if "client_secret_basic" in (metadata.get("token_endpoint_auth_methods_supported") or ["client_secret_basic"]):
            # Both parts are form-encoded before they are joined (RFC 6749 section 2.3.1).
            pair = f"{quote(self.config.client_id, safe='')}:{quote(self.config.client_secret, safe='')}"
            headers["Authorization"] = "Basic " + base64.b64encode(pair.encode()).decode()
        else:
            form |= {"client_id": self.config.client_id, "client_secret": self.config.client_secret}
        return _request_json(metadata["token_endpoint"], headers, urlencode(form).encode())

    def _check(self, token: object, issuer: str, nonce: str) -> dict[str, Any]:
        """The ID token's claims, when it is signed by the provider, for kviss, and for this very attempt."""
        if not isinstance(token, str):
            raise LoginFailed("the provider sent no ID token")
        try:
            header = jwt.get_unverified_header(token)
            alg = header.get("alg")
            if alg not in ALGORITHMS:
                raise LoginFailed(f"the ID token's algorithm {alg!r} is not accepted")
            claims = jwt.decode(token, self.keys.get(header.get("kid")), algorithms=[alg],
                                audience=self.config.client_id, issuer=issuer, leeway=LEEWAY,
                                options={"require": ["exp", "iat", "iss", "aud", "sub"]})
        except (jwt.InvalidTokenError, AuthError) as e:
            raise LoginFailed(f"the ID token is not valid: {e}") from e
        except KeysUnavailable as e:
            raise ProviderUnavailable(str(e)) from e
        if not claims["sub"]:
            raise LoginFailed("the ID token names no user")
        if not secrets.compare_digest(str(claims.get("nonce", "")).encode(), nonce.encode()):
            raise LoginFailed("the ID token is for another sign-in")
        several = isinstance(claims["aud"], list) and len(claims["aud"]) > 1
        if (several or "azp" in claims) and claims.get("azp") != self.config.client_id:
            raise LoginFailed("the ID token was issued to another client")
        return claims
