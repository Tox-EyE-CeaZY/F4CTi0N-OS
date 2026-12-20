"""Live TV for F4CTi0N: Pluto TV channels and a live guide (docs/LIVETV.md).

Shell-facing API (blocking; call from a worker thread):
- guide(force=False) -> {fetched, channels:[{id, number, name, logo, category, summary,
                         programs:[{start, stop, title, episode, description, rating, genre, image, kind}]}],
                         categories:[str], error?}
- home_rows() -> [{id, title, style, items}]   "On now" row; [] until the guide was opened once
- player_argv(channel_id, channel_ids) -> argv  mpv on that channel; the rest are its CH+/CH- list
- remember(channel_id)                          recently watched channels lead the Home row
"""
from __future__ import annotations

from .core import guide, home_rows, player_argv, remember  # noqa: F401
from .pluto import PlutoClient, PlutoError, WEB_URL  # noqa: F401
