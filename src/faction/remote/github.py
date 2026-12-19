"""Normalize "install this app" links coming from phones / QR codes (docs/PACKAGE-FORMAT.md)."""
import re
from urllib.parse import parse_qs, unquote, urlsplit

PKG_EXT = (".faction", ".zip", ".flatpak", ".flatpakref", ".apk")
_NAME = r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,99})"
_SHORT = re.compile(rf"^({_NAME})/({_NAME})$")


def normalize_install_url(raw: str) -> str:
    """Return a canonical install source or raise ValueError.

    Accepts: ``owner/repo``, ``github.com/owner/repo[/anything]``, a GitHub release asset URL,
    ``faction://install?src=<url>``, or any https URL that points at a package file.
    Repos are returned as ``https://github.com/owner/repo`` (faction-pkg resolves the latest release).
    """
    s = (raw or "").strip()
    if not s or len(s) > 2048:
        raise ValueError("empty or too long")
    if s.lower().startswith("faction://"):
        q = parse_qs(urlsplit(s).query)
        src = q.get("src") or q.get("url")
        if not src:
            raise ValueError("faction:// link has no src")
        return normalize_install_url(unquote(src[0]))
    if s.lower().startswith(("github.com/", "www.github.com/")):
        s = "https://" + s
    m = _SHORT.match(s)
    if m:
        return _repo_url(m.group(1), m.group(2))
    u = urlsplit(s)
    if u.scheme != "https" or not u.hostname:
        raise ValueError("only https links are accepted")
    host = u.hostname.lower()
    parts = [p for p in u.path.split("/") if p]
    if host in ("github.com", "www.github.com"):
        if len(parts) < 2:
            raise ValueError("not a GitHub repository link")
        owner, repo = parts[0], parts[1]
        if not re.fullmatch(_NAME, owner) or not re.fullmatch(_NAME, repo):
            raise ValueError("bad GitHub owner/repo")
        if len(parts) >= 6 and parts[2] == "releases" and parts[3] == "download" \
                and parts[-1].lower().endswith(PKG_EXT):
            return f"https://github.com/{'/'.join(parts)}"
        return _repo_url(owner, repo)
    if u.path.lower().endswith(PKG_EXT):
        return s
    raise ValueError("not a GitHub repository or package link")


def _repo_url(owner: str, repo: str) -> str:
    if repo.lower().endswith(".git"):
        repo = repo[:-4]
    return f"https://github.com/{owner}/{repo}"
