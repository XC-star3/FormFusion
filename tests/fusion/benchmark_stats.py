"""Shared statistics for the desktop benchmarks. No Fusion imports."""

import math
import statistics
from contextlib import contextmanager


def percentiles(values):
    ordered = sorted(values)
    if not ordered or not all(math.isfinite(v) and v >= 0 for v in ordered):
        raise ValueError("Expected finite, nonnegative benchmark samples")
    return {
        "p50": statistics.median(ordered),
        "p95": ordered[math.ceil(0.95 * len(ordered)) - 1],
        "p99": ordered[math.ceil(0.99 * len(ordered)) - 1],
    }


@contextmanager
def attempt(report):
    """Count one measured workload, including a failed final attempt."""
    report["attempts"] = report.get("attempts", 0) + 1
    report.setdefault("failures", 0)
    try:
        yield
    except BaseException:
        report["failures"] += 1
        raise
    finally:
        report["failure_rate"] = report["failures"] / report["attempts"]
