"""CelesTrak client. Only the daily cron and the refresh_orbits command may load this module.

Policy: https://celestrak.org/usage-policy.php. The guard that enforces it lives in
backend.fleet.services.refresh_orbits.
"""

from __future__ import annotations

import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass

URL = "https://celestrak.org/NORAD/elements/gp.php?GROUP=RESOURCE&FORMAT=CSV"
TIMEOUT_S = 60
USER_AGENT = "constellation-scheduler"


@dataclass(frozen=True)
class CsvFetch:
    status_code: int | None
    text: str
    error: str = ""


HttpGet = Callable[[str], CsvFetch]


def urllib_get(url: str) -> CsvFetch:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            return CsvFetch(response.status, response.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        return CsvFetch(err.code, "", f"HTTP {err.code}")
    except Exception as err:  # URLError, timeouts, decoding and any other network failure
        return CsvFetch(None, "", f"{type(err).__name__}: {err}")


def fetch_resource_csv(http_get: HttpGet | None = None) -> CsvFetch:
    getter = http_get or urllib_get
    try:
        return getter(URL)
    except Exception as err:
        return CsvFetch(None, "", f"{type(err).__name__}: {err}")
