# ADR 0002 — URL ownership and game navigation

**Status** — Proposed, with the implementation in the same pull request.

**Scope** — Flask pages, API resources, media and live game navigation. This extends [ADR 0001](0001-architecture-direction.md).

## Context

The media lists once took precedence over the quiz editor for quizzes named Lyd and Bilde. Moving those lists fixed the immediate bug. A similar conflict would arise if we put game creation at `/spill/nytt`. Without a join key, that URL already lets a player join game `NYTT`. A four-character game-code converter would still accept it.

The app generates screen links and QR codes, so host screens can move together with their callers. Player invitations have an additional contract with phones, cookies and the login proxy.

## Keep the player namespace stable

Reserve **all of `/spill/` for player devices**. Preserve the following paths, methods, response formats and invitation handling.

| Method | Path | Purpose |
|---|---|---|
| GET, POST | `/spill/<invitation>` | Open the handset or register |
| GET | `/spill/<invitation>/status` | Read this player's state |
| POST | `/spill/<invitation>/buzz` | Buzz for the current turn |
| POST | `/spill/<invitation>/finale` | Submit a wager or answer |
| GET, POST | `/spill/<invitation>/ny-enhet/<token>` | Preview and then confirm a device transfer |

Keep the current invitation converter, including keyed and unkeyed links, case handling and the optional separator. GET on a transfer link must leave it usable until confirmation. Keep the player cookie path at `/spill` and the existing Caddy player matcher. Per-game cookie names are a separate decision. Neither host controls nor host API resources belong under this prefix.

## Give each kind of URL an owner

| Owner | Routes |
|---|---|
| Quiz editor | `/kviss`, `/kviss/ny`, `/kviss/importer`, `/kviss/rediger/<slug>` |
| Game setup | `/nytt`, `/nytt/<slug>` |
| TV and host | `/rom/<code>/brett`, `/rom/<code>/vert`, `/rom/<code>/admin` |
| Game screens | `/rom/<code>/resultat`, `/rom/<code>/regler`, `/rom/<code>/musikk`, `/rom/<code>/utmerkelser`, `/rom/<code>/sporsmal/<category>/<row>` |
| Library and statistics | `/media`, `/statistikk` |
| Quiz data | `/api/quizzes`, `/api/quizzes/<slug>`, `/api/questions` |
| Host game data | `/api/games`, `/api/games/<code>`, `/api/games/<code>/commands` |
| Media collections | `/api/media`, `/api/media/lyd`, `/api/media/bilde` |
| File contents | `/files/audio/<path:name>`, `/files/images/<path:name>`, `/files/games/<code>/<path:name>` |

Keep the home page, static assets, MCP and OAuth discovery at their current locations. Keep browser-local drafts in URL fragments. The game file handler must continue to serve only files referenced by that game.

Reserve every identifier position for that identifier. Filter collections with query parameters. Place variable-length file paths last, with no other routes below their prefix. Generate links with Flask endpoint names and pass them to browser code. The music wrapper restores only known views of the same game, including preview mode and awards.

## Separate reading from acting

GET and HEAD must leave the current question, buzzer, reveal state and scores unchanged. Selecting a question, returning the live screen to the board and revealing an answer require explicit POST actions. HTML forms and API commands share the same game logic. On a stale action, show the current state without reopening the submitted tile. Keep polling until a streaming design is tested against the deployed worker limits.

## Host requests

The game list at `GET /api/games` shows the 20 most recent games. Each entry links to a host snapshot at
`GET /api/games/<code>`. It includes the game version, players, scores, active tile, buzzer state and available
commands. The smaller `/live` and `/newer` responses under that game support existing polling clients.

To open the top left question, POST a JSON object to `/api/games/<code>/commands`. Use the version from
the snapshot. For example, a client that just read version 42 would send the following body.

```json
{"expected_version": 42, "command": {"kind": "show", "tile": {"c": 0, "r": 0}}}
```

The server checks the version and executes the command under the same lock. Success returns the new snapshot.
On 409, read the game again before deciding how to proceed. Device transfers still go through Admin, which
creates the one-time link. Player registration, buzzing and device confirmation stay on the invitation routes.

## Switching over

Deploy between games and open the host pages from the app again. The shortcuts `/brett`, `/vert` and
`/admin` open the newest game. Previously generated host links containing a game code are retired.
Existing player invitations and QR codes for joining still work.

| Caller | Change |
|---|---|
| Media upload scripts | Move POST from `/lag/lyd` and `/lag/bilde` to `/api/media/lyd` and `/api/media/bilde`. Keep the same multipart field `file`. GET on those collections still lists files. |
| Mixed media picker | GET or POST `/api/media`. A POST accepts one file at a time. |
| Scripts importing a quiz | Keep posting the raw quiz to `/api/quizzes`. An existing slug is replaced. |
| Browser editor | POST the draft envelope to `/api/quizzes?mode=editor`. A conflicting slug returns 409 until the user confirms replacement. |

## Regression checks

Build and match every route with its HTTP method, including `NYTT`, `lyd`, `bilde`, numeric slugs,
nested filenames and both invitation configurations. Verify that every route under `/spill/` belongs
to the player blueprint. Exercise stale host actions through their redirects. A rejected verdict for
question A must preserve the player who buzzed on B. Reload the music wrapper on a preview and on awards.
