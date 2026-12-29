"""Turn what the user typed into a local folder, or fail with a clear message.

Accepts an https URL, an "owner/repo" GitHub slug, or a local folder.
It never substitutes a different repository.
"""

import hashlib
import subprocess
from pathlib import Path

CACHE_DIR = Path("eval_repos")


class RepoSourceError(ValueError):
    pass


def _git(*args: str) -> None:
    try:
        subprocess.run(["git", *args], check=True, capture_output=True, text=True, timeout=600)
    except FileNotFoundError:
        raise RepoSourceError("Git is not installed.")
    except subprocess.TimeoutExpired:
        raise RepoSourceError("Git took too long. Clone the repository yourself and enter the folder path.")
    except subprocess.CalledProcessError as exc:
        lines = (exc.stderr or "").strip().splitlines()
        raise RepoSourceError(f"Git failed: {lines[-1] if lines else 'unknown error'}")


def cache_path(url: str) -> Path:
    """One folder per URL, so two repositories with the same name never collide."""
    name = url.rstrip("/").split("/")[-1].removesuffix(".git") or "repo"
    return CACHE_DIR / f"{name}-{hashlib.sha256(url.encode()).hexdigest()[:8]}"


def clone_or_update(url: str, dest: Path) -> Path:
    if (dest / ".git").is_dir():
        # The cache belongs to DevLensX, so it is safe to move it to the latest commit.
        _git("-C", str(dest), "fetch", "--depth", "1", "origin", "HEAD")
        _git("-C", str(dest), "reset", "--hard", "FETCH_HEAD")
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        _git("clone", "--depth", "1", "--", url, str(dest))
    return dest


def resolve_repo(source: str) -> str:
    text = (source or "").strip()
    if not text:
        raise RepoSourceError("Enter a repository URL, owner/repo or folder path.")
    if text.startswith("https://"):
        url = text.rstrip("/")
        return str(clone_or_update(url, cache_path(url)))
    if "://" in text or text.startswith("git@"):
        raise RepoSourceError("Only https:// repository URLs are supported.")

    local = Path(text).expanduser()
    if local.exists():
        if not local.is_dir():
            raise RepoSourceError(f"Not a folder: {text}")
        resolved = local.resolve()
        if resolved in (Path(resolved.anchor), Path.home().resolve()):
            raise RepoSourceError("Choose a project folder, not the whole disk or home folder.")
        if not any(local.iterdir()):
            raise RepoSourceError(f"Folder is empty: {text}")
        return str(local)

    parts = text.rstrip("/").split("/")
    if len(parts) == 2 and all(p and p[0] not in ".-" and "\\" not in p and ":" not in p for p in parts):
        url = f"https://github.com/{parts[0]}/{parts[1].removesuffix('.git')}"
        return str(clone_or_update(url, cache_path(url)))
    raise RepoSourceError(f"Repository not found: {text}")
