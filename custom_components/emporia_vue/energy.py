"""Count energy from the usage that the app reports."""

from __future__ import annotations

from typing import Any, NamedTuple

# Channels that the Emporia API adds to those of the circuits.
_COMPUTED_CHANNELS = {"Balance", "TotalUsage", "MainsFromGrid", "MainsToGrid"}

# If the last sample is older than this and the day has changed, the day's usage
# is new even if it exceeds the last sample.
_LONG_GAP = 3600


class DaySample(NamedTuple):
    """The last usage since midnight that was counted."""

    day: str
    value: float
    timestamp: float


def count_day_usage(
    last: DaySample | None, day: str, value: float, timestamp: float
) -> tuple[float, DaySample | None]:
    """Return the energy used since the last sample, and the new last sample.

    value is the energy used since midnight. As the difference between samples is
    counted, it doesn't matter how often the app polls, whether a snapshot is
    missed or received twice, or whether Home Assistant was down for a while.
    """
    # Also reported for missing data. If it is right, there is nothing to count,
    # and the next value is compared with the last sample.
    if value == 0:
        return 0.0, last
    if last is None:
        return 0.0, DaySample(day, value, timestamp)

    if day != last.day:
        restarted = abs(value) < abs(last.value)
        if restarted or timestamp - last.timestamp > _LONG_GAP:
            return max(0.0, value), DaySample(day, value, timestamp)
        # Just after midnight, the API may still report the previous day.
        day = last.day

    # The usage decreases while solar panels export energy.
    return max(0.0, value - last.value), DaySample(day, value, timestamp)


def device_usage(channels: dict[str, float]) -> float:
    """Return the usage of a device from that of its channels.

    The mains are measured, and named after their phases ("1,2,3"). The sum of the
    circuits differs from them, so it is only used for devices without mains.
    """
    mains = [usage for num, usage in channels.items() if "," in num]
    if mains:
        return sum(mains)
    return sum(
        usage for num, usage in channels.items() if num not in _COMPUTED_CHANNELS
    )


def usage_by_device(usage: dict[str, Any] | None) -> dict[int, dict[str, float]]:
    """Return the usage per channel number, per device GID."""
    result: dict[int, dict[str, float]] = {}
    devices = ((usage or {}).get("deviceListUsages") or {}).get("devices")
    for device in devices or []:
        if (gid := device.get("deviceGid")) is None:
            continue
        channels = result.setdefault(int(gid), {})
        for channel in device.get("channelUsages") or []:
            try:
                value = float(channel.get("usage") or 0)
            except (TypeError, ValueError):
                continue
            channels[str(channel.get("channelNum") or "")] = value
    return result
