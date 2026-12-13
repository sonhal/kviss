# Working on kviss

- **Run the checks CI runs before pushing:** `ruff check .` and
  `python -m unittest discover -s tests -t .`. Builder JavaScript changes also
  need the browser tests (`pip install -r requirements-dev.txt`, then
  `python -m unittest discover -s tests/browser -t .`). A `Dockerfile` change should
  also build and start (`docker compose up -d --build`).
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
