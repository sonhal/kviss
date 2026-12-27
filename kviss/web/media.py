"""The audio files and pictures in the media folder: the builder's previews, pickers and uploads, and the media page
(/mediefiler).

/mediefiler lists the files with the quizzes that use them, and uploads, renames and deletes them. A file a game in
progress uses can't be renamed or deleted (the game has its own copy of the quiz), and one a stored quiz uses can't
be deleted; renaming it updates those quizzes. kviss.lock keeps a game from starting halfway through.
"""

import os
import shutil
from datetime import UTC, datetime
from pathlib import Path

from flask import Blueprint, abort, jsonify, redirect, render_template, request, send_from_directory, url_for
from werkzeug.exceptions import RequestEntityTooLarge

import audio
import images
from audio import (
    MAX_AUDIO_MB,
    MAX_AUDIO_UPLOAD,
    AudioError,
    FileTooLarge,
    MediaError,
    MediaInUse,
    save_upload,
    size_text,
)
from images import MAX_IMAGE_MB, MAX_IMAGE_UPLOAD
from schemas import AUDIO_TYPES, IMAGE_TYPES

from ..quizzes import quiz_media
from .common import kviss, settings, store

bp = Blueprint("media", __name__)


@bp.get("/lag/lyd/<path:name>")
def preview_audio(name):
    """Any audio file in the media folder, so the builder can test a clip before the quiz is saved.
    /media/ only serves the files of the game in its URL. send_from_directory refuses paths outside the folder."""
    if Path(name).suffix.lower() not in AUDIO_TYPES:
        abort(404)
    return send_from_directory(kviss().media_dir, name)


@bp.get("/lag/bilde/<path:name>")
def preview_image(name):
    """Any picture in the media folder, for the builder's preview (see preview_audio)."""
    if Path(name).suffix.lower() not in IMAGE_TYPES:
        abort(404)
    return send_from_directory(kviss().media_dir, name)


def prepare_any(path):
    """For the media page, which takes both: audio as it is, anything else as a picture."""
    try:
        return audio.sniff(path)
    except AudioError:
        if path.stat().st_size > MAX_IMAGE_UPLOAD:
            raise FileTooLarge(MAX_IMAGE_UPLOAD) from None
        try:
            return images.prepare(path)
        except images.ImageError:
            raise MediaError("Filen er verken en lydfil eller et bilde kviss kan bruke. Bruk MP3, M4A/MP4 (AAC), "
                             "AAC eller WAV, eller JPEG, PNG, WebP eller GIF.") from None


def upload_json(max_size, choose, **options):
    """One file (form field "file"), saved in the media folder with save_upload(**options).

    201 {"file": the name for the quiz, "format", "reused": false}, or 200 with reused true when the same file
    is already there. 400/413 {"error": message for the user}. Only these routes accept bodies over 1 MB;
    what a file is, is decided from its contents (audio.py, images.py).
    """
    request.max_content_length = max_size + 64 * 1024  # room for the multipart headers
    try:
        upload = request.files.get("file")
    except RequestEntityTooLarge:
        return jsonify(error=str(FileTooLarge(max_size))), 413
    if upload is None or not upload.filename:
        return jsonify(error=choose), 400
    try:
        name, fmt, reused = save_upload(upload.stream, upload.filename, kviss().media_dir, max_size, settings().media_max,
                                        **options)
    except MediaError as e:
        return jsonify(error=str(e)), 413 if isinstance(e, FileTooLarge) else 400
    return jsonify(file=name, format=fmt.label, reused=reused), 200 if reused else 201


@bp.post("/lag/lyd")
def upload_audio():
    """An audio file from the builder's upload button, for a question's "audio" field (see upload_json)."""
    return upload_json(MAX_AUDIO_UPLOAD, "Velg en lydfil.")


