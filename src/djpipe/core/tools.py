"""Locate external binaries the pipeline depends on."""

from __future__ import annotations

import shutil
import subprocess
from functools import lru_cache


class MissingToolError(RuntimeError):
    pass


@lru_cache
def which(name: str) -> str | None:
    return shutil.which(name)


def require(name: str, hint: str) -> str:
    path = which(name)
    if not path:
        raise MissingToolError(f"'{name}' not found on PATH. {hint}")
    return path


def ffmpeg() -> str:
    return require("ffmpeg", "Install with: brew install ffmpeg")


def ffprobe() -> str:
    return require("ffprobe", "Install with: brew install ffmpeg")


def fpcalc() -> str | None:
    """Chromaprint is optional; dedupe falls back to metadata+duration without it."""
    return which("fpcalc")


def run(cmd: list[str], timeout: float = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
