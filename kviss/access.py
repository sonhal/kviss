"""KVISS_AUTH: how hosts get in. It is always named, never guessed from the other settings, so a forgotten password
can't be taken for a choice to have none. Players are outside all of this: they only need their link."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from . import oidc
from .oauth import ConfigurationError

MODES = {
    "none": "anyone who can reach this server can host",
    "password": "hosts need KVISS_PASSWORD",
    "oidc": "hosts sign in at KVISS_OIDC_ISSUER",
}


@dataclass(frozen=True)
class Access:
    mode: str
    password: str = field(default="", repr=False)  # only in the mode password
    oidc: oidc.Config | None = None  # only in the mode oidc
    ignored: tuple[str, ...] = ()  # settings that are there but belong to another mode


def from_env(env: Mapping[str, str]) -> Access:
    """The settings for how hosts get in. Raises ConfigurationError, which stops kviss from starting."""
    mode = env.get("KVISS_AUTH", "").strip().lower()
    if mode not in MODES:
        problem = f"{mode!r} is not a mode" if mode else "not set"
        choices = "; ".join(f"{name} ({meaning})" for name, meaning in MODES.items())
        raise ConfigurationError(f"KVISS_AUTH: {problem}. Choose how hosts get in: {choices}. See docs/login.md")
    password = env.get("KVISS_PASSWORD", "")
    has_password = ("KVISS_PASSWORD",) if password.strip() else ()
    # Not KVISS_OIDC_ISSUER: Claude's connector uses it in every mode.
    has_login = tuple(name for name in oidc.LOGIN_SETTINGS if env.get(name, "").strip())
    if mode == "none":
        if unused := has_password + has_login:
            raise ConfigurationError(f"KVISS_AUTH=none leaves kviss open, but {', '.join(unused)} is set. Choose "
                                     "KVISS_AUTH=password or oidc, or remove it")
        return Access(mode)
    if mode == "password":
        if not has_password:
            raise ConfigurationError("KVISS_AUTH=password needs KVISS_PASSWORD")
        return Access(mode, password=password, ignored=has_login)
    return Access(mode, oidc=oidc.Config.from_env(env), ignored=has_password)
