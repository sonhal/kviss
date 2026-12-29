# Security notes

- Gunicorn only listens on `127.0.0.1`. Caddy is the only thing exposed to the internet, and it terminates TLS.
  Without HTTPS, the Basic Auth password would travel in plain text.
- POSTs whose `Origin` header points at a different site are rejected, which blocks cross-site form
  attacks (CSRF) from other pages open in the same browser.
- Use `KVISS_AUTH=password` or `oidc` ([login.md](login.md)) to keep host controls and answers private. The invitation at `/spill/<code>`, its
  status and buzzer endpoints and the static files the player page loads are accessible without that password.
  Anyone with the link can register while the lobby is open. A random HttpOnly cookie, kept for 30
  days, identifies the player for status and buzz requests. Keep the invitation within the group. The code in the link is the game's code:
  four characters from a 32-letter alphabet, about a million possibilities. That is short enough to read off the
  TV, but a script could guess it, so it only protects registration while the lobby is open (usually a few
  minutes, and every name that joins shows on the TV). After the lobby closes, only a registered device's cookie
  can buzz or answer. The cookie only holds a random secret; the game keeps its SHA-256 hash.
  **Ny enhet** on the admin page (host password) makes a one-time link that moves a player to a new device: a
  random 128-bit secret in the path, of which the game keeps only the hash, that works once, for 10 minutes, for
  that one player, and replaces the player's earlier link. Opening it only shows a button, so a chat app's link
  preview can't use it up; the button gives the device a new cookie and the player's old device is let go. The
  link is in the proxy's access log if it keeps one, but is useless once used or out of time. The invitation
  stops working when the game is ended early. Without a password anyone can open
  the host pages too.
