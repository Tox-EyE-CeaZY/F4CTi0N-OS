import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import pytest  # noqa: E402

from faction.remote.backend import InputBackend  # noqa: E402


class RecordingBackend(InputBackend):
    def __init__(self):
        self.calls = []

    async def action(self, a): self.calls.append(("action", a))
    async def text(self, s): self.calls.append(("text", s))
    async def key(self, k): self.calls.append(("key", k))
    async def pointer(self, dx, dy): self.calls.append(("pointer", dx, dy))
    async def click(self, b): self.calls.append(("click", b))
    async def scroll(self, dx, dy): self.calls.append(("scroll", dx, dy))


@pytest.fixture
def backend():
    return RecordingBackend()

