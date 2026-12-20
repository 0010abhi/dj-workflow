"""Acoustic fingerprints via Chromaprint's fpcalc (optional dependency)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from djpipe.core import tools


def compute(path: Path, length_s: int = 120) -> list[int] | None:
    exe = tools.fpcalc()
    if not exe:
        return None
    proc = tools.run([exe, "-raw", "-json", "-length", str(length_s), str(path)], timeout=120)
    if proc.returncode != 0:
        return None
    try:
        return [int(x) for x in json.loads(proc.stdout)["fingerprint"]]
    except (ValueError, KeyError):
        return None


def similarity(a: list[int], b: list[int], max_offset: int = 80) -> float:
    """Best bitwise agreement (0..1) between two raw chromaprints over small time offsets.

    Each int is 32 bits of sub-band energy deltas for one ~0.124 s frame; two encodings of
    the same recording agree on ~90%+ of bits, unrelated tracks hover around 50%.
    """
    if not a or not b:
        return 0.0
    # fpcalc may emit signed or unsigned 32-bit values; normalise both to uint32
    fa = np.asarray(a, dtype=np.int64).astype(np.uint32)
    fb = np.asarray(b, dtype=np.int64).astype(np.uint32)
    best = 0.0
    for off in range(-max_offset, max_offset + 1):
        x, y = (fa[off:], fb) if off >= 0 else (fa, fb[-off:])
        n = min(len(x), len(y))
        if n < 50:
            continue
        diff = np.bitwise_xor(x[:n], y[:n])
        errors = np.unpackbits(diff.view(np.uint8)).sum()
        best = max(best, 1.0 - errors / (32.0 * n))
    return float(best)