@bp.post("/lag/bilde")
def upload_image():
    """A picture from the builder, for an "image" or "answer_image" field: converted by images.prepare
    (turned upright, scaled down, metadata such as GPS positions removed) before it is stored."""
    return upload_json(MAX_IMAGE_UPLOAD, "Velg et bilde.", prepare=images.prepare, fallback="bilde")


@bp.post("/mediefiler/fil")
def upload_media():
    """One file from the media page's script, audio or a picture."""
    return upload_json(MAX_AUDIO_UPLOAD, "Velg en fil.", prepare=prepare_any, fallback="fil")


# --- the audio files and pictures in the media folder -------------------------
# /mediefiler lists them with the quizzes that use them, and uploads, renames and deletes them. A file the
# game in progress uses can't be renamed or deleted (the game has its own copy of the quiz), and one a
# stored quiz uses can't be deleted; renaming it updates those quizzes. kviss().lock keeps a game from
# starting halfway through.


def media_files():
    """Every audio file and picture, with its size, date and what uses it, and the totals for the page."""
    used_by = {}
    for q in store().quizzes():
        for name in quiz_media(q):
            used_by.setdefault(name, []).append(q)
    in_play = kviss().ongoing_media()
    files = []
    for name in audio.media_files(kviss().media_dir):
        stat = (kviss().media_dir / name).stat()
        kind = "image" if Path(name).suffix.lower() in IMAGE_TYPES else "audio"
        files.append({"name": name, "stem": Path(name).stem, "size": stat.st_size, "kind": kind,
                      "modified": datetime.fromtimestamp(stat.st_mtime, UTC).isoformat(),
                      "quizzes": used_by.get(name, []), "in_play": name in in_play})
    for f in files:
        f["unused"] = not f["quizzes"] and not f["in_play"]
    total = sum(f["size"] for f in files)
    try:
        free = shutil.disk_usage(kviss().media_dir if kviss().media_dir.is_dir() else kviss().media_dir.parent).free
    except OSError:
        free = None
    return files, {"total": total, "free": free, "max": settings().media_max}


def media_page(status=200, **ctx):
    files, usage = media_files()
    return render_template("media.html", files=files, usage=usage, audio_max_mb=MAX_AUDIO_MB,
                           image_max_mb=MAX_IMAGE_MB,
                           size_text=size_text, **ctx), status


def media_file(files, name):
    """The listed file with this name, or None: only names from the listing are acted on, so a hand-made
    request can't point outside the folder or at another kind of file."""
    return next((f for f in files if f["name"] == name), None)


def file_list(kind):
    """[{"name", "size", "modified", "quizzes": [titles of the stored quizzes that use it]}], by name."""
    files, _ = media_files()
    return jsonify(sorted(({"name": f["name"], "size": f["size"], "modified": f["modified"],
                            "quizzes": [q["title"] for q in f["quizzes"]]} for f in files if f["kind"] == kind),
                          key=lambda f: f["name"].casefold()))


@bp.get("/api/media/lyd")
def list_audio():
    """The audio files in the media folder, for the builder's file picker."""
    return file_list("audio")


@bp.get("/api/media/bilde")
def list_images():
    """The pictures in the media folder, for the builder's picture fields."""
    return file_list("image")


@bp.get("/lydfiler")
def old_media_list():
    return redirect(url_for("media.media_list"), 301)  # the page's name before it also had pictures


@bp.get("/mediefiler")
def media_list():
    return media_page()


@bp.post("/mediefiler")
def media_upload():
    """Upload without JavaScript: one or more files in one request (the page's script sends them one at
    a time to /mediefiler/fil instead, with progress)."""
    request.max_content_length = MAX_AUDIO_UPLOAD + 64 * 1024
    try:
        uploads = [f for f in request.files.getlist("files") if f.filename]
    except RequestEntityTooLarge:
        return media_page(413, error=f"Filene er for store til sammen (maks {MAX_AUDIO_MB} MB om gangen uten "
                                     "JavaScript). Last opp én og én.")
    if not uploads:
        return media_page(400, error="Velg minst én fil.")
    results = []
    for upload in uploads:
        try:
            name, fmt, reused = save_upload(upload.stream, upload.filename, kviss().media_dir, MAX_AUDIO_UPLOAD,
                                            settings().media_max, prepare=prepare_any, fallback="fil")
            results.append({"file": upload.filename, "name": name, "format": fmt.label, "reused": reused})
        except MediaError as e:
            results.append({"file": upload.filename, "error": str(e)})
    return media_page(400 if all("error" in r for r in results) else 200, results=results)


