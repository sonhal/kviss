"""Kviss as an MCP server, so Claude (or another MCP client) can manage quizzes and their pictures and audio.

The protocol is MCP's Streamable HTTP transport in its stateless form: every request is one JSON-RPC message
POSTed to /mcp, answered with one JSON body. Nothing is kept between requests, so there are no sessions and no
server-sent events; the tools are quick, and a quiz is saved or not by the time the answer is sent.

Nobody signs in to kviss itself here. An outside OAuth 2.1 authorization server (Authelia, in docs/claude.md)
signs the user in and issues access tokens; kviss only checks them (it is the "resource server"):

- /.well-known/oauth-protected-resource/... (RFC 9728) tells the client which authorization server to use.
- Each request carries `Authorization: Bearer <token>`. The token must be a signed JWT access token (RFC 9068,
  `typ: at+jwt`), signed by one of the server's published keys, issued by that server, for this endpoint's URL
  (`aud`), and not expired. Anything else gets 401 with a WWW-Authenticate header pointing at the metadata.

Who may get a token (a user, a group, 2FA) is decided by the authorization server, not here.
"""

import json
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import jwt

from audio import MediaError, MediaInUse
from schemas import MAX_CATEGORIES, MAX_PLAYERS, MAX_QUESTIONS, ConfigError, Quiz

from . import download

# Newest first: an unknown version asked for by a client gets the newest one, which the client may then refuse.
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")
# Asymmetric algorithms only: "none" and the HMAC ones (a key shared with the client) are never accepted.
ALGORITHMS = ("RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA")
ACCESS_TOKEN_TYPES = {"at+jwt", "application/at+jwt"}
LEEWAY = 30  # seconds of clock difference allowed between kviss and the authorization server
KEYS_MAX_AGE = 600  # seconds before the published keys are fetched again
KEYS_REFRESH_GAP = 60  # an unknown key id fetches the keys again at most this often (forged tokens can't hammer it)


class ConfigurationError(ValueError):
    """KVISS_OIDC_ISSUER and KVISS_MCP_URL are missing one of the two, or are not usable URLs."""


class AuthError(Exception):
    """The request has no usable access token: 401, and the client signs in again."""

    def __init__(self, description, error="invalid_token"):
        super().__init__(description)
        self.error = error  # None when no token was sent at all (RFC 6750 section 3.1)


class KeysUnavailable(Exception):
    """The authorization server's keys could not be fetched, so no token can be checked: 503."""


def _https_url(name, value):
    parts = urlsplit(value)
    local = parts.hostname in {"localhost", "127.0.0.1", "::1"}
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise ConfigurationError(f"{name} must be an https:// URL, got {value!r}")
    if not parts.hostname or parts.query or parts.fragment:
        raise ConfigurationError(f"{name} must be a plain URL without a query or fragment, got {value!r}")
    return value


def check_config(issuer, url):
    """(issuer, url) from the settings, or None when the MCP endpoint is off. Raises ConfigurationError."""
    issuer, url = (issuer or "").strip(), (url or "").strip()
    if not issuer and not url:
        return None
    if not issuer or not url:
        raise ConfigurationError("set both KVISS_OIDC_ISSUER and KVISS_MCP_URL to turn on the MCP endpoint")
    _https_url("KVISS_OIDC_ISSUER", issuer)
    _https_url("KVISS_MCP_URL", url)
    if urlsplit(url).path != "/mcp":
        raise ConfigurationError(f"KVISS_MCP_URL must end in /mcp, the endpoint's path, got {url!r}")
    return issuer.rstrip("/"), url


def _fetch_json(url, timeout):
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
                uri = _fetch_json(self.issuer + path, self.timeout).get("jwks_uri")
            except (OSError, ValueError, AttributeError) as e:
                problems.append(f"{path}: {e}")  # e.g. a TLS error or a timeout: the log should say which
                continue
            if isinstance(uri, str):
                return _https_url("jwks_uri", uri)
            problems.append(f"{path}: no jwks_uri")
        raise KeysUnavailable(f"can't find the signing keys of {self.issuer} ({'; '.join(problems)})")

    def _refresh(self):
        try:
            jwks = jwt.PyJWKSet.from_dict(_fetch_json(self._jwks_uri(), self.timeout))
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


