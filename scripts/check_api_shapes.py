#!/usr/bin/env python3
"""openSenseMap API shape canary for openSenseMap Advanced.

The integration talks to the public openSenseMap REST API in three places:

* ``coordinator.py`` — ``GET /boxes/{station_id}`` and parses
  ``name``, ``exposure``, ``model``, ``currentLocation.coordinates``
  plus ``sensors[]`` with ``_id`` / ``title`` / ``unit`` / ``sensorType``
  and ``lastMeasurement.{value, createdAt}``.
* ``config_flow.py`` — same ``GET /boxes/{station_id}`` to validate the
  station (``404`` → invalid station, other non-200 → cannot connect).
* ``__init__.py`` (push exporter) — ``POST /boxes/{station_id}/data``
  with a JSON object ``{sensorId: value}`` and an ``Authorization`` header.

Run this before a release — or daily via ``.github/workflows/api-canary.yml`` —
to catch the next server-side drift early::

    python3 scripts/check_api_shapes.py

Exit code 0 = all assumptions hold (or the service was unreachable and
skipped); 1 = the reachable API changed shape. Pure stdlib
(urllib + json + time), no dependencies.

Design rule (mirrors BoxViewer): transport problems (timeouts, 5xx, 429,
undecodable bodies) are *transient* — retried, then skipped with a ``[SKIP]``
note, never an issue. Only a successfully-returned response with the wrong
shape counts as drift, because openSenseMap is flaky and downtime must not
page anyone. The single exception is the POST probe below, where any answer
other than 404 proves the endpoint still exists (the API answers 500 to an
empty body — that still counts as "exists").
"""

import json
import sys
import time
import urllib.error
import urllib.request

BASE = "https://api.opensensemap.org"
UA = "opensensemap-advanced-shape-canary (contact: nichu42@42bit.email)"
FAILURES: list[str] = []
SKIPPED: list[str] = []
REQUEST_TIMEOUT = 20
RETRY_DELAYS = (3, 8)  # sleeps between the 3 attempts of each request

# A box known to be long-lived and stable (same one BoxViewer uses).
REFERENCE_BOX = "5cd9440aff898b001a3ba6c0"


class TransientError(Exception):
    """The service didn't answer properly (down/flaky) — skip, don't alert."""


