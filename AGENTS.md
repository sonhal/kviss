# Working on kviss

- **Run the checks CI runs before pushing:** `ruff check .`, `python -m mypy`
  (from `requirements-dev.txt`), `python -m unittest discover -s tests -t .` and,
  for the TypeScript in `frontend/`, `npm ci && npm run check` (strict `tsc`,
  then the esbuild bundle). Builder changes also need the browser tests, which
  load that bundle (`pip install -r requirements-dev.txt`, `npm run build`,
  then `python -m unittest discover -s tests/browser -t .`).
- **Browser code is TypeScript in `frontend/`**, bundled into `static/build/`
  (not in git, built by the `Dockerfile` and CI). Don't add JavaScript files
  for new client code, and don't weaken `tsconfig.json` or reach for `any`;
  name the shape in `types.ts` instead. A `Dockerfile` change should
  also build and start (`docker compose up -d --build`).
- **Game rules live in `kviss/game`, and only there.** Every change to a game
  is a command (`kviss/game/commands.py`) applied by `apply()` in
  `kviss/game/rules.py`, which `Game.execute` runs and saves. Routes, templates
  and JavaScript show the game and send commands; they don't decide what is
  allowed. A new action is a new command plus its handler, its line in
  `allowed_actions`, and tests in `tests/test_game.py`. See
  `docs/adr/0001-architecture-direction.md`.
- **Screens follow the UI guidelines.** Read [`docs/ui-guidelines.md`](docs/ui-guidelines.md) before you change a
  template, `static/style.css` or how something looks in JavaScript: which control to use (no `<select>` or
  `<datalist>`), the button hierarchy, sizes, wording and emoji, and the shared classes to reuse. Look at the page
  at phone and desktop width before you push.
- **Commit subjects and PR titles are Conventional Commits.** PRs are
  squash-merged, so the PR title becomes the commit subject on `main`, and
  that subject alone decides whether CI cuts a release
  (`scripts/next-version.sh`, see `docs/ci-and-releases.md`):

  | Subject prefix | Release it cuts |
  |---|---|
  | `feat: ...` / `feat(admin): ...` | minor |
  | `fix: ...`, `perf: ...` | patch |
  | `feat!: ...`, or a `BREAKING CHANGE:` footer | major (minor while on `0.x`) |
  | `docs:`, `ci:`, `chore:`, `build:`, `refactor:`, `test:` | none |

  A plain title such as "Add Daily Doubles" cuts **no release**, even if the
  branch's own commits are conventional: the squash moves them into the body,
  which the script ignores. If a PR was created with a title you didn't pick,
  rename it to a conventional subject before it is merged.
- **No real infrastructure in the repo.** The repository is public. Never commit real domains, host
  names, IP addresses, user names, e-mail addresses, keys or secrets of a deployment, in code, tests, docs,
  configs or commit messages. Use `example.com` addresses (`kviss.example.com`, `auth.example.com`) and
  made-up values instead. Links to the project itself (`github.com/sonhal/kviss`, `ghcr.io/sonhal/kviss`)
  are fine.
- **Don't merge.** Push the branch, make CI green, and leave merging to the
  owner unless asked.