class TokenVerifier:
    """Checks the bearer tokens sent to /mcp. `keys` is anything with .get(kid) -> jwt.PyJWK (tests pass their own)."""

    def __init__(self, issuer, url, keys=None):
        self.issuer, self.url = check_config(issuer, url) or (None, None)
        if self.issuer is None:
            raise ConfigurationError("TokenVerifier needs an issuer and the MCP URL")
        self.keys = keys or PublishedKeys(self.issuer)

    @property
    def metadata_url(self):
        """Where the protected resource metadata for self.url is (RFC 9728 section 3.1)."""
        parts = urlsplit(self.url)
        return f"{parts.scheme}://{parts.netloc}/.well-known/oauth-protected-resource{parts.path}"

    def metadata(self):
        return {
            "resource": self.url,
            "authorization_servers": [self.issuer],
            "bearer_methods_supported": ["header"],
            "resource_name": "Kviss",
        }

    def verify(self, authorization):
        """The token's claims, from the Authorization header's value. Raises AuthError or KeysUnavailable."""
        scheme, _, token = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            raise AuthError("sign in to use kviss", error=None)
        token = token.strip()
        try:
            header = jwt.get_unverified_header(token)
        except jwt.InvalidTokenError as e:
            raise AuthError("the token is not a JWT") from e
        if str(header.get("typ", "")).lower() not in ACCESS_TOKEN_TYPES:
            raise AuthError("the token is not a JWT access token (typ at+jwt)")
        alg = header.get("alg")
        if alg not in ALGORITHMS:
            raise AuthError(f"the token's algorithm {alg!r} is not accepted")
        key = self.keys.get(header.get("kid"))
        try:
            return jwt.decode(
                token, key, algorithms=[alg], audience=self.url, issuer=self.issuer, leeway=LEEWAY,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]})
        except jwt.ExpiredSignatureError as e:
            raise AuthError("the token has expired") from e
        except jwt.InvalidAudienceError as e:
            raise AuthError("the token was not issued for this kviss") from e
        except jwt.InvalidTokenError as e:
            raise AuthError(f"the token is not valid: {e}") from e


# --- the tools ------------------------------------------------------------------------------------------------

FORMAT_GUIDE = f"""\
A kviss quiz is a Jeopardy-style board: categories as columns, questions worth points in each, and an optional
final question. The screens are in Norwegian, so write quizzes in Norwegian unless asked otherwise.

- `title` (required) and `slug` (optional: lowercase letters, digits and dashes; made from the title when left
  out). Saving a quiz whose slug already exists replaces that quiz.
- `categories` (1 to {MAX_CATEGORIES}), each with a `name` and `questions` (1 to {MAX_QUESTIONS}). About 6
  categories of 5 questions (100, 200, 300, 400, 500) reads well on a TV; categories may differ in length.
- Each question needs `value` (a positive whole number of points), `question` and `answer` (up to 1000
  characters). In Jeopardy style the "question" is a clue read out by the host, and the answer is short.
- Music: `youtube` (only the 11-character video ID, never a link) or `audio` (a file from list_media), with
  optional `start` and `end` in seconds. `end` must come after `start`.
- Pictures: `image` (shown with the question) and `answer_image` (shown with the answer), files from list_media.
  To use a picture or an audio file from the internet, add it first with add_media_from_url, then use the file
  name it returns. For music, a YouTube video ID needs no download.
- `final` (optional): `category`, `question`, `answer`, and optionally `image` and `answer_image`.
- `players` (optional, up to {MAX_PLAYERS} unique names): only suggests names on the new-game screen.
- The checks are strict: numbers must be JSON numbers (100, not "100"), unknown fields are refused, and text
  can't be empty. A refused quiz changes nothing and every problem is listed at once.
"""

EXAMPLE = {
    "title": "Fredagskviss",
    "categories": [
        {"name": "Geografi", "questions": [
            {"value": 100, "question": "Dette er hovedstaden i Norge.", "answer": "Oslo"},
            {"value": 200, "question": "Denne elven er Norges lengste.", "answer": "Glomma"},
        ]},
        {"name": "Musikk", "questions": [
            {"value": 100, "question": "Hvilket band er dette?", "answer": "a-ha", "youtube": "djV11Xbc914",
             "start": 0, "end": 20},
        ]},
    ],
    "final": {"category": "Norsk historie", "question": "I dette året ble unionen med Sverige oppløst.",
              "answer": "1905"},
}