def get(url: str):
    """GET + JSON decode with retries.

    Raises TransientError when the service is unreachable, rate-limiting,
    erroring, or returning undecodable bodies. Raises ValueError when the
    server answered with a client error — an endpoint that vanished is drift.
    """
    last: Exception | None = None
    for attempt in range(len(RETRY_DELAYS) + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
                body = resp.read().decode()
            try:
                return json.loads(body)
            except json.JSONDecodeError as e:
                raise TransientError(f"undecodable body from {url}: {e}") from e
        except urllib.error.HTTPError as e:
            if e.code == 429 or 500 <= e.code < 600:
                last = TransientError(f"HTTP {e.code} from {url}")
            else:
                raise ValueError(f"HTTP {e.code} from {url}") from e
        except Exception as e:  # URLError, TimeoutError, socket errors, ...
            last = TransientError(f"{type(e).__name__} for {url}: {e}")
        if attempt < len(RETRY_DELAYS):
            time.sleep(RETRY_DELAYS[attempt])
    raise last  # type: ignore[misc]


def get_osm(path: str):
    return get(BASE + path)


def check(name: str, condition: bool, detail: str = "") -> None:
    status = "ok" if condition else "FAIL"
    print(f"[{status}] {name}" + (f": {detail}" if detail and not condition else ""))
    if not condition:
        FAILURES.append(name + (f" ({detail})" if detail else ""))


def main() -> int:
    try:
        check_opensensemap()
    except TransientError as e:
        # Service down or flaky: skip it, don't alert. This canary only fires
        # on shape drift, not on downtime.
        SKIPPED.append(f"openSenseMap skipped ({e})")
        print(f"[SKIP] openSenseMap: {e}")
    except ValueError as e:
        # The server answered with a client error (e.g. 404): an endpoint
        # that vanished is drift, not downtime.
        FAILURES.append(f"openSenseMap: {e}")
        print(f"[FAIL] openSenseMap: {e}")

    print()
    if SKIPPED and not FAILURES:
        print("Services skipped (no shape verdict possible):")
        for s in SKIPPED:
            print(f"  - {s}")
    if FAILURES:
        print(f"{len(FAILURES)} assumption(s) violated:")
        for f in FAILURES:
            print(f"  - {f}")
        return 1
    if SKIPPED:
        print("No shape violations in the services that answered.")
    else:
        print("All API shape assumptions hold.")
    return 0


def check_opensensemap() -> None:
    print("== openSenseMap (detail shape used by coordinator/config_flow) ==")
    detail = get_osm(f"/boxes/{REFERENCE_BOX}")
    check("detail is a dict", isinstance(detail, dict),
          f"got {type(detail).__name__}")
    if not isinstance(detail, dict):
        return
    check("detail has _id", "_id" in detail, f"keys={sorted(detail.keys())}")
    check("detail has non-empty name",
          isinstance(detail.get("name"), str) and bool(detail.get("name")),
          f"name={detail.get('name')!r}")
    check("detail has currentLocation with coordinates list",
          isinstance(detail.get("currentLocation"), dict)
          and isinstance(detail["currentLocation"].get("coordinates"), list),
          f"currentLocation={str(detail.get('currentLocation'))[:160]}")

    sensors = detail.get("sensors")
    check("detail has sensors list", isinstance(sensors, list) and len(sensors) > 0,
          f"sensors={str(sensors)[:160]}")
    if isinstance(sensors, list) and sensors:
        s0 = sensors[0]
        check("sensor has _id", "_id" in s0, f"keys={sorted(s0.keys())}")
        check("sensor has title/unit/sensorType",
              all(k in s0 for k in ("title", "unit", "sensorType")),
              f"keys={sorted(s0.keys())}")
        lm = s0.get("lastMeasurement")
        check("sensor lastMeasurement is null or has value+createdAt",
              lm is None or (isinstance(lm, dict) and "value" in lm and "createdAt" in lm),
              f"lastMeasurement={str(lm)[:160]}")
        # The coordinator does float(value) — the API sends numbers as strings.
        if isinstance(lm, dict) and "value" in lm:
            try:
                float(lm["value"])
                value_ok = True
            except (TypeError, ValueError):
                value_ok = False
            check("lastMeasurement value is float-coercible", value_ok,
                  f"value={lm['value']!r}")

    # config_flow relies on 404 for unknown stations: an invalid ID must still
    # answer 404 (not 200, not a redirect to HTML).
    try:
        get_osm("/boxes/000000000000000000000000")
        check("invalid station returns 404", False, "expected HTTP 404, got 200")
    except ValueError as e:
        check("invalid station returns 404", "404" in str(e), str(e))

    # Geolocation discovery: GET /boxes?near=lat,lon&maxDistance=25000&limit=20
    print("== openSenseMap (nearby station discovery shape) ==")
    nearby = get_osm("/boxes?near=51.9607,7.6261&maxDistance=25000&limit=20")
    check("nearby response is a non-empty list", isinstance(nearby, list) and len(nearby) > 0,
          f"got {type(nearby).__name__} len={len(nearby) if isinstance(nearby, list) else 'n/a'}")
    if isinstance(nearby, list) and nearby:
        b0 = nearby[0]
        check("nearby box has id/name/latitude/longitude/updatedAt",
              isinstance(b0, dict)
              and ("id" in b0 or "_id" in b0)
              and isinstance(b0.get("name"), str)
              and isinstance(b0.get("latitude"), (int, float))
              and isinstance(b0.get("longitude"), (int, float))
              and isinstance(b0.get("updatedAt"), str),
              f"keys={sorted(b0.keys()) if isinstance(b0, dict) else b0!r}")

    # Push exporter: POST /boxes/{id}/data must still exist. Without a valid
    # API key the server rejects the write (401/400/422 — or 500 for an empty
    # body), but a 404 would mean the endpoint itself vanished.
    print("== openSenseMap (push endpoint existence) ==")
    req = urllib.request.Request(
        f"{BASE}/boxes/{REFERENCE_BOX}/data",
        data=b"{}",
        headers={"User-Agent": UA, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT) as resp:
            # Should not succeed without auth, but any 2xx means it exists.
            check("push endpoint exists (unexpected 2xx without auth)", True)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            check("push endpoint exists (POST /boxes/{id}/data not 404)", False,
                  "got HTTP 404 — endpoint vanished")
        else:
            check(f"push endpoint exists (answered HTTP {e.code} instead of 404)", True)
    except Exception as e:
        raise TransientError(f"{type(e).__name__} for POST /boxes/{{id}}/data: {e}") from e


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:  # network down etc. — loud, not silent
        print(f"[FAIL] canary could not run: {e!r}")
        sys.exit(2)
