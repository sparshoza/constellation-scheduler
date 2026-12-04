# Constellation Scheduler

Constellation Scheduler takes imaging orders for a fleet of 40 Earth-observation satellites, works out when each satellite can see each target, and builds a schedule with the OR-Tools CP-SAT solver. A greedy baseline runs on the same orders every time, so you can see what the solver bought. Every order gets a one-sentence reason (scheduled, moved, rejected, bumped, or not decided yet), and a test checks that each reason is literally true of the plan and of the order's whole window. The orders are synthetic; the orbits are real public data from CelesTrak. In short: synthetic orders on real public orbits.

Live demo: link coming with the first deploy.

![The scheduler after one run: a world map of targets by status, the order detail panel with the "Can we take this?" check, and the top of the satellite timeline](docs/screenshot.png)

## What you can do in the demo

- Press **Schedule** to plan the open preset orders over the next 72 hours. Targets on the map and bars on the timeline take their status colour, and selecting any order shows its reason.
- Press **Add rush order** to drop a priority-5 order on the region where the current plan is busiest. The re-plan moves or bumps existing orders, and each one gets a reason that names the order that took its slot when there is one.
- Use **Can we take this?** to ask whether one more order fits. The answer is yes with the slot, yes if some named orders move, or no with the reason. Nothing is saved.
- Open the capacity view to see how full each satellite is in 6-hour buckets, and the fleet total per day.
- A comparison panel shows CP-SAT and greedy on the same orders (value scheduled, orders placed, solve time), computed on every run.

Each visitor gets a private sandbox, so one person's rush orders never show up for anyone else.

## Architecture

![Architecture: the browser loads the static app from Vercel and calls one Python function over GraphQL; the function runs Django, Strawberry and the planner and stores data in Neon Postgres; a daily cron calls the same function, which refreshes orbits from CelesTrak](docs/architecture.svg)

- `web/`: React and TypeScript, built with Vite and served as static files. It talks to the API over GraphQL with types generated from `schema.graphql`.
- `api/index.py`: the Vercel entry point, a WSGI wrapper around the Django project.
- `backend/`: Django 6 with Strawberry GraphQL. The `fleet` app holds satellites and orbit snapshots; `sandboxes` holds orders, plans, assignments and the per-order event history; `gql` holds the schema.
- `planner/`: the scheduling core in plain Python, numpy and OR-Tools. It never imports Django, so it is tested and benchmarked without a database.
- Neon Postgres stores everything. A daily Vercel cron refreshes orbits, builds the day's preset scenario, deletes expired sandboxes, and prunes presets, orbit snapshots and fetch records that nothing uses any more.

## How scheduling works

### Orbits and access

The fleet is 40 sun-synchronous imaging satellites from CelesTrak's public `resource` group, pinned by NORAD number in `fixtures/orbits/fleet.yaml`. They appear as SAT-01 to SAT-40; the source object is named only in an order's detail view. Propagation uses `sgp4` (vectorised over the fleet) and numpy. Tests compare positions, access windows and sun elevation against Skyfield.

For each order and satellite, the planner samples positions every 30 s, keeps the stretches where the target is within the order's off-nadir limit, and refines the edges to 1 s. A collection also needs the sun at least 10° above the target's horizon, because the fleet is optical. Inside each pass it places candidate collection starts 20 s apart, at most 5 per pass, always including the point closest to straight down.

### Constraints

These parameters are synthetic. They live in `planner/params.py`.

| Rule | Value |
| --- | --- |
| Collection length | 15 s |
| Gap between two collections on one satellite | 10 s settle plus the slew angle at 1.5°/s |
| Collections per satellite per orbit | at most 6 (a stand-in for power and data limits) |
| Default off-nadir limit | 30° |
| Minimum sun elevation at the target | 10° |
| Each order | collected at most once |
| Frozen window | a collection starting within the next 60 minutes never moves |
| Plan horizon | 72 hours from now |

### Objective

Priorities 1 to 5 are worth 1, 2, 4, 7 and 10 points, so one priority-5 order outweighs a priority-4 and a priority-2 order together. CP-SAT maximises `2 × value scheduled − 1 × orders moved`, so moving an already promised order costs half a priority-1 order. The solver will move work to fit more value, but it will not shuffle the plan for nothing.

Two orders on one satellite conflict when their collections overlap or leave less than the settle-and-slew gap, and each conflicting pair becomes a clause. Greedy, the baseline, takes orders by value, then by fewest options, and gives each one the earliest slot that still fits. CP-SAT starts from the greedy answer as a hint. If CP-SAT finds no solution within its limit, or a live run is too large to build the model (see Limitations), the run returns the greedy answer instead. After the search, a fill pass places any rejected order whose slot is in fact still free, so a rejection never hides a free slot.

### Reasons

Only CP-SAT runs change order statuses. Greedy is stored alongside for comparison. Each status change writes an event to the order's history.

