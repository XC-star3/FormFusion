"""Only numeric durations; Fusion's main thread runs one dispatch at a time."""

from contextlib import contextmanager
from time import perf_counter

totals = {}


@contextmanager
def measure(name):
    start = perf_counter()
    try:
        yield
    finally:
        totals[name] = totals.get(name, 0) + (perf_counter() - start) * 1000
