"""Login with an OpenID Connect provider (kviss/oidc.py). Only registered when it is configured (docs/login.md);
otherwise kviss is open, or asks for the host password.

The browser gets a cookie with a random secret, and the database keeps its hash with the user and when it runs out.
Players never sign in: their pages are outside this login, as they are outside the password.
"""

import secrets
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from flask import Blueprint, current_app, g, jsonify, make_response, redirect, render_template, request, url_for

from ..oidc import CALLBACK_PATH, Attempt, Client, LoginFailed, NotAllowed, ProviderUnavailable
from .common import secret_hash, store

bp = Blueprint("auth", __name__)

ENDPOINTS = {"auth.login", "auth.callback", "auth.logout", "auth.logged_out"}  # reachable without being signed in

# Long enough for a TV or a phone that is used every week. It is also how long somebody keeps their access after the
# provider has removed them (docs/login.md).
SESSION = timedelta(days=7)
ATTEMPT_MAX_AGE = 15 * 60  # seconds to get through the provider's login page
MAX_NEXT = 1000  # characters: it is kept in a cookie


def setup(app, client: Client):
    app.config["KVISS_OIDC"] = client
    app.logger.setLevel("INFO")  # who signs in is logged
    app.register_blueprint(bp)


def client() -> Client:
    return current_app.config["KVISS_OIDC"]


def cookie_name(name):
    # __Host-: browsers only accept it from this very host over https, so another site on the same domain can't
    # plant a session of its own here.
    return f"__Host-{name}" if client().config.secure else name


def set_cookie(response, name, value, max_age):
    response.set_cookie(cookie_name(name), value, max_age=max_age, httponly=True, samesite="Lax", path="/",
                        secure=client().config.secure)


def drop_cookie(response, name):
    response.delete_cookie(cookie_name(name), httponly=True, samesite="Lax", path="/", secure=client().config.secure)


def session_hash():
    """The hash of the browser's session secret, or None without one."""
    secret = request.cookies.get(cookie_name("kviss_session"))
    return secret_hash(secret) if secret else None


def signed_in_user():
    """The users row of whoever is signed in, or None."""
    found = session_hash()
    # Only users of the provider in use: after a switch, the old provider's sessions are worth nothing.
    return store().session_user(found, client().config.issuer) if found else None


def local_page(target):
    """target if it is a page on this site, else the start page: a login link can't send anyone to another site."""
    if (not target or len(target) > MAX_NEXT or not target.startswith("/") or target.startswith("//")
            or "\\" in target or not target.isprintable()):
        return "/"
    return "/" if target.partition("?")[0] in ("/logg-inn", CALLBACK_PATH, "/logg-ut") else target


def page(kind, status, next_page="/"):
    g.game = None  # the address may name a game, which this page must not show to a stranger
    return make_response(render_template("login.html", kind=kind, next=local_page(next_page)), status)


def require_login():
    """None for a signed-in user (then in g.user), else the answer that asks for a login."""
    g.user = signed_in_user()
    if g.user is not None:
        return None
    if "text/html" not in request.headers.get("Accept", ""):  # a script on the page, or an API client
        message = "Du er logget ut. Logg inn i en ny fane, og prøv igjen."
        return make_response(jsonify(error=message, problems=[{"message": message}]), 401)
    if request.method == "GET":
        here = request.full_path if request.query_string else request.path
        if request.headers.get("Sec-Fetch-Dest") == "iframe":  # login pages refuse to be shown in a frame
            return page("expired", 401, here)
        return redirect(url_for("auth.login", next=local_page(here)))
    # What was posted is lost, so say so, and go back to the page it was posted from.
    came_from = urlsplit(request.referrer or "")
    back = came_from.path + (f"?{came_from.query}" if came_from.query else "")
    return page("expired", 401, back if came_from.netloc == request.host else "/")


@bp.after_request
def not_stored(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.get("/logg-inn")
def login():
    next_page = local_page(request.args.get("next"))
    if signed_in_user() is not None:
        return redirect(next_page)
    try:
        address, attempt = client().start(next_page)
    except ProviderUnavailable as e:
        current_app.logger.error("Login: %s", e)
        return page("unavailable", 503, next_page)
    response = redirect(address)
    set_cookie(response, "kviss_login", attempt.dump(), ATTEMPT_MAX_AGE)
    return response


def answer(attempt):
    """The page for the provider's answer, which the browser brought back in the address."""
    log = current_app.logger
    state = request.args.get("state", "")
    if attempt is None or not secrets.compare_digest(state.encode(), attempt.state.encode()):
        if signed_in_user() is not None:  # two tabs signed in at once, and the other was first
            return redirect("/")
        return page("failed", 400)
    if error := request.args.get("error"):
        log.warning("Login: the provider answered %r (%r)", error, request.args.get("error_description"))
        return page("denied" if error == "access_denied" else "failed", 403, attempt.next)
    # RFC 9207: a provider that names itself in the answer must be the one that was asked.
    issuer = request.args.get("iss")
    if issuer is not None and issuer.rstrip("/") != client().config.issuer.rstrip("/"):
        log.warning("Login: the answer came from another issuer, %r", issuer)
        return page("failed", 400, attempt.next)
    try:
        who = client().finish(request.args.get("code", ""), attempt)
    except NotAllowed as e:
        log.warning("Login: %s", e)
        return page("denied", 403, attempt.next)
    except LoginFailed as e:
        log.warning("Login: %s", e)
        return page("failed", 400, attempt.next)
    except ProviderUnavailable as e:
        log.error("Login: %s", e)
        return page("unavailable", 503, attempt.next)
    secret = secrets.token_urlsafe(32)
    store().sign_in(who, secret_hash(secret), datetime.now(UTC) + SESSION, replaces=session_hash())
    log.info("Login: user %r signed in", who.subject)
    response = redirect(local_page(attempt.next))
    set_cookie(response, "kviss_session", secret, int(SESSION.total_seconds()))
    return response


@bp.get(CALLBACK_PATH)
def callback():
    response = make_response(answer(Attempt.load(request.cookies.get(cookie_name("kviss_login"), ""))))
    drop_cookie(response, "kviss_login")  # an answer is used once
    return response


@bp.post("/logg-ut")
def logout():
    if found := session_hash():
        store().sign_out(found)
    response = redirect(url_for("auth.logged_out"))
    drop_cookie(response, "kviss_session")
    return response


@bp.get("/logg-ut")
def logged_out():
    """Not straight to the login: the provider usually still knows the browser and would sign it in again at once."""
    return page("logged_out", 200) if signed_in_user() is None else redirect("/")
