# Security notes

- Gunicorn only listens on `127.0.0.1`. Caddy is the only thing exposed to the internet, and it terminates TLS.
  Without HTTPS, the Basic Auth password would travel in plain text.
- POSTs whose `Origin` header points at a different site are rejected, which blocks cross-site form
  attacks (CSRF) from other pages open in the same browser.
- Set `KVISS_PASSWORD` to keep host controls and answers private. The invitation at `/spill/<code>`, its
  status and buzzer endpoints and the static files the player page loads are accessible without that password.
  Anyone with the link can register while the lobby is open. A random HttpOnly cookie identifies the player
  for status and buzz requests. Keep the invitation within the group. The code in the link is the game's code:
  four characters from a 32-letter alphabet, about a million possibilities. That is short enough to read off the
  TV, but a script could guess it, so it only protects registration while the lobby is open (usually a few
  minutes, and every name that joins shows on the TV). After the lobby closes, only a registered device's cookie
  can buzz or answer. The invitation stops working when the game is ended early. Without a password anyone can open
  the host pages too.
- The quiz API, the upload page and the quiz builder need the host password. Request bodies over 1 MB are refused (`413`). Further
  protection of `/api/` (rate limits, IP allow-lists) belongs in the Caddy config in front of the app.
- All input is parsed by Pydantic models in `schemas.py` before the app uses it. An upload is checked in full
  before anything is written. Quiz JSON is checked strictly (no type coercion, no unknown fields, no
  `NaN`/`Infinity`, size limits). Every form post is checked too (player index, score change, verdict, redirect
  target); a value the pages never send gets a `400`.
- The database is only reached through parameterised SQL queries, so quiz text can't alter a query.
- All quiz text goes through Jinja's auto-escaping, so HTML in a question cannot inject scripts. The quiz builder
  only puts text into the page as text (`textContent` and input values, never `innerHTML`), and the stored quiz it
  edits is embedded with Jinja's `tojson`, which escapes `<`, `>` and `&` so a question can't end the script tag.
- Builder drafts are stored unencrypted in the browser's `localStorage`, outside the password. Anyone who can use
  that browser profile can read them, so on a shared computer, save or delete drafts when you're done.
- A `youtube` value must be exactly an 11-character ID (`A-Z a-z 0-9 _ -`), so the quiz file can't point the
  player at anything else. `/media/<code>/` serves only the audio files that game's quiz names, from inside the `media/`
  folder, and is behind the same password as everything else. The builder's **▶ Test** uses `/lag/lyd/`, which serves
  any audio file (`.mp3`, `.m4a`, `.aac`, `.wav`) in `media/`, so a clip can be heard before the quiz is saved. It is
  behind the password too, refuses other file types, and can't reach outside the folder.
- **Audio uploads** (`POST /lag/lyd`, the builder's **⤒ Last opp lydfil**) need the password and pass the same-origin
  check. It is the only route that accepts bodies over 1 MB, up to 25 MB, and it checks the size again while it
  copies the file. The file's type is decided from its contents (`audio.py`: MP3 and ADTS frame headers, the RIFF/WAVE
  header, the MP4 box tree with an AAC sound track), never from its name or the browser's `Content-Type`, so the
  media folder only gets audio, stored with the extension that matches. The stored name is made from the uploaded
  name by the same rules as quiz slugs (`a-z 0-9 -` only), so it can't contain a path. An upload never overwrites a
  file: the name is claimed with `O_EXCL` before the file is moved in from a temporary file in the same folder, and a
  refused upload leaves nothing behind. There is no quota unless `KVISS_MEDIA_MAX_MB` is set: without it, anyone
  with the password can fill the disk 25 MB at a time. Werkzeug buffers uploads over 500 kB in a temporary file (in
  `/tmp`, which is memory in the Docker setup).
- **Renaming and deleting audio files** (`/lydfiler`) is behind the password and the same-origin check. The posted
  name must be one of the files the page lists (audio files in `media/`, no hidden files), so a hand-made request
  can't reach another file or outside the folder. A new name is cleaned to `a-z 0-9 -`, keeps the folder and
  extension, and is claimed with `O_EXCL`, so it never replaces another file. A file a stored quiz or a game in
  progress uses can't be deleted, and a game in progress's files can't be renamed; these checks and the change run
  under the same lock as starting a game. Finished and ended games can be opened again, and play without sound
  for a file that was renamed or deleted since.
- The systemd unit runs as an unprivileged user with a read-only filesystem except for `/opt/kviss`.
- The app deliberately runs a **single** gunicorn worker. Each game that has been opened is also held in memory in
  that one process, along with the question the TV shows for the host view, so do not raise `--workers`.
