"""The shell must keep trying the system bus if the first connect misses (slow first boot)."""
import asyncio


def test_keep_trying_until_connected(qapp, monkeypatch):
    from faction_shell import bus as busmod
    monkeypatch.setattr(busmod, "RETRY_MIN_S", 0.001)
    b = busmod.Bus(connect=False)
    tries = []

    async def fake_connect(kind, bus_type):
        tries.append(kind)
        if len(tries) < 3:
            raise TimeoutError()
        b._buses[kind] = object()

    b._connect = fake_connect
    loop = asyncio.new_event_loop()
    try:
        assert loop.run_until_complete(b._try_connect("system", None, 1.0)) is False
        assert "system" not in b._buses
        loop.run_until_complete(asyncio.wait_for(b._keep_trying("system", None), 2.0))
    finally:
        loop.close()
    assert "system" in b._buses and len(tries) == 3
