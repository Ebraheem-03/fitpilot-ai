"""In-process operational counters (M5 S6, FR-13): what `GET /admin/system-health` shows.

Two sources feed it, each from one place:
- `record_http` from the request middleware in `app/main.py`: method + ROUTE TEMPLATE (never the raw
  path), status class and latency.
- `record_llm` from `LLMClient._log` (the one `llm.call` event per model call): feature, outcome
  code, latency, tokens and cost.

Labels are bounded and carry no ids or text: methods outside a fixed set become `OTHER`, features
outside a fixed set become `other`, and an outcome code that isn't a short slug becomes `other`.
No user id, request id, path parameter or message ever reaches this module.

Counts live in one-minute buckets; the window is the last `window_minutes` buckets (default 60), and
a second set of aggregates keeps totals since the process started. Latency is a fixed-bucket
histogram, so memory is bounded however busy the process is: a percentile is the upper bound of
the bucket holding the nearest-rank sample, capped by the largest observation. Per process: with
several workers or instances each one answers for itself (like the LLM budget ledger).
"""

import math
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

# Upper bounds (ms) of the latency buckets; above the last one is the overflow bucket.
LATENCY_BOUNDS_MS: tuple[float, ...] = (
    1, 2, 5, 10, 20, 30, 50, 75, 100, 150, 200, 300, 500, 750, 1000, 1500, 2000, 3000, 5000,
    7500, 10_000, 15_000, 20_000, 30_000, 60_000, 120_000,
)  # fmt: skip

HTTP_METHODS = frozenset({"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"})
LLM_FEATURES = ("plans", "nutrition", "coach", "other")
_SLUG = re.compile(r"^[a-z0-9_]{1,48}$")


class Histogram:
    """Fixed-bucket latency histogram. Not thread-safe on its own (Metrics holds the lock)."""

    __slots__ = ("count", "counts", "max_ms")

    def __init__(self) -> None:
        self.counts = [0] * (len(LATENCY_BOUNDS_MS) + 1)
        self.count = 0
        self.max_ms = 0.0

    def add(self, ms: float) -> None:
        if not ms > 0:  # negative or NaN: a clock oddity, count it as instant
            ms = 0.0
        i = 0
        while i < len(LATENCY_BOUNDS_MS) and ms > LATENCY_BOUNDS_MS[i]:
            i += 1
        self.counts[i] += 1
        self.count += 1
        self.max_ms = max(self.max_ms, ms)

    def merge(self, other: "Histogram") -> None:
        for i, n in enumerate(other.counts):
            self.counts[i] += n
        self.count += other.count
        self.max_ms = max(self.max_ms, other.max_ms)

    def percentile(self, q: float) -> float | None:
        if self.count == 0:
            return None
        rank = max(1, math.ceil(q * self.count))
        seen = 0
        for i, n in enumerate(self.counts):
            seen += n
            if seen >= rank:
                if i == len(LATENCY_BOUNDS_MS):
                    return self.max_ms
                return min(float(LATENCY_BOUNDS_MS[i]), self.max_ms)
        return self.max_ms  # pragma: no cover - counts always sum to count


@dataclass
class _Http:
    requests: int = 0
    client_errors: int = 0
    server_errors: int = 0
    latency: Histogram = field(default_factory=Histogram)

    def add(self, status: int, ms: float) -> None:
        self.requests += 1
        if 400 <= status < 500:
            self.client_errors += 1
        elif status >= 500:
            self.server_errors += 1
        self.latency.add(ms)

    def merge(self, other: "_Http") -> None:
        self.requests += other.requests
        self.client_errors += other.client_errors
        self.server_errors += other.server_errors
        self.latency.merge(other.latency)

    def view(self) -> dict[str, Any]:
        return {
            "requests": self.requests,
            "client_errors": self.client_errors,
            "server_errors": self.server_errors,
            "p50_ms": self.latency.percentile(0.5),
            "p95_ms": self.latency.percentile(0.95),
        }


@dataclass
class _Llm:
    calls: int = 0
    failures_by_code: dict[str, int] = field(default_factory=dict)
    tokens_in: int = 0
    tokens_out: int = 0
    billed_cost_usd: float = 0.0
    estimated_cost_usd: float = 0.0
    latency: Histogram = field(default_factory=Histogram)

    def merge(self, other: "_Llm") -> None:
        self.calls += other.calls
        for code, n in other.failures_by_code.items():
            self.failures_by_code[code] = self.failures_by_code.get(code, 0) + n
        self.tokens_in += other.tokens_in
        self.tokens_out += other.tokens_out
        self.billed_cost_usd += other.billed_cost_usd
        self.estimated_cost_usd += other.estimated_cost_usd
        self.latency.merge(other.latency)

    def view(self) -> dict[str, Any]:
        return {
            "calls": self.calls,
            "failures": sum(self.failures_by_code.values()),
            "failures_by_code": dict(sorted(self.failures_by_code.items())),
            "p50_ms": self.latency.percentile(0.5),
            "p95_ms": self.latency.percentile(0.95),
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "billed_cost_usd": round(self.billed_cost_usd, 8),
            "estimated_cost_usd": round(self.estimated_cost_usd, 8),
        }