INSTRUCTIONS = ("Kviss is a Jeopardy-style quiz for game night. These tools manage its library of quizzes. "
                "Call get_quiz_format before writing a quiz, list_media before using audio or pictures, and "
                "get_quiz before changing a stored quiz; pass its updated_at to save_quiz so another edit made "
                "meanwhile isn't overwritten. Use validate_quiz to check a draft without saving it. Pictures and "
                "audio files are added with add_media_from_url and then named in the quiz.")


def _quiz_schema():
    """The input schema for a quiz argument: Quiz's JSON Schema, with its definitions moved up to the tool's
    schema so its $refs still resolve from the root."""
    schema = Quiz.model_json_schema()
    defs = schema.pop("$defs", {})
    return {"$ref": "#/$defs/Quiz"}, {**defs, "Quiz": schema}


def _tools():
    quiz_ref, defs = _quiz_schema()
    slug = {"type": "string", "description": "The quiz's slug, as list_quizzes gives it."}
    read_only = {"readOnlyHint": True, "openWorldHint": False}
    return [
        {"name": "list_quizzes", "title": "List quizzes",
         "description": "The quizzes in the library: slug, title, size, music and pictures, times played.",
         "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
         "annotations": read_only},
        {"name": "get_quiz", "title": "Read a quiz",
         "description": "One quiz in full, in the same format save_quiz takes, plus its updated_at.",
         "inputSchema": {"type": "object", "properties": {"slug": slug}, "required": ["slug"],
                         "additionalProperties": False},
         "annotations": read_only},
        {"name": "get_quiz_format", "title": "Quiz format",
         "description": "How a quiz is written: the rules, the JSON Schema and an example. Read it before "
                        "writing a quiz.",
         "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
         "annotations": read_only},
        {"name": "list_media", "title": "List media files",
         "description": "The audio files and pictures on the server, as the names a quiz's audio, image and "
                        "answer_image fields use, with their size and the quizzes that use them.",
         "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
         "annotations": read_only},
        {"name": "validate_quiz", "title": "Check a quiz",
         "description": "Check a quiz exactly as save_quiz would, without saving it. Lists every problem.",
         "inputSchema": {"type": "object", "properties": {"quiz": quiz_ref}, "required": ["quiz"],
                         "additionalProperties": False, "$defs": defs},
         "annotations": read_only},
        {"name": "save_quiz", "title": "Save a quiz",
         "description": "Add a quiz, or replace the stored quiz with the same slug. Games already played keep "
                        "their own copy. A refused quiz changes nothing and lists every problem.",
         "inputSchema": {"type": "object", "properties": {
             "quiz": quiz_ref,
             "expected_updated_at": {
                 "type": "string",
                 "description": "When replacing: the updated_at from get_quiz. The save is refused if the quiz "
                                "was changed since, so nobody's edit is lost."},
             "create_only": {
                 "type": "boolean",
                 "description": "true: refuse to save if a quiz with this slug already exists."},
         }, "required": ["quiz"], "additionalProperties": False, "$defs": defs},
         "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True,
                         "openWorldHint": False}},
        {"name": "add_media_from_url", "title": "Add a picture or audio file",
         "description": "Download a picture (JPEG, PNG, WebP, GIF, up to 20 MB) or an audio file (MP3, M4A/AAC, "
                        "WAV, up to 25 MB) from a public https:// URL into kviss's media folder. Returns the file "
                        "name to use in a question's image, answer_image or audio field. Give the URL of the file "
                        "itself, not of a web page showing it. Pictures are stored without metadata. For music, "
                        "prefer a YouTube video ID in the question's youtube field.",
         "inputSchema": {"type": "object", "properties": {
             "url": {"type": "string", "description": "https:// URL of the picture or audio file."},
             "name": {"type": "string", "description": "Optional file name to store it under, e.g. "
                                                       "'eiffeltarnet'. The extension follows the contents."},
         }, "required": ["url"], "additionalProperties": False},
         "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True,
                         "openWorldHint": True}},
        {"name": "delete_media", "title": "Delete a media file",
         "description": "Delete an audio file or picture from the media folder. A file a stored quiz or a game in "
                        "progress uses can't be deleted: remove it from those quizzes first.",
         "inputSchema": {"type": "object", "properties": {
             "name": {"type": "string", "description": "The file's name, as list_media gives it."},
         }, "required": ["name"], "additionalProperties": False},
         "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True,
                         "openWorldHint": False}},
        {"name": "delete_quiz", "title": "Delete a quiz",
         "description": "Delete a quiz from the library. Games already played keep their own copy, but the "
                        "quiz itself can't be restored.",
         "inputSchema": {"type": "object", "properties": {"slug": slug}, "required": ["slug"],
                         "additionalProperties": False},
         "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True,
                         "openWorldHint": False}},
    ]


