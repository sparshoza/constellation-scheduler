# Contributing

Set up the app first with the steps in the README under "Run it locally". The checks below are the ones CI runs on every push and pull request (`.github/workflows/ci.yml`). Run them before you open a pull request.

## Backend

The tests need Postgres, reached through `DATABASE_URL` in `.env`.

```sh
uv run ruff check
uv run ruff format --check          # fix with: uv run ruff format
uv run pytest -q                    # add -m "not slow" to skip the long tests while iterating
uv run python scripts/check_copy.py README.md docs web/src web/e2e backend planner bench
```

If you change dependencies, refresh `requirements.txt` (Vercel installs from it):

```sh
uv export --no-dev --no-hashes > requirements.txt
```

If you change the GraphQL schema, export it and regenerate the web types:

```sh
uv run python scripts/export_schema.py
cd web && npm run codegen
```

CI also runs a small benchmark (`uv run python bench/run.py --sizes 100 --time-limit 10 --repeats 1 --out bench/results --no-docs`) to catch regressions.

## Web

```sh
cd web
npm run lint
npm run typecheck
npm test                    # unit tests (Vitest)
npm run codegen -- --check  # generated types match schema.graphql
npm run build
```

`npm run e2e` runs the Playwright smoke and accessibility tests. It is not part of CI: it needs Django on port 8000 with a migrated and seeded database (`migrate`, `load_orbit_fixture`, `build_preset`) and `npm run dev` on port 5173, and it uses your installed Chrome.

## Writing

Copy in the README, docs and UI uses no em dashes; the `check_copy.py` command above fails on any. Orders are synthetic and satellites appear as SAT-01 to SAT-40. Do not add the name or branding of any real satellite operator.
