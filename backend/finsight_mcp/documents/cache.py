"""File cache: PDFs for 24 hours, extracted text for 30 days since last use, web pages for 24 hours."""

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

HOUR = 3600
LIFETIMES = {"pdf": 24 * HOUR, "text": 30 * 24 * HOUR, "web": 24 * HOUR}
SUFFIX = {"pdf": ".pdf", "text": ".json", "web": ".json"}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Cache:
    def __init__(self, root: Path, max_bytes: int = 2 * 1024**3):
        self.root, self.max_bytes = root, max_bytes

    def path(self, kind: str, key: str) -> Path:
        return self.root / kind / (key + SUFFIX[kind])

    def get(self, kind: str, key: str) -> bytes | None:
        path = self.path(kind, key)
        try:
            if time.time() - path.stat().st_mtime > LIFETIMES[kind]:
                return None
            if kind == "text":  # text lives 30 days since last use, the others since download
                os.utime(path)
            return path.read_bytes()
        except FileNotFoundError:
            return None

    def put(self, kind: str, key: str, data: bytes) -> Path:
        path = self.path(kind, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(f"{path.name}.{os.getpid()}.{time.monotonic_ns()}.tmp")
        temp.write_bytes(data)
        temp.replace(path)
        return path

    def get_json(self, kind: str, key: str) -> Any | None:
        data = self.get(kind, key)
        return json.loads(data) if data is not None else None

    def put_json(self, kind: str, key: str, value: Any) -> None:
        self.put(kind, key, json.dumps(value, ensure_ascii=False).encode())

    def cleanup(self) -> int:
        """Delete expired files, then the least recently used ones over the size limit."""
        removed, kept = 0, []
        for kind, lifetime in LIFETIMES.items():
            folder = self.root / kind
            for path in folder.iterdir() if folder.exists() else []:
                stat = path.stat()
                if time.time() - stat.st_mtime > lifetime:
                    path.unlink(missing_ok=True)
                    removed += 1
                else:
                    kept.append((stat.st_mtime, stat.st_size, path))
        total = sum(size for _, size, _ in kept)
        for _, size, path in sorted(kept, key=lambda k: k[0]):
            if total <= self.max_bytes:
                break
            path.unlink(missing_ok=True)
            total, removed = total - size, removed + 1
        return removed
