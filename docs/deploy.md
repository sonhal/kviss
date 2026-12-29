# Deploying kviss

kviss runs in production as a Docker container: [build it](#run-with-docker) from this repository, or
[pull a released image](#using-a-released-image). Put HTTPS in front ([Caddy](#https-with-caddy)) and set
`KVISS_AUTH` ([how hosts get in](login.md)); see [security.md](security.md).

The image is built in two stages: Node type-checks and bundles the browser code in `frontend/` (TypeScript, see
[ADR 0001](adr/0001-architecture-direction.md)), and only the bundle is copied into the Python image. The server
needs no Node, and nothing is built when the container starts.

## Run with Docker

The image holds the app only. Everything that changes lives in **`/data`** inside the container, so mount a
volume there:

- `/data/kviss.db` is the database, with `kviss.db-wal` / `kviss.db-shm` next to it while the app runs. Mount the
  **folder**, not just the `.db` file, because SQLite creates those extra files beside the database.
- `/data/media/` holds audio files and pictures for the questions, both those uploaded in the quiz builder and any
  you copy there yourself.

Settings are environment variables, listed under [Settings](#settings). `KVISS_DB` and `KVISS_MEDIA` are already
set to the paths above. On first start, an empty database imports `quiz.json` and `quiz-example.json`
from the image, as described in [quizzes.md](quizzes.md).

### With Docker Compose

```bash
echo "KVISS_AUTH=password" > .env                         # compose reads .env; it is in .gitignore
echo "KVISS_PASSWORD=$(openssl rand -base64 12)" >> .env
docker compose up -d --build                              # http://127.0.0.1:8000
docker compose logs -f
```

`compose.yaml` stores `/data` in a named volume, `kviss-data`, which survives `docker compose down`, rebuilds and
image updates. Only `docker compose down -v` deletes it. The port is published on `127.0.0.1` only; put
[Caddy](#https-with-caddy) in front for HTTPS. First check that nothing else listens on port 8000
(`sudo ss -ltnp | grep ':8000 '`); if something does, change the host side of the port in `compose.yaml`
(`127.0.0.1:8001:8000`) and in `deploy/kviss.caddy`.

**Updating:** `git pull && docker compose up -d --build`. The volume, and with it every quiz and game, is kept.

### With plain `docker run`

```bash
docker build -t kviss .
docker run -d --name kviss --restart unless-stopped \
  -p 127.0.0.1:8000:8000 -e KVISS_AUTH=password -e KVISS_PASSWORD='your password' \
  -v kviss-data:/data kviss
```

### Using a released image

Every release is published to the GitHub Container Registry for `linux/amd64` and `linux/arm64`, so you can skip
the build:

```bash
docker pull ghcr.io/sonhal/kviss:0.1.0     # a fixed version (also :0.1 for the newest 0.1.x, and :latest)
docker run -d --name kviss --restart unless-stopped \
  -p 127.0.0.1:8000:8000 -e KVISS_AUTH=password -e KVISS_PASSWORD='your password' \
  -v kviss-data:/data ghcr.io/sonhal/kviss:0.1.0
```

With Compose, replace `build: .` and `image: kviss` in `compose.yaml` with `image: ghcr.io/sonhal/kviss:0.1.0`,
and update with `docker compose pull && docker compose up -d`. Pin a version rather than `latest`, so an update
happens when you change the tag and not by surprise. To check that an image was built by this repository's CI:
`gh attestation verify oci://ghcr.io/sonhal/kviss:0.1.0 --repo sonhal/kviss`.

### Keeping the data in a folder on the host

A **bind mount** is easier to back up and to copy audio files into than a named volume. The app runs as the
unprivileged user `kviss` with **UID/GID 1000** inside the container, so that user must own the folder.
Otherwise it stops with `sqlite3.OperationalError: unable to open database file`.

```bash
sudo mkdir -p /srv/kviss/media
sudo chown -R 1000:1000 /srv/kviss
docker run -d --name kviss --restart unless-stopped \
  -p 127.0.0.1:8000:8000 -e KVISS_AUTH=password -e KVISS_PASSWORD='your password' \
  -v /srv/kviss:/data kviss
```

In `compose.yaml`, change `- kviss-data:/data` to `- /srv/kviss:/data`. Audio files are easiest to add from the quiz
builder (**📁 Last opp lydfil**). To copy them in by hand,
use `sudo cp song.mp3 /srv/kviss/media/ && sudo chown 1000:1000 /srv/kviss/media/song.mp3`, or for a named volume
`docker cp song.mp3 kviss:/data/media/`.

### Shell commands in the container

```bash
# The file is piped in, because compose.yaml makes the container's filesystem read-only (docker cp to /tmp fails)
docker compose exec -T kviss python app.py import /dev/stdin < fredagskviss.json   # plain docker: docker exec -i kviss ...

# consistent backup while it runs, written into the volume
docker exec kviss python -c "import sqlite3; sqlite3.connect('/data/kviss.db').backup(sqlite3.connect('/data/backup.db'))"
docker cp kviss:/data/backup.db .
```

### Things to know

- **Time zones.** Dates in the app follow `KVISS_TZ` (default `Europe/Oslo`), not the server's or the container's
  clock zone. The database stores UTC, so moving the database between servers never shifts a date. A misspelled
  zone (`Europe/Olso`) falls back to UTC with a warning in the log, so check the log if times are off by an hour or
  two. The container's own clock is UTC unless `TZ` is set. `compose.yaml` sets `TZ` to the same zone, so the
  timestamps in `docker compose logs` match (with plain `docker run`, add `-e TZ=Europe/Oslo`). The image has its own
  copy of the time zone rules, which is updated when you rebuild it (`docker compose build --pull`), not by
  `apt upgrade` on the host.
- **Version.** The start page's footer shows the version. Release images from `ghcr.io/sonhal/kviss` carry their
  tag (`v0.5.0`); an image built locally with `docker compose up -d --build` says `dev`, since `.git` isn't copied
  into the image. Pass the tag yourself with `docker compose build --build-arg VERSION=$(git describe --tags)`.
- **Firewall.** A port published by Docker skips ufw/firewalld. Keep the `127.0.0.1:` in front of the port, or the
  app is reachable over plain HTTP from the internet, whatever ufw says.
- **Logs** are in `docker compose logs`. Docker never deletes old logs unless told to, so `compose.yaml` keeps
  3 × 10 MB. Add the same `--log-opt max-size=10m --log-opt max-file=3` to a plain `docker run`. Requests are not
  logged: the host view polls every 1.5 s.
- **Hardening.** `compose.yaml` runs the container with a read-only root filesystem (only `/data` and an in-memory
  `/tmp` can be written), no Linux capabilities, and `no-new-privileges`. The app runs as an unprivileged user.
- **Restarts.** `restart: unless-stopped` restarts the app if it crashes and after a reboot (if Docker starts at
  boot: `systemctl is-enabled docker`). An `unhealthy` health check does **not** restart it, it only shows in
  `docker ps`.
- **Stopping.** `docker stop` waits 10 seconds, then kills the app. Every save is a single SQLite transaction, so
  this can't corrupt the database. At worst the tap made during the stop is lost.
- **Updates** come from rebuilding the image (or pulling a new release). `docker compose build --pull` also picks
  up Python and Debian security fixes. The image runs Python 3.15 on Debian 13, which is what CI tests.
- **Files the app reads** must be inside the container. `KVISS_CONFIG`, audio files and pictures must be under
  `/data`; host paths mean nothing in the container. `quiz.json` and `quiz-example.json` come from
  the image, and are only read when the database is empty.
- **Docker Desktop (Mac/Windows).** On a laptop, keep `/data` in a named volume. SQLite's locking and WAL files
  can misbehave on folders shared from the host OS (especially `C:\` under Windows). On a Linux VPS, both kinds of
  mount are fine.

The container's health check counts any HTTP answer, including `401` from the password prompt, as healthy
(`docker ps` shows `healthy`). The same single-gunicorn-worker rule from [security.md](security.md) applies: run **one**
container per database, and don't scale the service.

## HTTPS with Caddy

These steps add kviss to a [Caddy](https://caddyserver.com/) that runs on the same host (Debian or Ubuntu, from
Caddy's apt repository) and may already serve other sites. Nothing here replaces your Caddyfile: kviss is added as
one imported site block, which forwards to the container on `127.0.0.1:8000`.

```bash
# Replace kviss.example.com in kviss.caddy with your domain; its DNS A/AAAA record must point at the server.
sudo cp /etc/caddy/Caddyfile /etc/caddy/Caddyfile.bak                 # backup
sudo cp deploy/kviss.caddy /etc/caddy/kviss.caddy                     # from your checkout of this repository
echo 'import /etc/caddy/kviss.caddy' | sudo tee -a /etc/caddy/Caddyfile   # appends after your other sites
sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile     # must say "Valid configuration"
sudo systemctl reload caddy          # graceful: your other sites keep serving
curl -I http://127.0.0.1:8000/       # the container: expect 401 (password set)
```

The `import` line has to come after any global options block (`{ ... }` at the very top of the
Caddyfile). Appending it to the end of the file satisfies that. If `validate` fails, nothing has been
applied yet. Fix the problem, or restore the backup, before you reload.

If you keep site blocks in a directory you already import (e.g. `import sites/*`), copy
`kviss.caddy` into that directory instead and skip the `echo ... | tee -a` line.

Open `https://kviss.example.com`. The browser asks for a login: the username can be anything, and the
password is `KVISS_PASSWORD` from `.env`.

Audio uploads are up to 25 MB. Caddy has no limit on request bodies by default; if your Caddyfile sets one
(`request_body { max_size … }`), allow at least 26 MB for `/api/media`, `/api/media/lyd`, `/api/media/bilde`
and the HTML upload form at `/media`.

When upgrading from the old host URLs, deploy between games. Reopen the TV and host views from the
app and update any [upload scripts](adr/0002-url-ownership.md#switching-over). The player matcher stays the same.

**Adding or changing quizzes:** build them in the quiz builder (`/kviss`), or upload them through the API
([quizzes.md](quizzes.md)). No restart is needed.

## Settings

Environment variables, all optional except `KVISS_AUTH` and what it needs: in `.env` for Compose (add a new one to `environment:`
in `compose.yaml` too), or `-e` for `docker run`.

- `KVISS_AUTH`: how hosts get in: `none`, `password` or `oidc`. Kviss doesn't start without it; see [login.md](login.md).
- `KVISS_PASSWORD`: for `KVISS_AUTH=password`, the password for everything but the players' pages.
- `KVISS_TZ`: the time zone for dates, default `Europe/Oslo`.
- `KVISS_JOIN_KEY`: a secret the players' links start with, see [Behind Authelia](#behind-authelia-players-join-by-link).
- `KVISS_MEDIA_MAX_MB`: the most uploads (audio and pictures) may fill the media folder with, in MB. No limit by
  default; a value that isn't a whole number stops the app from starting.
- `KVISS_MAP_TILES`: where the map of [location questions](quizzes.md#location-questions) comes from, see
  [The map](#the-map). OpenStreetMap by default; anything but an `https` address with `{z}`, `{x}` and `{y}` stops the
  app from starting. `KVISS_MAP_ATTRIBUTION` is the credit shown on the map (HTML), filled in for OpenStreetMap and Mapbox.
- `KVISS_OIDC_ISSUER` and `KVISS_MCP_URL`: both, to let Claude edit quizzes; see [claude.md](claude.md).
- `KVISS_PUBLIC_URL`, `KVISS_OIDC_ISSUER`, `KVISS_OIDC_CLIENT_ID` and `KVISS_OIDC_CLIENT_SECRET`: for
  `KVISS_AUTH=oidc`, and optionally `KVISS_OIDC_GROUPS`; see [login.md](login.md).
- `KVISS_CONFIG`: a quiz imported on first start (a path under `/data`).
- `KVISS_DB` and `KVISS_MEDIA`: the database and media folder, already `/data/kviss.db` and `/data/media` in the
  image.
- `KVISS_VERSION`: the version in the start page's footer, set from the `VERSION` build argument.

## The map

[Location questions](quizzes.md#location-questions) draw their map with [Leaflet](https://leafletjs.com/), which is
part of kviss. The map itself comes as small pictures (tiles) from an outside server, which every browser that shows
the map fetches from directly: the players' devices, the TV and the quiz builder. They all need internet access.

- **OpenStreetMap** is the default and needs no account. Its servers are run on donations and are meant for light use, such
  as a game night; read their [tile usage policy](https://operations.osmfoundation.org/policies/tiles/) before
  using them for anything bigger.
- **Mapbox** needs an account and an access token:

  ```
  KVISS_MAP_TILES=https://api.mapbox.com/styles/v1/mapbox/streets-v12/tiles/256/{z}/{x}/{y}@2x?access_token=pk.your-token
  ```

  Players can see the token, so use a public one (`pk.`), and limit it to your own address in your Mapbox account.
  Another style in the same address gives another map, also one of your own without place names.
- **Any other server** with tiles in the same system (256 pixels, Web Mercator) works. Set `KVISS_MAP_ATTRIBUTION` to the
  credit it asks for.

## Behind Authelia: players join by link

> Upgrading from a version without location questions? Add `/static/build/map.js` and `/static/build/map.css` to the
> `@player` line in your Caddyfile, as in [kviss-authelia.caddy](../deploy/kviss-authelia.caddy). Without them the players
> don't get the map.

> Kviss can also [sign hosts in with Authelia itself](login.md), and then knows who they are. That needs none of the
> proxy rules below.

If the whole site is behind a login proxy such as [Authelia](https://www.authelia.com/), players' phones get the
login page too. A **join key** lets them in by link only, while everything else, and anyone without the link,
still meets the login:

1. Pick a key of at least 6 letters and digits from the game codes' alphabet (no `I`, `O`, `0` or `1`), e.g. with
   `python3 -c "import secrets; print(''.join(secrets.choice('ABCDEFGHJKLMNPQRSTUVWXYZ23456789') for _ in range(6)))"`.
2. Give it to the app: `KVISS_JOIN_KEY=K7XQ2M` in `.env`, then restart it (`docker compose up -d`). The
   QR code and link in the lobby become `https://kviss.example.com/spill/K7XQ2M-ATGH`. They can also be typed
   without the hyphen and in lower case.
3. Give the same key to Caddy, and use `deploy/kviss-authelia.caddy` instead of `kviss.caddy`. Caddy only exempts
   paths starting with `/spill/K7XQ2M` (and the six static files the player page loads) from `forward_auth`:

   ```bash
   sudo systemctl edit caddy        # add:  [Service]  Environment=KVISS_JOIN_KEY=K7XQ2M
   sudo cp deploy/kviss-authelia.caddy /etc/caddy/kviss.caddy
   sudo caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
   sudo systemctl restart caddy     # restart, not reload: a new environment needs a new process
   ```

   (`caddy validate` run by hand doesn't see the systemd environment, so it checks the syntax only.) Or write the
   key into the file in place of `{$KVISS_JOIN_KEY:unset!}`.
4. Check from a phone on mobile data: the link opens the player page, `https://kviss.example.com/spill/ATGH` and
   `https://kviss.example.com/` show the login.

If the two keys differ, phones get the login page (Caddy doesn't know the key) or kviss's own password prompt (the
app doesn't, so the address is like any other unknown page). Without the variable, Caddy's rule matches no link, so a mistake shows players the login page rather
than letting anyone past it. Keep `KVISS_AUTH=password` as well: if the Caddy rule ever lets through too much, the
app still asks for the password on every page except the players' ones. On a home network without a proxy, leave
the join key out (links are `/spill/ATGH`), or set it without a password for a link that's harder to guess.

