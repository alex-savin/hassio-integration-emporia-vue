"""Tests of the energy counting."""

import pytest

from custom_components.emporia_vue.energy import (
    DaySample,
    count_day_usage,
    device_usage,
    usage_by_device,
)

HOUR = 3600
D1, D2 = "2026-07-01", "2026-07-02"


def total(samples: list[tuple[str, float, float]]) -> float:
    """Return the energy counted for samples of (day, value, timestamp)."""
    energy = 0.0
    last: DaySample | None = None
    for day, value, timestamp in samples:
        added, last = count_day_usage(last, day, value, timestamp)
        energy += added
    return energy


@pytest.mark.parametrize(
    ("samples", "expected"),
    [
        pytest.param([(D1, 5, 0)], 0, id="first sample is the baseline"),
        pytest.param([(D1, 5, 0), (D1, 5.5, 60), (D1, 6, 120)], 1, id="increase"),
        pytest.param([(D1, 5, 0), (D1, 6, 60), (D1, 6, 60)], 1, id="repeated sample"),
        pytest.param([(D1, 5, 0), (D1, 9, 5 * HOUR)], 4, id="outage within a day"),
        pytest.param([(D1, 20, 0), (D2, 0.1, 60)], 0.1, id="midnight"),
        pytest.param(
            [(D1, 20, 0), (D2, 20.1, 60), (D2, 0.2, 120), (D2, 0.3, 180)],
            0.4,
            id="previous day still reported after midnight",
        ),
        pytest.param([(D1, 2, 0), (D2, 7, 20 * HOUR)], 7, id="outage over midnight"),
        pytest.param([(D1, 5, 0), (D1, 0, 60), (D1, 5.1, 120)], 0.1, id="missing data"),
        pytest.param(
            [(D1, 5, 0), (D1, 3, 60), (D1, 4, 120)], 1, id="import after solar export"
        ),
        pytest.param([(D1, 1, 0), (D1, -2, 60), (D2, -1, 120)], 0, id="only export"),
    ],
)
def test_count_day_usage(
    samples: list[tuple[str, float, float]], expected: float
) -> None:
    assert total(samples) == pytest.approx(expected)


def test_device_usage_prefers_mains() -> None:
    assert device_usage({"1,2,3": 5, "1": 4, "2": 3, "Balance": -2}) == 5


def test_device_usage_without_mains() -> None:
    assert device_usage({"1": 4, "2": 3, "Balance": 1, "TotalUsage": 8}) == 7


@pytest.mark.parametrize("usage", [None, {}, {"deviceListUsages": {"devices": None}}])
def test_usage_by_device_of_failed_call(usage: dict | None) -> None:
    assert usage_by_device(usage) == {}