- **Join key** (`KVISS_JOIN_KEY`, for a site behind a login proxy such as Authelia). The players' links become
  `/spill/<key>-<code>` (also accepted without the hyphen and in any letter case), and a link without the right key
  matches no page at all. The point is the proxy: it lets only paths starting with `/spill/<key>` (and the six player
  static files) past its login, so scanners and anyone without the link never reach the app; they get the login page
  ([deploy.md](deploy.md#behind-authelia-players-join-by-link)). The key keeps strangers out, not guests: it is
  printed in every QR code and link, ends up in phones' browser history and in the proxy's access log if it keeps
  one, and works until you change it. Player pages send `Referrer-Policy: same-origin`, so the key isn't passed to
  another site in the `Referer` header. Only letters and digits from the game codes' alphabet are accepted (at least
  6), so the key can't change what the proxy rule matches; the app won't start with any other value. To change it,
  set the new key in both places and restart kviss and Caddy between games: the old links stop working, and so
  do the cookies of players who joined with them.
- **Login with OpenID Connect** ([login.md](login.md), only with `KVISS_AUTH=oidc`). Kviss guards every page but the
  players' ones itself; a test goes through all routes to check it. The sign-in is the authorization code flow with
  PKCE. `state`, `nonce` and the PKCE secret are in a short-lived cookie, so an answer only works in the browser that
  asked. The ID token must be signed with a key the provider publishes (asymmetric algorithms only), and have the
  right issuer, audience and nonce. The client secret is only sent to the addresses in the provider's discovery
  document, over https and without following redirects. The page to return to must be on kviss itself.
  A login is a random 256-bit secret in a `__Host-` cookie (`Secure`, `HttpOnly`, `SameSite=Lax`), so another site on
  the same domain can neither read nor replace it. The database keeps its SHA-256 hash, and logging out deletes it.
  Users are known by issuer and `sub`, never by name. Kviss stores the name but not the e-mail address, and none of
  the provider's tokens. A login lasts 7 days, also for somebody the provider has removed since.
  `Remote-User` and similar proxy headers are never trusted. Kviss doesn't start
  without `KVISS_AUTH`, with half a setup, or with `none` next to a password or an OIDC login, so a mistake can't
  leave it open.
- **The MCP endpoint for Claude** (`/mcp`, off unless `KVISS_OIDC_ISSUER` and `KVISS_MCP_URL` are set) doesn't
  use the host password. It accepts only signed JWT access tokens (`typ: at+jwt`) from the configured
  authorization server: the signature must match a key the server publishes (fetched from its metadata;
  asymmetric algorithms only, never `none` or HMAC), and the issuer, the audience (this endpoint's URL) and the
  expiry must match. An unknown key id fetches the keys again at most once a minute, so forged tokens can't make
  kviss hammer the server. A token opens only the quiz tools, never the rest of the app, and the password
  doesn't open `/mcp`. Who may get a token is decided by the authorization server. Saves go through the same
  checks as uploads, and saves and deletes are logged with the token's user. See [claude.md](claude.md).
- **Downloads for Claude** (`add_media_from_url`, `kviss/download.py`) are the one place kviss's server fetches a URL
  chosen from outside, so they are kept away from the server's own network (SSRF): `https` on port 443 only, no
  credentials in the URL, every address of the host must be public (`ipaddress.is_global`, IPv4-mapped IPv6
  addresses unwrapped first), the connection is pinned to the checked address with TLS verified for the host
  name (no DNS rebinding), redirects are followed by hand and checked again (at most 3), and there are read
  timeouts and a deadline. Environment proxy settings are not used. What is stored goes through the upload path
  (`save_upload`: size limits and `KVISS_MEDIA_MAX_MB`, then audio sniffing or Pillow re-encoding).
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
- Background music: only the ID of a playlist or video (`A-Z a-z 0-9 _ -`) is kept from the link the host pastes, so it can't point
  the player at anything else. `/rom/<code>/musikk` shows the game in a frame on the same origin. If your proxy sends
  `X-Frame-Options: DENY` or a CSP with `frame-ancestors 'none'`, that page falls back to the board without music; use `SAMEORIGIN` or `'self'`.
- **The map of location questions** comes from an outside server (OpenStreetMap, unless `KVISS_MAP_TILES` says otherwise).
  That server sees the IP address of every device that shows the map, which part of the map it looks at, and the address of
  your kviss (`Referer`, which OpenStreetMap requires), but only the site: never the page, so not the join key. A
  player's pin is only sent to kviss. The right place, the answer and the others' pins are not sent to a player's device (only the area its map starts with), or put
  in the TV's page, before the question is over; the TV only shows who has missed. A token in `KVISS_MAP_TILES` is visible to everyone who gets the map.
- A `youtube` value must be exactly an 11-character ID (`A-Z a-z 0-9 _ -`), so the quiz file can't point the
  player at anything else. `/files/games/<code>/` serves only the audio files and pictures that game's quiz names, from
  inside the `media/` folder, and is behind the same password as everything else, so the players' phones can't load
  them (the final's pictures are never sent to the phones at all). The builder's **▶ Test** uses `/files/audio/`, which
  serves any audio file (`.mp3`, `.m4a`, `.aac`, `.wav`) in `media/`, so a clip can be heard before the quiz is
  saved, and its picture previews use `/files/images/`, which serves any picture (`.jpg`, `.jpeg`, `.png`, `.webp`,
  `.gif`). Both are behind the password too, refuse other file types, and can't reach outside the folder.
- Every response has `X-Content-Type-Options: nosniff`, so a browser uses the type the server sends (taken from the
  extension, which an upload sets from the file's contents) and never guesses another one from the bytes. SVG is
  never accepted as a picture: an SVG opened on its own is a page on kviss's origin that can run scripts.
- **Audio uploads** (`POST /api/media/lyd`, the builder's **📁 Last opp lydfil**) need the password and pass the same-origin
  check. The mixed uploader at `POST /api/media` and the fallback form at `POST /media` use the same checks.
  Audio files can be up to 25 MB. The server checks the size again while copying the file. The file's type is decided from its contents (`audio.py`: MP3 and ADTS frame headers, the RIFF/WAVE
  header, the MP4 box tree with an AAC sound track), never from its name or the browser's `Content-Type`, so the
  media folder only gets audio, stored with the extension that matches. The stored name is made from the uploaded
  name by the same rules as quiz slugs (`a-z 0-9 -` only), so it can't contain a path. An upload never overwrites a
  file: the name is claimed with `O_EXCL` before the file is moved in from a temporary file in the same folder, and a
  refused upload leaves nothing behind. There is no quota unless `KVISS_MEDIA_MAX_MB` is set: without it, anyone
  with the password can fill the disk 25 MB at a time. Werkzeug buffers uploads over 500 kB in a temporary file (in
  `/tmp`, which is memory in the Docker setup).
- **Picture uploads** (`POST /api/media/bilde`, the builder's **📁 Last opp bilde**, and pictures on **Mediefiler**) follow
  the same rules, up to 20 MB, and are then **decoded and written anew** with Pillow (`images.py`) instead of being
  stored as they came:
  - Only Pillow's JPEG, PNG, WebP and GIF decoders are tried (`Image.open(formats=…)`). Pillow can read dozens of
    formats; each decoder is code that parses untrusted bytes, so the rest are never reached.
  - The size in pixels is read from the header and anything over 60 megapixels is refused **before** it is decoded,
    so a small file that unpacks to gigabytes ("decompression bomb") can't exhaust memory. Pillow's own
    `DecompressionBombError` is a second guard. JPEGs are decoded at a reduced scale where Pillow can
    (`draft`), which also saves memory.
  - What is stored is a new JPEG or PNG made from the pixels only: no EXIF (camera model, time, **GPS position**),
    XMP or comments, so a photo taken at home doesn't tell the people at the party where home is. The EXIF
    orientation is applied first. Only an RGB colour profile is kept.
  - Pictures copied into `media/` by hand are served as they are, with their metadata, since nothing converts them.
  - Pillow is a C library and has had security fixes for its decoders; keep it updated (`pip install -r
    requirements.txt`, or rebuild the Docker image) like the rest of the dependencies.
- **Renaming and deleting media files** (`/media`) is behind the password and the same-origin check. The posted
  name must be one of the files the page lists (audio files and pictures in `media/`, no hidden files), so a hand-made request
  can't reach another file or outside the folder. A new name is cleaned to `a-z 0-9 -`, keeps the folder and
  extension, and is claimed with `O_EXCL`, so it never replaces another file. A file a stored quiz or a game in
  progress uses can't be deleted, and a game in progress's files can't be renamed; these checks and the change run
  under the same lock as starting a game. Finished and ended games can be opened again, and play without sound
  for a file that was renamed or deleted since.
- The container runs as an unprivileged user (UID 1000). `compose.yaml` makes its root filesystem read-only (only
  `/data` and an in-memory `/tmp` can be written), drops every Linux capability and sets `no-new-privileges`.
- The app deliberately runs a **single** gunicorn worker. Each game that has been opened is also held in memory in
  that one process, along with the question the TV shows for the host view, so do not raise `--workers`.