def save_media(stream, filename):
    """Store a file like an upload on the media page (audio, or a picture converted by images.prepare).
    Returns (name, format, reused), or raises MediaError. Used by Claude's add_media_from_url (kviss/mcp.py)."""
    return save_upload(stream, filename, kviss().media_dir, MAX_AUDIO_UPLOAD, settings().media_max,
                       prepare=prepare_any, fallback="fil")


def delete_media(name):
    """Delete a listed file no stored quiz or game in progress uses. Returns the file's entry, or raises
    LookupError (no such file) or MediaInUse. Used by the media page and by Claude (kviss/mcp.py)."""
    with kviss().lock:
        files, _ = media_files()
        f = media_file(files, name)
        if f is None:
            raise LookupError(name)
        if not f["unused"]:
            raise MediaInUse(f)
        (kviss().media_dir / f["name"]).unlink(missing_ok=True)
    return f


@bp.post("/mediefiler/slett")
def media_delete():
    try:
        f = delete_media(request.form.get("name", ""))
    except LookupError:
        return media_page(404, error="Fant ikke den filen. Er den allerede slettet?")
    except MediaInUse as e:
        return media_page(409, error=f"«{e.file['name']}» er i bruk og kan ikke slettes.")
    return media_page(notice=f"Slettet «{f['name']}».")


@bp.post("/mediefiler/nytt-navn")
def media_rename():
    new_name = request.form.get("new_name", "")[:200]
    with kviss().lock:
        files, _ = media_files()
        f = media_file(files, request.form.get("name", ""))
        if f is None:
            return media_page(404, error="Fant ikke den filen. Er den slettet eller har fått nytt navn?")
        if f["in_play"]:
            return media_page(409, error=f"«{f['name']}» brukes i et spill som pågår, og kan ikke få nytt navn "
                                         "før spillet er ferdig eller avsluttet.")
        try:
            new = audio.rename(kviss().media_dir, f["name"], new_name)
        except MediaError as e:
            return media_page(400, error=str(e))
        if new == f["name"]:
            return media_page(notice=f"«{new}» har allerede det navnet.")
        try:
            changed = store().rename_media(f["name"], new)
        except Exception:
            os.replace(kviss().media_dir / new, kviss().media_dir / f["name"])  # keep file and quizzes in step
            raise
    updated = f" Oppdaterte {', '.join(changed)}." if changed else ""
    return media_page(notice=f"«{f['name']}» heter nå «{new}».{updated}")


@bp.post("/mediefiler/rydd")
def media_clean():
    """Delete the files no quiz uses. First post: the page asks, listing them. With confirm=yes: deletes
    the files it listed that are still unused (a file put to use in the meantime is kept)."""
    with kviss().lock:
        files, _ = media_files()
        unused = [f for f in files if f["unused"]]
        if request.form.get("confirm") != "yes":
            if not unused:
                return media_page(notice="Alle lydfilene er i bruk. Ingenting å rydde.")
            return media_page(clean=unused)
        chosen = set(request.form.getlist("names"))
        deleted = [f for f in unused if f["name"] in chosen]
        for f in deleted:
            (kviss().media_dir / f["name"]).unlink(missing_ok=True)
    if not deleted:
        return media_page(notice="Ingen filer ble slettet.")
    size = size_text(sum(f["size"] for f in deleted))
    return media_page(notice=f"Slettet {len(deleted)} {'fil' if len(deleted) == 1 else 'filer'} ({size}).")
