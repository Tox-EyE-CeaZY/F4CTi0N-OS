"""Grid/list delegates that wrap a Card must be FocusScopes: with a plain Item the delegate
root takes the key focus, so the Card never highlights or gets Select (Apps/Games tabs)."""
import re
from pathlib import Path

QML = Path(__file__).resolve().parents[2] / "shell" / "qml" / "Faction"


def test_card_delegates_are_focus_scopes():
    for f in QML.glob("*.qml"):
        text = f.read_text()
        for m in re.finditer(r"delegate:\s*(\w+)\s*\{", text):
            body = text[m.end():m.end() + 400]
            if re.search(r"\bCard\s*\{", body.split("delegate:")[0]):
                assert m.group(1) == "FocusScope", f"{f.name}: Card delegate is a {m.group(1)}"
