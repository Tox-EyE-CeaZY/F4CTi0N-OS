"""Steady pointer motion from a touch surface. Pure logic, clock passed in.

A touch surface reports positions at its own rate (the gen-1 Siri Remote: 100 Hz, stamped by the
remote's own clock), and Bluetooth delivers them in bursts: two reports in one connection event,
then a 20 ms gap. Moving the cursor once per report therefore stutters twice over: the display
(60 Hz) gets one report in some frames and two in others, and every late report shows up as a
hitch followed by a jump.

The resampler fixes both. Each sample gets a time on the host clock (from the device's own
timestamp when it has one, else its arrival time); the cursor then follows the finger's path
played back a short delay behind, interpolated at a fixed output rate. The delay adapts to the
link: one report interval plus how late most reports arrive (p90), so a clean link costs about
10 ms of lag and a bursty one a little more, never above MAX_DELAY.
"""
from __future__ import annotations

from collections import deque

OUT_HZ = 120.0           # output steps per second: two per 60 Hz frame keeps per-frame motion even
DEFAULT_INTERVAL = 0.010
MAX_DELAY = 0.050
DRIFT = 2e-4             # the device clock may run slower than ours: let the offset creep up
LATE_PCT = 0.90


class TouchResampler:
    def __init__(self):
        self.offset: float | None = None      # host time - device time, minimum seen
        self.last_ts: float | None = None
        self.late: deque[float] = deque(maxlen=200)      # how late each sample arrived (s)
        self.gaps: deque[float] = deque(maxlen=64)       # time between samples (s)
        self.q: deque[tuple[float, float, float]] = deque()   # (host time, x, y)
        self.pos: tuple[float, float] | None = None      # last position handed out

    # ---------------------------------------------------------------- input
    def add(self, x: float, y: float, now: float, ts: float | None = None) -> None:
        """A position sample. ts is the device's own timestamp in seconds, if it has one."""
        if ts is None:
            t = now
        else:
            if self.last_ts is not None and self.offset is not None and ts > self.last_ts:
                self.offset = min(self.offset + (ts - self.last_ts) * DRIFT, now - ts)
            else:                       # first sample, or the device clock jumped back / stood still
                self.offset = now - ts
            self.last_ts = ts
            t = ts + self.offset
        if self.q:
            t = max(t, self.q[-1][0])
            gap = t - self.q[-1][0]
            if 0 < gap < 0.1:
                self.gaps.append(gap)
        self.late.append(max(0.0, now - t))
        self.q.append((t, float(x), float(y)))
        if self.pos is None:
            self.pos = (float(x), float(y))

    # ---------------------------------------------------------------- output
    def interval(self) -> float:
        if not self.gaps:
            return DEFAULT_INTERVAL
        g = sorted(self.gaps)
        return g[len(g) // 2]

    def delay(self) -> float:
        iv = self.interval()
        late = sorted(self.late)
        p = late[min(len(late) - 1, int(len(late) * LATE_PCT))] if late else 0.0
        return max(iv, min(MAX_DELAY, iv + p))

    def _at(self, r: float) -> tuple[float, float]:
        q = self.q
        while len(q) >= 2 and q[1][0] <= r:      # samples wholly in the past are done with
            q.popleft()
        t0, x0, y0 = q[0]
        if r <= t0 or len(q) == 1:
            return x0, y0
        t1, x1, y1 = q[1]
        f = (r - t0) / ((t1 - t0) or 1.0)
        return x0 + (x1 - x0) * f, y0 + (y1 - y0) * f

    def step(self, now: float) -> tuple[float, float]:
        """Motion since the last step, in surface units."""
        if not self.q or self.pos is None:
            return 0.0, 0.0
        x, y = self._at(now - self.delay())
        dx, dy = x - self.pos[0], y - self.pos[1]
        self.pos = (x, y)
        return dx, dy

    def flush(self) -> tuple[float, float]:
        """Jump to the newest sample (before a click, so it lands where the finger is)."""
        if not self.q or self.pos is None:
            return 0.0, 0.0
        _, x, y = self.q[-1]
        dx, dy = x - self.pos[0], y - self.pos[1]
        self.pos = (x, y)
        while len(self.q) > 1:
            self.q.popleft()
        return dx, dy

    def pending(self) -> bool:
        """Motion still to hand out."""
        if not self.q or self.pos is None:
            return False
        _, x, y = self.q[-1]
        return len(self.q) > 1 or (x, y) != self.pos

    def clear(self) -> None:
        """New touch: forget the path, keep what was learned about the link."""
        self.q.clear()
        self.pos = None
