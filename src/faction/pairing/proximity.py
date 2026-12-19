"""RSSI smoothing and "is it next to the TV" decisions."""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from statistics import median


@dataclass
class RssiTracker:
    """Keeps recent RSSI samples; median of a short window rejects multipath spikes."""
    window_s: float = 4.0
    samples: deque = field(default_factory=lambda: deque(maxlen=16))

    def add(self, rssi: int, now: float | None = None) -> None:
        self.samples.append((time.monotonic() if now is None else now, int(rssi)))

    def _recent(self, now: float | None) -> list[int]:
        now = time.monotonic() if now is None else now
        return [r for t, r in self.samples if now - t <= self.window_s]

    def value(self, now: float | None = None) -> int | None:
        r = self._recent(now)
        return int(median(r)) if r else None

    def is_near(self, threshold: int, min_samples: int = 3, now: float | None = None) -> bool:
        """Near = at least ``min_samples`` recent readings and their median >= threshold."""
        r = self._recent(now)
        return len(r) >= min_samples and median(r) >= threshold


def estimate_distance_m(rssi: int, tx_power: int = -59, n: float = 2.5) -> float:
    """Rough log-distance estimate (tx_power = RSSI at 1 m). Display only."""
    return round(10 ** ((tx_power - rssi) / (10 * n)), 1)