class ToolError(Exception):
    """A tool call that can't be done; the message goes back to the model, which can correct the call."""


@dataclass
class MediaLibrary:
    """The media folder, through the same functions the media page uses (kviss/web/media.py):
    files() lists them, save(stream, filename) stores one like an upload (audio.save_upload) and returns
    (name, format, reused), delete(name) deletes an unused one or raises LookupError or MediaInUse."""
    folder: Path
    files: Callable
    save: Callable
    delete: Callable
    user_agent: str = "kviss"


class QuizTools:
    """The quiz library and the media folder as MCP tools. `store` is kviss.store.Store; `check`, `export` and
    `summarize` are kviss.quizzes.validate_quiz and kviss.web.api's downloadable and summary, so the tools follow the same rules
    as the API and the pages."""

    WRITES = frozenset({"save_quiz", "delete_quiz", "add_media_from_url", "delete_media"})

    def __init__(self, store, media, check, export, summarize):
        self.store, self.media = store, media
        self.check, self.export, self.summarize = check, export, summarize
        self.definitions = _tools()
        self.schemas = {tool["name"]: tool["inputSchema"] for tool in self.definitions}
        self.names = set(self.schemas)

    def call(self, name, args):
        return getattr(self, name)(**args)

    def _slug(self, slug):
        if not isinstance(slug, str) or not slug:
            raise ToolError("'slug' must be a quiz's slug, as list_quizzes gives it")
        return slug

    def list_quizzes(self):
        return {"quizzes": [self.summarize(q) for q in self.store.quizzes()]}

    def get_quiz(self, slug):
        q = self.store.quiz(self._slug(slug))
        if q is None:
            raise ToolError(f"no quiz {slug!r}; list_quizzes lists them")
        return {"quiz": self.export(q), "updated_at": q["updated_at"], "plays": q["plays"]}

    def get_quiz_format(self):
        quiz_ref, defs = _quiz_schema()
        return {"guide": FORMAT_GUIDE, "schema": {**quiz_ref, "$defs": defs}, "example": EXAMPLE}

    def list_media(self):
        return {"files": [{"name": f["name"], "kind": "picture" if f["kind"] == "image" else "audio",
                           "size": f["size"], "quizzes": [q["slug"] for q in f["quizzes"]],
                           "in_game_in_progress": f["in_play"]} for f in self.media.files()]}

    def add_media_from_url(self, url, name=None):
        if name is not None and not isinstance(name, str):
            raise ToolError("'name' must be text")
        try:
            with download.open_url(url, self.media.user_agent) as d:
                stored, fmt, reused = self.media.save(d, name or d.filename)
        except (download.DownloadError, MediaError) as e:
            raise ToolError(f"The file was not added: {e}") from e
        return {"file": stored, "format": fmt.label, "already_there": reused}

    def delete_media(self, name):
        if not isinstance(name, str) or not name:
            raise ToolError("'name' must be a file name, as list_media gives it")
        try:
            self.media.delete(name)
        except LookupError:
            raise ToolError(f"no media file {name!r}; list_media lists them") from None
        except MediaInUse as e:
            users = ", ".join(q["slug"] for q in e.file["quizzes"]) or "a game in progress"
            raise ToolError(f"{name!r} is in use ({users}) and can't be deleted") from None
        return {"deleted": name}

    def validate_quiz(self, quiz):
        try:
            clean = self.check(quiz, self.media.folder)
        except ConfigError as e:
            return {"valid": False, "problems": e.problems}
        return {"valid": True, "slug": clean["slug"], "replaces": self.store.quiz(clean["slug"]) is not None}

    def save_quiz(self, quiz, expected_updated_at=None, create_only=False):
        if expected_updated_at is not None and not isinstance(expected_updated_at, str):
            raise ToolError("'expected_updated_at' must be the updated_at text from get_quiz")
        if not isinstance(create_only, bool):
            raise ToolError("'create_only' must be true or false")
        try:
            clean = self.check(quiz, self.media.folder)
        except ConfigError as e:
            raise ToolError("The quiz was not saved:\n" + "\n".join(f"- {p}" for p in e.problems)) from e
        try:
            created = self.store.save_quiz(clean, expected_updated_at=expected_updated_at, create_only=create_only)
        except LookupError as e:
            raise ToolError(f"The quiz was not saved: {e}") from e
        return {**self.summarize(self.store.quiz(clean["slug"])), "created": created}

    def delete_quiz(self, slug):
        if not self.store.delete_quiz(self._slug(slug)):
            raise ToolError(f"no quiz {slug!r}; list_quizzes lists them")
        return {"deleted": slug}