@dataclass
class _Bucket:
    http: dict[tuple[str, str], _Http] = field(default_factory=dict)
    llm: dict[str, _Llm] = field(default_factory=dict)


class Metrics:
    def __init__(self, window_minutes: int = 60, clock: Callable[[], float] = time.time) -> None:
        self.window_minutes = window_minutes
        self._clock = clock
        self._lock = threading.Lock()
        self._started = clock()
        self._buckets: dict[int, _Bucket] = {}
        self._total = _Bucket()

    # --- recording ------------------------------------------------------------------------------

    def record_http(self, method: str, route: str, status: int, duration_ms: float) -> None:
        """`route` must be a route template (or `unmatched`), never a raw path."""
        upper = method.upper()
        key = (upper if upper in HTTP_METHODS else "OTHER", route)
        with self._lock:
            for bucket in (self._current(), self._total):
                bucket.http.setdefault(key, _Http()).add(status, duration_ms)

    def record_llm(
        self,
        feature: str,
        *,
        ok: bool,
        code: str | None,
        latency_ms: float,
        tokens_in: int,
        tokens_out: int,
        billed_cost_usd: float,
        estimated_cost_usd: float,
    ) -> None:
        name = feature if feature in LLM_FEATURES else "other"
        failure = None if ok else (code if code and _SLUG.fullmatch(code) else "other")
        with self._lock:
            for bucket in (self._current(), self._total):
                stats = bucket.llm.setdefault(name, _Llm())
                stats.calls += 1
                if failure is not None:
                    stats.failures_by_code[failure] = stats.failures_by_code.get(failure, 0) + 1
                stats.tokens_in += max(0, tokens_in)
                stats.tokens_out += max(0, tokens_out)
                stats.billed_cost_usd += max(0.0, billed_cost_usd)
                stats.estimated_cost_usd += max(0.0, estimated_cost_usd)
                stats.latency.add(latency_ms)

    # --- reading --------------------------------------------------------------------------------

    def uptime_s(self) -> float:
        return round(self._clock() - self._started, 1)

    def started_at(self) -> float:
        return self._started

    def bucket_count(self) -> int:
        with self._lock:
            self._prune(self._minute())
            return len(self._buckets)

    def snapshot(self) -> dict[str, Any]:
        """`{window, http: {window, since_start}, llm: {window, since_start}}`."""
        with self._lock:
            self._prune(self._minute())
            window = _Bucket()
            for bucket in self._buckets.values():
                _merge_into(window, bucket)
            total = _Bucket()
            _merge_into(total, self._total)
        return {
            "window": {"minutes": self.window_minutes, "bucket_seconds": 60},
            "http": {"window": _http_view(window), "since_start": _http_view(total)},
            "llm": {"window": _llm_view(window), "since_start": _llm_view(total)},
        }

    def reset(self) -> None:
        """Tests only: forget everything and restart the uptime clock."""
        with self._lock:
            self._buckets.clear()
            self._total = _Bucket()
            self._started = self._clock()

    # --- internals (caller holds the lock) --------------------------------------------------------

    def _minute(self) -> int:
        return int(self._clock() // 60)

    def _current(self) -> _Bucket:
        minute = self._minute()
        bucket = self._buckets.get(minute)
        if bucket is None:
            self._prune(minute)
            bucket = self._buckets[minute] = _Bucket()
        return bucket

    def _prune(self, minute: int) -> None:
        oldest = minute - self.window_minutes + 1
        for m in [m for m in self._buckets if m < oldest]:
            del self._buckets[m]


def _merge_into(target: _Bucket, source: _Bucket) -> None:
    for key, http in source.http.items():
        target.http.setdefault(key, _Http()).merge(http)
    for name, llm in source.llm.items():
        target.llm.setdefault(name, _Llm()).merge(llm)


def _http_view(bucket: _Bucket) -> dict[str, Any]:
    overall = _Http()
    routes = []
    for (method, route), stats in bucket.http.items():
        overall.merge(stats)
        routes.append({"method": method, "route": route, **stats.view()})
    routes.sort(key=lambda r: (-r["requests"], r["route"], r["method"]))
    return {**overall.view(), "routes": routes}


def _llm_view(bucket: _Bucket) -> dict[str, Any]:
    overall = _Llm()
    features = []
    for name in LLM_FEATURES:
        stats = bucket.llm.get(name)
        if stats is None:
            continue
        overall.merge(stats)
        features.append({"feature": name, **stats.view()})
    return {**overall.view(), "features": features}


metrics = Metrics()
