<p align="center">
  <img src="docs/images/logo.svg" alt="" width="112">
</p>

<h1 align="center">Kviss</h1>

<p align="center">
  A Jeopardy-style quiz for game night, run from your phone and played on the TV.
</p>

<p align="center">
  <img src="docs/images/board.png" alt="The game board on the TV: five categories, values from 100 to 500, and the teams' scores along the bottom" width="72%">
  &nbsp;
  <img src="docs/images/host-phone.png" alt="The host view on a phone, showing the current question and its answer" width="21%">
</p>

The host opens Kviss on a phone, mirrors it to the TV, and runs the game: pick a tile, read the question,
tap ✓ or ✗ for each team. A second phone on `/rom/<code>/vert` (right) shows the host the answer while the TV shows only
the question. The screens are in Norwegian; the code and docs are in English.

## Features

- 🎯 **The classic board**: categories, point values, minus points for wrong answers.
- 📱 **Phone buzzers** (optional): players join by QR code, and the first to buzz answers.
- 🎲 **Daily Doubles and a Final**, with wagers and a countdown.
- 🎵 **Music questions** from YouTube (sound only) or uploaded audio files.
- 🎶 **Background music** from a YouTube playlist or a long video, paused by itself during music questions.
- 🖼️ **Picture questions**, with a picture for the question and another for the answer.
- ✏️ **A quiz builder** in the browser, plus JSON upload and a REST API.
- 🤖 **Claude as a quiz writer** (optional): connect kviss to Claude, signed in through your own Authelia,
  and ask it to write or fix quizzes.
- 🏆 **A podium** with confetti, and a history of every game played.
- 🏅 **Awards** after the podium (optional): the comeback, the gambler, the most expensive miss and more, revealed one
  by one, on the winners' phones too.
- 📊 **Statistikk**: pick players and compare them across every game, with a leaderboard,
  trend charts, best categories, head-to-head records and fun awards.
- 💾 **Nothing gets lost**: every action is saved, and **Angre** undoes up to 50 steps.

See [docs/playing.md](docs/playing.md) for every screen and rule.

## Getting started

You need Python 3.15 or newer and Node 26 (for the quiz builder's TypeScript).

```bash
git clone https://github.com/sonhal/kviss.git && cd kviss
python3.15 -m venv .venv
.venv/bin/pip install -r requirements.txt
npm ci && npm run build      # the browser code in frontend/, bundled into static/build/
.venv/bin/python app.py
```

While you change the TypeScript, `npm run watch` rebuilds the bundle on every save.

Open http://127.0.0.1:8000. Two sample quizzes are loaded on first start, so you can play right away.
To open it from a phone on the same Wi-Fi, start it with `HOST=0.0.0.0 KVISS_AUTH=none`
(anyone on the network can then host; see [Login](docs/login.md) for a password).

Prefer Docker? `echo "KVISS_AUTH=none" > .env && docker compose up -d --build`. It listens on this machine only.

## Tech stack

| | |
|---|---|
| Backend | Python, [Flask](https://flask.palletsprojects.com) and gunicorn: the game's rules in `kviss/game`, the web app in `kviss/web` (blueprints), `app.py` starts it |
| Pictures | [Pillow](https://python-pillow.org), which turns uploads upright and strips their metadata |
| Validation | [Pydantic](https://docs.pydantic.dev) models in `schemas.py` |
| Storage | SQLite |
| Frontend | Jinja templates and plain CSS; the quiz builder is strict [TypeScript](https://www.typescriptlang.org) in `frontend/`, bundled by [esbuild](https://esbuild.github.io); the other pages are vanilla JavaScript |
| Hosting | Docker image on `ghcr.io/sonhal/kviss`, behind Caddy |

## Testing

CI runs these on every pull request:

```bash
ruff check .
.venv/bin/python -m mypy        # pip install -r requirements-dev.txt
.venv/bin/python -m unittest discover -s tests -t .
npm run check                   # tsc (strict) and the esbuild bundle
```

The quiz builder also has browser tests, which need Playwright and the bundle (`npm run build`):

```bash
.venv/bin/pip install -r requirements-dev.txt && .venv/bin/playwright install chromium
.venv/bin/python -m unittest discover -s tests/browser -t .
```

PR titles follow [Conventional Commits](https://www.conventionalcommits.org) (`feat:`, `fix:`, `docs:` …),
since the title decides the next release.

## Documentation

| | |
|---|---|
| [Playing](docs/playing.md) | Every screen, the Daily Double and Final rules, and game-night tips |
| [Writing quizzes](docs/quizzes.md) | The builder, the JSON format, music and picture questions, the API, and an AI prompt for writing quizzes |
| [Deploying](docs/deploy.md) | Docker, HTTPS with Caddy, settings and backups |
| [Login](docs/login.md) | How hosts get in: open, a password, or their own user at Authelia or another OpenID Connect provider |
| [Claude](docs/claude.md) | Letting Claude write and edit quizzes, signed in through Authelia |
| [Security](docs/security.md) | How the app is protected, and what to keep in mind when hosting it |
| [UI guidelines](docs/ui-guidelines.md) | How the screens should look, read and behave, and the shared parts to build them from |
| [CI and releases](docs/ci-and-releases.md) | The pipeline and how releases are cut |
| [Architecture decisions](docs/adr/) | [0001 · Game core and clients](docs/adr/0001-architecture-direction.md) and [0002 · URL ownership and game navigation](docs/adr/0002-url-ownership.md) |
