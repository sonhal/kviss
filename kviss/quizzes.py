"""Reading and checking quizzes, and the media files they name. The rules for quiz JSON live in schemas.py."""

import json
from pathlib import Path

from schemas import ConfigError, parse_quiz


def validate_quiz(data, media_dir):
    """Check a parsed quiz and return a cleaned copy. Raises ConfigError with readable messages.

    Audio files for music questions must already be in media_dir.
    """
    return parse_quiz(data, media_dir)


MEDIA_FIELDS = ("audio", "image", "answer_image")  # the fields that name a file in the media folder


def media_holders(quiz):
    """The questions and the final question: the parts of a quiz that can name media files."""
    yield from (q for c in quiz["categories"] for q in c["questions"])
    if quiz.get("final"):
        yield quiz["final"]


def quiz_media(quiz):
    """The names of the media files a quiz uses."""
    return {part[field] for part in media_holders(quiz) for field in MEDIA_FIELDS if part.get(field)}


def load_quiz(path, media_dir=None):
    """Read and validate a quiz file. Audio files are looked up in media_dir,
    by default the 'media' folder next to the quiz file."""
    path = Path(path)
    try:
        data = json.loads(path.read_bytes())
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ConfigError(f"{path}: invalid JSON: {e}") from e
    return validate_quiz(data, media_dir or path.parent / "media")
