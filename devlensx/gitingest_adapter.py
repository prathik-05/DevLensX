"""
DevLensX Controlled GitIngest Adapter (Phase 5 & Ingestion Support)
Wraps the official 'gitingest' Python package for high-fidelity repository text digest,
directory structure, and summary generation.
Guarantees local processing for private repositories without sending data externally.
"""

from __future__ import annotations
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("devlensx.gitingest")


class GitingestAdapter:
    """
    Controlled adapter around the gitingest library.
    Provides text digests, summaries, and directory trees, which feed into DevLensX's
    AST/Tree-sitter parser and evidence registry.
    """

    @staticmethod
    def is_available() -> bool:
        """Returns True if the gitingest Python package is installed and importable."""
        try:
            import gitingest
            return True
        except ImportError:
            return False

    @staticmethod
    def ingest_local(
        local_path: str | Path,
        max_file_size: int = 10 * 1024 * 1024,
        include_patterns: Optional[str | Set[str]] = None,
        exclude_patterns: Optional[str | Set[str]] = None,
    ) -> Dict[str, Any]:
        """
        Executes local repository ingestion using gitingest.
        Guarantees that private repository source is processed strictly locally.
        """
        p = Path(local_path).resolve()
        if not p.exists() or not p.is_dir():
            raise ValueError(f"Target repository directory does not exist: {p}")

        try:
            from gitingest import ingest

            # Call official gitingest.ingest callable
            summary, tree, content = ingest(
                source=str(p),
                max_file_size=max_file_size,
                include_patterns=include_patterns,
                exclude_patterns=exclude_patterns,
            )

            files = GitingestAdapter.parse_digest_files(content, base_path=p)

            return {
                "success": True,
                "summary": summary,
                "tree": tree,
                "digest": content,
                "file_count": len(files),
                "files": files,
                "source": "gitingest_local",
                "local_path": str(p),
            }
        except ImportError:
            logger.warning("gitingest package not installed. Using native DevLensX GitIngest fallback.")
            return {
                "success": False,
                "error": "gitingest library not available",
                "source": "native_fallback",
            }
        except Exception as e:
            logger.error("gitingest execution error: %s", e)
            return {
                "success": False,
                "error": str(e),
                "source": "gitingest_error",
            }

    @staticmethod
    def parse_digest_files(digest_text: str, base_path: Optional[Path] = None) -> List[Dict[str, Any]]:
        """
        Extracts structured file records from a Gitingest text digest format:
        ================================================
        File: path/to/file.ext
        ================================================
        <file contents>
        """
        files: List[Dict[str, Any]] = []
        if not digest_text:
            return files

        # Gitingest delimiter pattern
        pattern = re.compile(
            r'={40,}\s*\n(?:File:\s*)?([^\n\r=]+)\s*\n={40,}\s*\n',
            re.MULTILINE
        )

        matches = list(pattern.finditer(digest_text))
        for i, match in enumerate(matches):
            file_name = match.group(1).strip()
            start_pos = match.end()
            end_pos = matches[i + 1].start() if i + 1 < len(matches) else len(digest_text)
            file_content = digest_text[start_pos:end_pos].strip()

            line_count = len(file_content.splitlines())
            byte_size = len(file_content.encode("utf-8", errors="replace"))
            ext = Path(file_name).suffix.lower()

            files.append({
                "path": file_name,
                "content": file_content,
                "lines_count": line_count,
                "byte_size": byte_size,
                "extension": ext,
                "source_provenance": "gitingest_local_digest",
            })

        return files