| Reason | When it applies | Example |
| --- | --- | --- |
| Scheduled | the order holds its first promised slot | Scheduled on SAT-07 at Thu 14:02 UTC, 12° off-nadir. |
| Locked | the collection starts within the hour, so it is frozen | Locked: collection starts within the hour on SAT-07 at Thu 14:02 UTC. |
| Moved, by an order | the old slot is now used by, or too close to, a named order | Moved to SAT-02 at Thu 16:40 UTC: ORD-201 (priority 5) now collects on SAT-07 at Thu 14:01 UTC, too close to the Thu 14:02 slot. |
| Moved, for the plan | no order holds the old slot; the move lets more orders fit | Moved to SAT-02 at Thu 16:40 UTC to fit more orders overall. |
| No access | no satellite passes within the off-nadir limit during the window | Rejected: no satellite passes within 30° off-nadir during the window. |
| Dark | passes exist, but the sun is too low at every collection slot | Rejected: the target is in darkness at every collection slot in the window. |
| Taken | every slot conflicts with a scheduled order or falls on a full orbit | Rejected: all 4 slots are taken. The best one, SAT-03 at Fri 09:12 UTC, is on a full orbit (ORD-118, priority 4). |
| Bumped | the order was scheduled, lost its slot to a named order (or its orbit filled up), and no other pass fits | Bumped: ORD-201 (priority 5) now collects on SAT-07 at Thu 14:01 UTC, too close to the Thu 14:02 slot, and no other pass fits. Or: Bumped: the SAT-07 orbit holding the Thu 14:02 slot is full (ORD-31, priority 5) and no other pass fits. |
| Not decided yet | the order was never placed, and its window runs past the end of the plan horizon | Not decided yet: the window runs past the plan horizon, which ends Sun 14:05 UTC. |

Times in reasons always carry the weekday. A plan covers only now to the end of its horizon, so a rejection speaks only of that part of the window: when the window started before the run, or ends after the horizon, the sentence says so, for example "Rejected: no satellite passes within 30° off-nadir from Thu 14:05 UTC to the end of the window." An order still waiting for its window to come inside the horizon shows as Waiting and is planned again by the next run. Rejected and bumped are final: later runs leave those orders alone. The examples show the sentence shapes; the satellites, times and order ids come from the plan. Property tests over many seeded scenarios check that every order has a reason and that the reason's condition holds, and a second test checks every sentence against the order's whole stored window and all of its passes, not only the part the plan looked at.

## Run it locally

You need Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22.12 or later, and PostgreSQL 16 or later.

1. Copy `.env.example` to `.env` and set `DATABASE_URL` to your database. If you have Docker, `docker compose up -d` starts Postgres 17 from `compose.yaml` on port 5432, with user and password `postgres` and database `scheduler`.

2. Install the Python dependencies and set up the database:

   ```sh
   uv sync
   export DJANGO_SETTINGS_MODULE=backend.settings PYTHONPATH=.
   uv run django-admin migrate
   uv run django-admin load_orbit_fixture   # loads the committed orbit snapshot
   uv run django-admin build_preset         # builds today's preset orders and their access
   uv run django-admin runserver 8000
   ```

   On Windows PowerShell, set the two variables with `$env:DJANGO_SETTINGS_MODULE = "backend.settings"; $env:PYTHONPATH = "."`. There is no `manage.py`; `django-admin` with those two variables does the same job.

3. In a second terminal, start the web app:

   ```sh
   cd web
   npm ci
   npm run dev
   ```

   Open http://localhost:5173. Vite forwards `/graphql` to Django on port 8000.

The local setup never contacts CelesTrak. `uv run django-admin refresh_orbits` downloads a new snapshot, and it follows the policy described under Data sources.

## Tests

```sh
uv run ruff check
uv run ruff format --check
uv run pytest -q                    # planner unit tests, Django and GraphQL integration tests on Postgres
cd web && npm run lint && npm run typecheck && npm test
```

The Python suite includes Hypothesis property tests on generated instances: no overlaps, gaps and orbit capacity respected, each order at most once, frozen collections kept, CP-SAT never below greedy, and the reason check above. `npm run e2e` runs a Playwright smoke test (load, schedule, add a rush order, see a moved or bumped order) plus an axe accessibility check against the local servers; these two run locally, not in CI. See [CONTRIBUTING.md](CONTRIBUTING.md) for the full list that CI runs.

## Benchmarks

Greedy against CP-SAT on the committed orbit snapshot, with seeded synthetic orders (seed 7) whose targets cluster so satellites compete for the same passes. Horizon 72 hours. Each row is the median of 3 repeats. Value is the sum of priority points scheduled. Full method and notes: [docs/benchmarks.md](docs/benchmarks.md).

