"""
DevLensX GitNexus Integration Client (Optional Interoperability Adapter)

Provides a fail-closed, list-based subprocess wrapper around the GitNexus CLI
(https://github.com/abhigyanpatwari/GitNexus — Tree-sitter + LadybugDB + MCP).

Complements DevLensX's snapshot-bound ClaimVerifier and architectural governance:
GitNexus provides external graph/call-chain context; DevLensX remains the
authoritative deterministic verification boundary.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional


class GitNexusClient:
    """Thin, safe, fail-closed adapter for the GitNexus CLI."""

    def __init__(self, timeout_seconds: int = 120):
        self.timeout_seconds = timeout_seconds

    @staticmethod
    def resolve_binary() -> Optional[str]:
        return shutil.which("gitnexus") or shutil.which("gitnexus.cmd")

    def is_installed(self) -> bool:
        return self.resolve_binary() is not None

    def version(self) -> Optional[str]:
        bin_path = self.resolve_binary()
        if not bin_path:
            return None
        try:
            proc = subprocess.run([bin_path, "--version"], capture_output=True, text=True, timeout=10)
            if proc.returncode == 0:
                return proc.stdout.strip().splitlines()[0].strip()
        except Exception:
            pass
        return None

    def index_status(self, repo_path: str) -> Dict[str, Any]:
        """Checks whether a GitNexus index (.gitnexus/) exists for repo_path."""
        root = Path(repo_path).resolve()
        index_dir = root / ".gitnexus"
        return {
            "installed": self.is_installed(),
            "repo_path": str(root),
            "indexed": index_dir.is_dir(),
            "index_dir": str(index_dir) if index_dir.is_dir() else None,
        }

    def _run(self, args: List[str], cwd: Optional[str] = None, timeout: Optional[int] = None) -> Dict[str, Any]:
        bin_path = self.resolve_binary()
        if not bin_path:
            return {
                "status": "NOT_INSTALLED",
                "source": "gitnexus",
                "error": "GitNexus CLI not installed. Install with: npm install -g gitnexus",
            }
        try:
            proc = subprocess.run(
                [bin_path, *args],
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=timeout or self.timeout_seconds,
            )
            if proc.returncode == 0:
                return {
                    "status": "SUCCESS",
                    "source": "gitnexus",
                    "command": args[0] if args else "",
                    "output": proc.stdout.strip(),
                }
            return {
                "status": "ERROR",
                "source": "gitnexus",
                "command": args[0] if args else "",
                "returncode": proc.returncode,
                "error": (proc.stderr or proc.stdout).strip()[:1000],
            }
        except subprocess.TimeoutExpired:
            return {
                "status": "TIMEOUT",
                "source": "gitnexus",
                "command": args[0] if args else "",
                "error": f"GitNexus command timed out after {timeout or self.timeout_seconds}s.",
            }
        except Exception as exc:
            return {
                "status": "ERROR",
                "source": "gitnexus",
                "command": args[0] if args else "",
                "error": str(exc),
            }

    def analyze(self, repo_path: str) -> Dict[str, Any]:
        """Builds or refreshes the local .gitnexus knowledge graph index."""
        root = Path(repo_path).resolve()
        if not root.is_dir():
            return {"status": "ERROR", "source": "gitnexus", "error": f"Repository path not found: {root}"}
        return self._run(["analyze"], cwd=str(root))

    def query(self, repo_path: str, question: str) -> Dict[str, Any]:
        """Runs a read-only GitNexus hybrid query against an indexed repository."""
        root = Path(repo_path).resolve()
        if not (root / ".gitnexus").is_dir():
            return {"status": "NOT_INDEXED", "source": "gitnexus", "error": "No .gitnexus/ index found. Run analyze() first."}
        return self._run(["query", question], cwd=str(root), timeout=30)

    def impact(self, repo_path: str, symbol: str) -> Dict[str, Any]:
        """Runs a read-only GitNexus blast-radius/impact check for a symbol."""
        root = Path(repo_path).resolve()
        if not (root / ".gitnexus").is_dir():
            return {"status": "NOT_INDEXED", "source": "gitnexus", "error": "No .gitnexus/ index found. Run analyze() first."}
        return self._run(["impact", symbol], cwd=str(root), timeout=30)

    def mcp_config_snippet(self) -> Dict[str, Any]:
        """Returns a ready-to-use MCP client configuration entry for GitNexus."""
        return {
            "gitnexus": {
                "command": "cmd" if shutil.which("cmd") else "npx",
                "args": (["/c", "npx", "-y", "gitnexus@latest", "mcp"] if shutil.which("cmd") else ["-y", "gitnexus@latest", "mcp"]),
            }
        }
