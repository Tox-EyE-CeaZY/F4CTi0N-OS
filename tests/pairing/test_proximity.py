from faction.pairing.proximity import RssiTracker, estimate_distance_m


def test_median_rejects_spike():
    t = RssiTracker()
    for i, r in enumerate([-80, -79, -30, -81]):
        t.add(r, now=i * 0.5)
    assert t.value(now=2) == -79
    assert not t.is_near(-60, now=2)


def test_needs_min_samples_and_window():
    t = RssiTracker(window_s=4)
    t.add(-40, now=0)
    t.add(-42, now=1)
    assert not t.is_near(-60, now=1)
    t.add(-41, now=2)
    assert t.is_near(-60, now=2)
    assert not t.is_near(-60, now=10)  # samples aged out


def test_distance_monotonic():
    assert estimate_distance_m(-50) < estimate_distance_m(-70)