| Orders | Workers | Access (s) | Greedy (s) | Greedy value | CP-SAT (s) | CP-SAT value | Status | Gap | Scheduled (greedy / CP-SAT) | Process peak memory so far (MB) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| 100 | 20 | 6.58 | 0.008 | 303 | 1.29 | 304 | OPTIMAL | 0.00% | 83 / 84 | 148 |
| 1,000 | 20 | 59.86 | 0.595 | 2,933 | 97.06 | 2,968 | FEASIBLE | 4.41% | 684 / 709 | 1,555 |
| 5,000 | 20 | 297.59 | 7.295 | 8,595 | 1348.32 | 8,595 | no CP-SAT solution, greedy fallback | n/a | 1,530 / 1,530 | 9,524 |

The live demo runs on one vCPU with a 5 s limit, so the demo size is also measured that way:

| Orders | Workers | Access (s) | Greedy (s) | Greedy value | CP-SAT (s) | CP-SAT value | Status | Gap | Scheduled (greedy / CP-SAT) | Process peak memory so far (MB) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| 150 | 1 | 3.95 | 0.005 | 475 | 0.82 | 476 | OPTIMAL | 0.00% | 127 / 128 | 9,524 |

What the numbers say:

- CP-SAT beats greedy at 100 orders (304 against 303, proven optimal), at the 150-order demo size on one worker (476 against 475, optimal in 0.82 s), and most clearly at 1,000 orders (2,968 against 2,933, with 709 orders placed against 684, within 4.41% of the best bound).
- At 5,000 orders CP-SAT found no solution within its 30 s limit in any of the 3 repeats, so the run fell back to the greedy answer. That row's CP-SAT value is the greedy value, not a CP-SAT result.
- The CP-SAT column is the whole solver call, not only the search. The 30 s limit bounds only the search; building the conflict pairs in Python, loading and presolving the model, and the fill pass come on top. That is why 1,000 orders took a median of 97.06 s against a 30 s limit. In one profiled run at that size, the model had 31,125 candidate slots and 1,039,974 conflict pairs; building the pairs alone took 10.9 s of a 46.8 s call (`uv run python bench/phases.py --size 1000 --seed 7 --time-limit 30`). Timings vary between runs.
- The memory column is the process peak so far, so it carries over from earlier rows; the demo row ran after the 5,000-order row.

Hardware: 12th Gen Intel Core i7-12700H (14 physical, 20 logical cores), 15.7 GB RAM, Windows 11 (10.0.26200), Python 3.12.3, OR-Tools 9.15.6755, measured 2026-12-03.

Command:

```sh
uv run python bench/run.py --sizes 100 1000 5000 --seed 7 --time-limit 30 --repeats 3 --demo
```

## Data sources

Orbits come from [CelesTrak](https://celestrak.org/) general perturbations data, `GROUP=RESOURCE` in CSV format. A dated snapshot is committed in `fixtures/orbits/` so a fresh database and every test run work offline.

The app follows the [CelesTrak usage policy](https://celestrak.org/usage-policy.php). It never fetches inside a user request. Only the daily cron and the `refresh_orbits` command download, with one request for the whole group, never more than once in 2 hours. On any response other than 200 it stops, keeps the last good snapshot and logs the status. The demo always shows the epoch of the snapshot it is using.

The orders, customers and priorities are synthetic. Preset targets cluster around real city coordinates so that satellites compete for the same passes. No real operator's sensors, tasking or schedule are modelled.

## Limitations

- Targets are points. There are no area targets.
- The sensor, slew, settle and per-orbit limits are synthetic numbers, not any real satellite's.
- Orbits refresh once a day, so the orbit data can be up to a day older than it would be with more frequent downloads.
- The live function has one vCPU. In a live run the CP-SAT search is capped at 5 s; model building and the reasons come on top of that. A live run builds the CP-SAT model only for up to 25,000 opportunities and 150,000 candidate conflict pairs; a bigger sandbox gets the greedy plan, topped up, and the run says so. New orders must end by the end of the plan horizon. Larger problems run in the benchmark script, not in the demo.
- A sandbox expires 6 hours after its last use. It holds at most 300 orders, takes one schedule run every 2 seconds, and at most 500 sandboxes are live at once (the oldest idle one goes first).
- The map draws the ground track of the selected satellite for the next 6 hours only.
- Below 480 px wide, phones get a summary view that runs one schedule automatically, not the full workspace.
- Light theme only.

Not built yet:

- Adjustable weights for value, orders moved, fairness across customers and earliest delivery, so "optimal" becomes a choice you can see change the plan.
- Area targets, split into strips, with percent of area covered.
- Cloud cover forecasts as a factor in value, and as a reason when every pass is likely cloudy.
- Several sensor types per satellite (optical, radar, multispectral), where radar ignores darkness and cloud.
- Ground station downlink and onboard storage that must be emptied before delivery deadlines.
- Flexible collection times instead of fixed candidate starts.
- Rolling re-plans as time moves on, with a history of plan versions.

## License

MIT. See [LICENSE](LICENSE).
