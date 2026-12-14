"""In-process operational counters (M5 S6, FR-13): percentile math, window rollover, totals since
start, thread safety and bounded labels. No ids or text ever become a label."""

import threading

import pytest

from app.core.metrics import LATENCY_BOUNDS_MS, Histogram, Metrics


class Clock:
    def __init__(self, t: float = 1_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


def metrics(clock: Clock | None = None, minutes: int = 60) -> Metrics:
    return Metrics(window_minutes=minutes, clock=clock or Clock())


# --- histogram percentiles ----------------------------------------------------------------------


def test_empty_histogram_has_no_percentiles() -> None:
    h = Histogram()
    assert (h.count, h.percentile(0.5), h.percentile(0.95)) == (0, None, None)


def test_percentile_is_the_upper_bound_of_the_bucket_holding_the_nearest_rank() -> None:
    h = Histogram()
    for ms in range(1, 101):  # 1..100 ms
        h.add(float(ms))
    # the 50th value (50 ms) sits in (30, 50]; the 95th (95 ms) in (75, 100]
    assert h.percentile(0.5) == 50
    assert h.percentile(0.95) == 100


def test_percentile_never_exceeds_the_largest_observation() -> None:
    h = Histogram()
    for ms in (12.0, 13.0, 14.0):
        h.add(ms)
    # bucket (10, 20] would say 20 ms, but nothing took longer than 14 ms
    assert h.percentile(0.95) == 14.0


def test_overflow_reports_the_largest_observation() -> None:
    h = Histogram()
    h.add(LATENCY_BOUNDS_MS[-1] * 3)
    assert h.percentile(0.5) == LATENCY_BOUNDS_MS[-1] * 3


def test_merge_adds_counts() -> None:
    a, b = Histogram(), Histogram()
    a.add(5.0)
    b.add(500.0)
    b.add(600.0)
    a.merge(b)
    assert a.count == 3 and a.percentile(0.95) == 600.0 and a.percentile(0.34) == 500


@pytest.mark.parametrize("bad", [-1.0, float("nan")])
def test_negative_or_nan_latency_is_clamped_to_zero(bad: float) -> None:
    h = Histogram()
    h.add(bad)
    assert h.count == 1 and h.percentile(0.5) == 0.0


# --- HTTP ----------------------------------------------------------------------------------------


def test_http_counts_errors_per_route_and_latency() -> None:
    m = metrics()
    for _ in range(3):
        m.record_http("GET", "/api/v1/things/{thing_id}", 200, 10.0)
    m.record_http("GET", "/api/v1/things/{thing_id}", 404, 4.0)
    m.record_http("POST", "/api/v1/things", 503, 900.0)

    snap = m.snapshot()["http"]
    assert snap["window"]["requests"] == 5
    assert (snap["window"]["client_errors"], snap["window"]["server_errors"]) == (1, 1)
    routes = {(r["method"], r["route"]): r for r in snap["window"]["routes"]}
    get = routes[("GET", "/api/v1/things/{thing_id}")]
    assert (get["requests"], get["client_errors"], get["server_errors"]) == (4, 1, 0)
    assert get["p50_ms"] == 10.0 and get["p95_ms"] == 10.0
    assert routes[("POST", "/api/v1/things")]["server_errors"] == 1
    # busiest first
    assert snap["window"]["routes"][0]["route"] == "/api/v1/things/{thing_id}"


def test_unknown_methods_are_one_label() -> None:
    m = metrics()
    m.record_http("BREW", "unmatched", 405, 1.0)
    m.record_http("get", "unmatched", 404, 1.0)
    methods = {r["method"] for r in m.snapshot()["http"]["window"]["routes"]}
    assert methods == {"OTHER", "GET"}


def test_window_rolls_over_but_totals_since_start_remain() -> None:
    clock = Clock()
    m = metrics(clock)
    m.record_http("GET", "/a", 200, 5.0)
    clock.advance(59 * 60)  # 59 minutes later: still inside the 60-minute window
    m.record_http("GET", "/a", 500, 5.0)
    assert m.snapshot()["http"]["window"]["requests"] == 2

    clock.advance(60)  # the first minute's bucket has left the window
    snap = m.snapshot()["http"]
    assert (snap["window"]["requests"], snap["window"]["server_errors"]) == (1, 1)
    assert snap["since_start"]["requests"] == 2

    clock.advance(3600)
    snap = m.snapshot()["http"]
    assert snap["window"]["requests"] == 0 and snap["window"]["routes"] == []
    assert snap["window"]["p50_ms"] is None
    assert snap["since_start"]["requests"] == 2
    assert snap["since_start"]["routes"][0]["requests"] == 2


def test_old_buckets_are_dropped_from_memory() -> None:
    clock = Clock()
    m = metrics(clock, minutes=5)
    for _ in range(20):
        m.record_http("GET", "/a", 200, 1.0)
        clock.advance(60)
    assert m.bucket_count() <= 5


def test_window_info() -> None:
    clock = Clock()
    m = metrics(clock, minutes=60)
    clock.advance(125)
    info = m.snapshot()["window"]
    assert info == {"minutes": 60, "bucket_seconds": 60}
    assert m.uptime_s() == 125


# --- LLM -----------------------------------------------------------------------------------------


def test_llm_calls_per_feature_with_failures_by_code_tokens_and_cost() -> None:
    m = metrics()
    m.record_llm(
        "plans", ok=True, code=None, latency_ms=1200.0, tokens_in=1000, tokens_out=500,
        billed_cost_usd=0.0, estimated_cost_usd=0.00045,
    )  # fmt: skip
    m.record_llm(
        "plans", ok=False, code="invalid_output", latency_ms=1300.0, tokens_in=900,
        tokens_out=400, billed_cost_usd=0.0, estimated_cost_usd=0.0004,
    )  # fmt: skip
    m.record_llm(
        "coach", ok=False, code="rate_limited", latency_ms=50.0, tokens_in=0, tokens_out=0,
        billed_cost_usd=0.0, estimated_cost_usd=0.0,
    )  # fmt: skip

    llm = m.snapshot()["llm"]["window"]
    assert (llm["calls"], llm["failures"]) == (3, 2)
    assert llm["failures_by_code"] == {"invalid_output": 1, "rate_limited": 1}
    assert (llm["tokens_in"], llm["tokens_out"]) == (1900, 900)
    assert llm["estimated_cost_usd"] == pytest.approx(0.00085)
    features = {f["feature"]: f for f in llm["features"]}
    assert set(features) == {"plans", "coach"}
    plans = features["plans"]
    assert (plans["calls"], plans["failures"], plans["tokens_in"]) == (2, 1, 1900)
    assert plans["p50_ms"] == 1300.0 and plans["p95_ms"] == 1300.0  # capped by the max
    assert features["coach"]["failures_by_code"] == {"rate_limited": 1}


def test_llm_labels_are_bounded() -> None:
    m = metrics()
    m.record_llm(
        "user typed this", ok=False, code="Provider said: <html>", latency_ms=1.0,
        tokens_in=0, tokens_out=0, billed_cost_usd=0.0, estimated_cost_usd=0.0,
    )  # fmt: skip
    llm = m.snapshot()["llm"]["window"]
    assert llm["features"][0]["feature"] == "other"
    assert llm["failures_by_code"] == {"other": 1}


# --- concurrency -------------------------------------------------------------------------------


def test_concurrent_records_are_all_counted() -> None:
    m = metrics()

    def work() -> None:
        for i in range(1000):
            m.record_http("GET", "/a", 500 if i % 10 == 0 else 200, 3.0)

    threads = [threading.Thread(target=work) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    window = m.snapshot()["http"]["window"]
    assert (window["requests"], window["server_errors"]) == (8000, 800)
