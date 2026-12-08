"""Access control of the API: the rate limiter and the RATE_LIMIT setting."""

import pytest

from filinglens.api.security import SlidingWindowLimiter, parse_rate


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.mark.parametrize(
    ("text", "expected"),
    [("20/minute", (20, 60)), ("5/second", (5, 1)), (" 100 / hour ", (100, 3600)), ("", None)],
)
def test_parse_rate(text: str, expected: tuple[int, int] | None) -> None:
    assert parse_rate(text) == expected


@pytest.mark.parametrize("text", ["20", "0/minute", "-1/minute", "x/minute", "20/day", "20/"])
def test_parse_rate_rejects_nonsense(text: str) -> None:
    with pytest.raises(ValueError, match="RATE_LIMIT"):
        parse_rate(text)


def test_the_window_slides_and_says_when_to_retry() -> None:
    clock = Clock()
    limiter = SlidingWindowLimiter(2, 60, clock=clock)
    assert limiter.hit("a") is None
    clock.now += 20
    assert limiter.hit("a") is None
    assert limiter.hit("a") == pytest.approx(40)  # the first hit leaves the window in 40 s
    clock.now += 40
    assert limiter.hit("a") is None


def test_refused_requests_do_not_extend_the_block() -> None:
    clock = Clock()
    limiter = SlidingWindowLimiter(1, 60, clock=clock)
    limiter.hit("a")
    for _ in range(5):
        clock.now += 10
        assert limiter.hit("a") is not None
    clock.now += 10
    assert limiter.hit("a") is None


def test_clients_are_counted_separately_and_idle_ones_are_forgotten() -> None:
    clock = Clock()
    limiter = SlidingWindowLimiter(1, 60, clock=clock)
    assert limiter.hit("a") is None and limiter.hit("b") is None
    clock.now += 61
    limiter.hit("c")
    assert len(limiter) == 1
