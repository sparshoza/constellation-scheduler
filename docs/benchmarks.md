# Benchmarks

Greedy baseline versus CP-SAT on synthetic orders on real public orbits. Every number on this page comes from `bench/run.py`.

## Method

- Orbits: the committed orbit snapshot (CelesTrak GROUP=RESOURCE, resource-20261203.csv).
- Orders: seeded synthetic orders (seed 7) with clustered targets, so satellites contend for the same passes. Horizon 72 hours from 2026-12-03 08:00 UTC.
- Each size is run once per repeat; the table shows the median of 3 repeats.
- Access is the visibility computation for every order against the propagated fleet, measured separately and not part of any solver time.
- Greedy is the wall time of the greedy solver alone.
- CP-SAT is the wall time of the whole `solve_cpsat` call, not only the search: the greedy hint, building the pairwise conflict list in Python (quadratic in the candidates that share a satellite), loading and presolving the model, the search, and the final fill pass. Only the search is bounded by the time limit, so this time can far exceed it.
- CP-SAT time limit 30 s. Gap is (best bound minus objective) divided by best bound, in scaled objective units; n/a when no bound is available.
- Value is the sum of priority values of the scheduled orders (priority 1 to 5 is worth 1, 2, 4, 7, 10).

## Results

| Orders | Workers | Access (s) | Greedy (s) | Greedy value | CP-SAT (s) | CP-SAT value | Status | Gap | Scheduled (greedy / CP-SAT) | Process peak memory so far (MB) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| 100 | 20 | 6.58 | 0.008 | 303 | 1.29 | 304 | OPTIMAL | 0.00% | 83 / 84 | 148 |
| 1,000 | 20 | 59.86 | 0.595 | 2,933 | 97.06 | 2,968 | FEASIBLE | 4.41% | 684 / 709 | 1,555 |
| 5,000 | 20 | 297.59 | 7.295 | 8,595 | 1348.32 | 8,595 | no CP-SAT solution, greedy fallback | n/a | 1,530 / 1,530 | 9,524 |

## Demo size, one worker

The live function has one vCPU, so the demo size is also measured with one worker and the live time limit (5 s).

| Orders | Workers | Access (s) | Greedy (s) | Greedy value | CP-SAT (s) | CP-SAT value | Status | Gap | Scheduled (greedy / CP-SAT) | Process peak memory so far (MB) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| 150 | 1 | 3.95 | 0.005 | 475 | 0.82 | 476 | OPTIMAL | 0.00% | 127 / 128 | 9,524 |

At 5,000 orders CP-SAT found no solution within its limit in 3 of 3 repeats, so `solve_cpsat` returned the greedy hint (reported status FEASIBLE, no bound). The CP-SAT value in that row is the greedy value, not a CP-SAT result.

At 1,000 orders CP-SAT took a median of 97 s against a 30 s limit, because only the search is bounded by the limit (see the timing notes above). The model has about 31,125 candidate placements; a candidate cap (`--max-candidates`) is not implemented, and the inputs were not reduced to improve these numbers.

At 5,000 orders CP-SAT took a median of 1348 s against a 30 s limit, because only the search is bounded by the limit (see the timing notes above). The model has about 160,139 candidate placements; a candidate cap (`--max-candidates`) is not implemented, and the inputs were not reduced to improve these numbers. Peak process memory reached 9,524 MB of 15.7 GB RAM, so repeat times varied widely and memory pressure was not ruled out as a cause.

## Where CP-SAT time goes (1,000 orders)

One run with 20 workers and a 30 s limit (`uv run python bench/phases.py --size 1000 --seed 7 --time-limit 30`). Measured on 12th Gen Intel(R) Core(TM) i7-12700H (14 physical, 20 logical cores, 15.7 GB RAM), Windows-11-10.0.26200-SP0, Python 3.12.3, OR-Tools 9.15.6755, on 2026-12-03. The model has 31,125 candidate placements and 1,039,974 conflict pairs. Building the conflict pairs alone took 10.9 s and greedy 0.14 s; the whole `solve_cpsat` call took 46.8 s. The rest is model loading, presolve and the search itself. Timings vary between runs.

## Chart

![Value scheduled and solve time, CP-SAT versus greedy](benchmarks.svg)

## Hardware

- CPU: 12th Gen Intel(R) Core(TM) i7-12700H
- Cores: 14 physical, 20 logical
- RAM: 15.7 GB
- OS: Windows-11-10.0.26200-SP0
- Python 3.12.3, OR-Tools 9.15.6755
- Date: 2026-12-03

## Command

```
uv run python bench/run.py --sizes 100 1000 5000 --seed 7 --time-limit 30 --repeats 3 --demo
```

Raw output is written to `bench/results/` (not committed).
