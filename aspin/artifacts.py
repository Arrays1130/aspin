from __future__ import annotations

from pathlib import Path

_MAX_ARTIFACT_FILES = 200
_MAX_ARTIFACT_BYTES = 500_000_000


def prune_artifact_dir(directory: Path, *, max_files: int = _MAX_ARTIFACT_FILES) -> None:
    """Keep newest artifact files and drop older ones when over max_files."""
    try:
        if not directory.is_dir():
            return
        entries = sorted(
            (path for path in directory.iterdir() if path.is_file()),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )
        total_bytes = sum(path.stat().st_size for path in entries)
        for path in entries[max_files:]:
            try:
                total_bytes -= path.stat().st_size
                path.unlink(missing_ok=True)
            except OSError:
                continue
        while total_bytes > _MAX_ARTIFACT_BYTES and entries:
            path = entries.pop()
            try:
                total_bytes -= path.stat().st_size
                path.unlink(missing_ok=True)
            except OSError:
                continue
    except OSError:
        return


def touch_artifact(path: Path) -> None:
    """Record a new artifact and prune its directory if needed."""
    prune_artifact_dir(path.parent)
