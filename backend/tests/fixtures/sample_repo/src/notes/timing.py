"""Measure how long functions take."""

import functools
import time

SLOW_SECONDS = 0.5


def timed(func):
    """Report calls that are slower than SLOW_SECONDS."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        start = time.perf_counter()
        try:
            return func(*args, **kwargs)
        finally:
            elapsed = time.perf_counter() - start
            if elapsed > SLOW_SECONDS:
                report(func.__name__, elapsed)

    return wrapper


def report(name, elapsed):
    print(f"{name} took {elapsed:.2f}s")
