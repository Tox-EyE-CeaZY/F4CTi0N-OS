from faction.session import power

def test_set_restore_refused_on_non_apple(monkeypatch, tmp_path):
    monkeypatch.setattr(power, "FLAG", tmp_path / "power-restore")
    monkeypatch.setattr(power, "is_apple", lambda: False)
    assert power.set_restore(True) is False
    assert not (tmp_path / "power-restore").exists()

def test_set_restore_on_off(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(power, "FLAG", tmp_path / "power-restore")
    monkeypatch.setattr(power, "is_apple", lambda: True)
    monkeypatch.setattr(power.subprocess, "run", lambda *a, **k: calls.append(a[0]))
    assert power.set_restore(True) is True
    assert power.set_restore(False) is False
    assert [c[-1] for c in calls] == ["apply", "revert"]
