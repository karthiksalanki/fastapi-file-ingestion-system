"""Local copy of the bucket, used to reconstruct the website for rendering."""

import os
import tempfile
from pathlib import Path, PurePosixPath


def is_safe_key(key: str) -> bool:
    """Reject keys that could escape the workspace or are not files."""
    if not key or key.startswith("/") or key.endswith("/"):
        return False
    if "\\" in key or "\x00" in key or ":" in key:
        return False
    return all(part not in ("", ".", "..") for part in key.split("/"))


class Mirror:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, key: str) -> Path:
        if not is_safe_key(key):
            raise ValueError(f"Unsafe object key: {key!r}")
        target = (self.root / PurePosixPath(key)).resolve()
        if not target.is_relative_to(self.root):
            raise ValueError(f"Object key escapes workspace: {key!r}")
        return target

    def exists(self, key: str) -> bool:
        return is_safe_key(key) and self.path(key).is_file()

    def write(self, key: str, data: bytes) -> None:
        """Atomic write: readers never see a half-written file."""
        target = self.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(dir=target.parent, suffix=".part")
        try:
            with os.fdopen(handle, "wb") as temp_file:
                temp_file.write(data)
            os.replace(temp_name, target)
        finally:
            Path(temp_name).unlink(missing_ok=True)

    def remove(self, key: str) -> None:
        if is_safe_key(key):
            self.path(key).unlink(missing_ok=True)

    def read_text(self, key: str) -> str | None:
        if not self.exists(key):
            return None
        return self.path(key).read_text(encoding="utf-8", errors="replace")
