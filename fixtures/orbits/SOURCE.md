# Orbit snapshot source

- Source: CelesTrak GP data, `GROUP=RESOURCE`, CSV format.
- URL: https://celestrak.org/NORAD/elements/gp.php?GROUP=RESOURCE&FORMAT=CSV
- Downloaded: 2026-12-03 17:19 UTC (one request, HTTP 200). File: `resource-20261203.csv`.
- Usage policy: https://celestrak.org/usage-policy.php (at most one request per 2 hours; stop on any non-200).
- `fleet.yaml` pins 40 sun-synchronous satellites by NORAD id (inclination 96 to 99 degrees, mean motion 14 to 15.5 rev/day, epoch within 3 days of the download) and gives each a fleet name, SAT-01 and up.
- Satellite names and NORAD ids from this source appear only in detail views, as the orbit source of a fleet satellite.
