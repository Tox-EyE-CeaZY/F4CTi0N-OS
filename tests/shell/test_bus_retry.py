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


def test_message_handler_accepted_by_dbus_fast(qapp):
    # dbus-fast >= 5 rejects multi-parameter handlers; the old `lambda m, k=kind:` meant the
    # shell never connected to any bus ("Accounts unavailable" on first-time setup).
    import pytest
    dbus_aio = pytest.importorskip("dbus_fast.aio")
    from faction_shell import bus as busmod
    b = busmod.Bus(connect=False)
    async def check():
        mb = dbus_aio.MessageBus(bus_address="unix:path=/nonexistent")
        mb.add_message_handler(b._message_handler("system"))
        with pytest.raises(Exception):
            mb.add_message_handler(lambda m, k="system": None)   # the old handler
    asyncio.run(check())
