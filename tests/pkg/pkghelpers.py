"""Shared helpers for tests/pkg (unique module name: other test dirs have their own conftest)."""
import json
import subprocess
import zipfile
from pathlib import Path


class FakeRunner:
    def __init__(self):
        self.calls = []
        self.tools = {"flatpak", "waydroid", "gdbus", "chromium-browser"}
        self.flatpaks, self.android = set(), set()
        self.spawned = []

    def which(self, name):
        return f"/usr/bin/{name}" if name in self.tools else None

    def run(self, cmd, timeout=0):
        self.calls.append(cmd)
        out = ""
        if cmd[:2] == ["flatpak", "list"]:
            out = "\n".join(sorted(self.flatpaks))
        elif cmd[:2] == ["flatpak", "install"]:
            self.flatpaks.add("org.example.Bundle" if "--bundle" in cmd else cmd[-1])
        elif cmd[:3] == ["waydroid", "app", "list"]:
            out = "\n".join(f"Name: x\npackageName: {p}" for p in sorted(self.android))
        elif cmd[:3] == ["waydroid", "app", "install"]:
            self.android.add("com.example.tv")
        return subprocess.CompletedProcess(cmd, 0, out, "")

    stream_lines = ("Installing 1/2…", "Installing 1/2… ██████          50%  1.2 MB/s  00:10",
                    "Installing 2/2…", "Installing 2/2… ████████████   100%  3.0 MB/s")

    def stream(self, cmd, on_line, timeout=0, env=None):
        """Progress lines as flatpak prints them on a pipe, then the same result as run()."""
        r = self.run(cmd, timeout)
        if r.returncode == 0:
            for line in self.stream_lines:
                on_line(line)
        return r

    def spawn(self, cmd, env, cwd=None):
        self.spawned.append((cmd, env, cwd))

        class P:
            pid = 999999

            def wait(self):
                return 0
        return P()


def make_pkg(path: Path, manifest: dict, files: dict | None = None, prefix: str = "", mode: int = 0o644,
             outer: zipfile.ZipFile | None = None) -> Path:
    files = dict(files or {})
    files.setdefault("faction.json", json.dumps(manifest))
    with zipfile.ZipFile(path, "a" if path.exists() else "w") as zf:
        for name, data in files.items():
            info = zipfile.ZipInfo(prefix + name)
            m = 0o755 if name.endswith((".sh", ".py")) or name == manifest.get("entry") else mode
            info.external_attr = (0o100000 | m) << 16
            zf.writestr(info, data)
    return path


WEB = {"id": "io.github.alice.tube", "name": "Tube", "version": "1.0.0", "type": "web",
       "entry": "index.html", "input": ["dpad", "keyboard"],
       "update": {"type": "github", "repo": "alice/tube"}}