# --- JSON-RPC -------------------------------------------------------------------------------------------------

PARSE_ERROR, INVALID_REQUEST, METHOD_NOT_FOUND, INVALID_PARAMS = -32700, -32600, -32601, -32602


def _error(id_, code, message):
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def _result(id_, result):
    return {"jsonrpc": "2.0", "id": id_, "result": result}


class Server:
    """Answers the JSON-RPC messages POSTed to /mcp. handle() returns (HTTP status, JSON body or None)."""

    def __init__(self, tools, version="dev", log=None):
        self.tools, self.version, self.log = tools, version, log

    def handle(self, body, claims):
        try:
            message = json.loads(body)
        except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
            return 400, _error(None, PARSE_ERROR, "the body is not JSON")
        if isinstance(message, list):
            return 400, _error(None, INVALID_REQUEST, "batches are not supported: send one message at a time")
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return 400, _error(None, INVALID_REQUEST, "not a JSON-RPC 2.0 message")
        if "method" not in message:
            return 202, None  # a response to a request kviss never sends: nothing to do
        id_, method, params = message.get("id"), message["method"], message.get("params") or {}
        if "id" not in message:
            return 202, None  # a notification (notifications/initialized, cancelled): no answer
        if not isinstance(id_, (str, int)) or isinstance(id_, bool):
            return 400, _error(None, INVALID_REQUEST, "'id' must be a string or a number")
        if not isinstance(method, str) or not isinstance(params, dict):
            return 400, _error(id_, INVALID_REQUEST, "'method' must be text and 'params' an object")
        if method == "initialize":
            return 200, _result(id_, self.initialize(params))
        if method == "ping":
            return 200, _result(id_, {})
        if method == "tools/list":
            return 200, _result(id_, {"tools": self.tools.definitions})
        if method == "tools/call":
            return 200, self.call_tool(id_, params, claims)
        return 200, _error(id_, METHOD_NOT_FOUND, f"unknown method {method!r}")

    def initialize(self, params):
        asked = params.get("protocolVersion")
        return {
            "protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "kviss", "title": "Kviss", "version": self.version},
            "instructions": INSTRUCTIONS,
        }

    def call_tool(self, id_, params, claims):
        name, args = params.get("name"), params.get("arguments") or {}
        if name not in self.tools.names:
            return _error(id_, INVALID_PARAMS, f"unknown tool {name!r}")
        if not isinstance(args, dict):
            return _error(id_, INVALID_PARAMS, "'arguments' must be an object")
        schema = self.tools.schemas[name]
        unknown = sorted(set(args) - set(schema["properties"]))
        missing = sorted(set(schema.get("required", ())) - set(args))
        if unknown or missing:
            return _error(id_, INVALID_PARAMS, f"{name}: unknown arguments {unknown}, missing {missing}")
        try:
            data = self.tools.call(name, args)
        except ToolError as e:
            return _result(id_, {"isError": True, "content": [{"type": "text", "text": str(e)}]})
        if self.log and name in self.tools.WRITES:
            what = data.get("slug") or data.get("deleted") or data.get("file")
            if name == "add_media_from_url":
                what = f"{what} from {args['url']}"
            self.log.info("MCP %s %r by %s (client %s)", name, what,
                          claims.get("sub"), claims.get("client_id") or claims.get("azp"))
        return _result(id_, {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
                             "structuredContent": data})
