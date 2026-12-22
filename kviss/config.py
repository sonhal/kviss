"""Settings read from the environment, and where the app's files are."""

import os
import subprocess
from pathlib import Path

from .store import CODE_ALPHABET

BASE_DIR = Path(__file__).resolve().parent.parent  # the checkout (or /app in the image): templates/, static/, quiz.json

JOIN_KEY_MIN = 6


def env_path(name, default):
    return Path(os.environ.get(name) or default)


def app_version():
    """The version shown in the footer: KVISS_VERSION (the Docker image sets it to the release tag), else
    `git describe` for a git checkout (the systemd deploy), else None."""
    if version := os.environ.get("KVISS_VERSION"):
        return version
    try:
        out = subprocess.run(["git", "describe", "--tags", "--always", "--dirty"], cwd=BASE_DIR,
                             capture_output=True, text=True, timeout=5, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def default_db():
    return env_path("KVISS_DB", BASE_DIR / "kviss.db")


def default_media():
    return env_path("KVISS_MEDIA", BASE_DIR / "media")


def default_media_max_mb():
    """KVISS_MEDIA_MAX_MB: how many MB of audio files uploads may fill the media folder with. None: no limit.
    A bad value stops the app from starting (gunicorn: "Worker failed to boot") rather than quietly allowing
    any amount; ValueError, not SystemExit, which gunicorn would answer by restarting the worker forever."""
    value = os.environ.get("KVISS_MEDIA_MAX_MB", "").strip()
    if not value:
        return None
    if not value.isdigit() or int(value) < 1:
        raise ValueError(f"KVISS_MEDIA_MAX_MB must be a whole number of megabytes, got {value!r}")
    return int(value)


def check_join_key(value):
    """KVISS_JOIN_KEY: a secret the players' links start with, /spill/<key>-<code>, so a proxy in front can let
    only those through without a login (docs/deploy.md). Empty: the links are /spill/<code>. Letters and digits
    from the game codes' alphabet only, so it can be typed off the TV and can't change what a proxy rule
    matches; a bad value stops the app from starting, like KVISS_MEDIA_MAX_MB."""
    value = value.strip().upper()
    if value and (len(value) < JOIN_KEY_MIN or set(value) - set(CODE_ALPHABET)):
        raise ValueError(f"KVISS_JOIN_KEY must be at least {JOIN_KEY_MIN} characters from {CODE_ALPHABET}"
                         " (no I, O, 0 or 1)")
    return value
