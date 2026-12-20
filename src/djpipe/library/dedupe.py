"""Duplicate detection and best-copy selection (PRD Phase 1, step 2).

Three independent signals put two files in the same group:
  * identical bytes (content hash)
  * same normalised artist/title AND duration within tolerance
  * chromaprint similarity above threshold AND duration within tolerance

Within each group the highest quality copy wins; the rest are marked DUPLICATE.
"""

from __future__ import annotations

from collections import defaultdict

from djpipe.core.config import DedupeConfig
from djpipe.core.models import TrackRecord, Verdict
from djpipe.library import fingerprint
from djpipe.library.metadata import normalise_key


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def quality_score(r: TrackRecord) -> tuple:
    """Higher is better. Measured audio beats container claims."""
    a, m = r.analysis, r.meta
    not_rejected = r.verdict not in (Verdict.LOW_QUALITY, Verdict.ERROR, Verdict.SKIPPED)
    return (
        not_rejected,
        round((a.spectral_ceiling_hz or 0) / 500),  # 500 Hz buckets: ignore noise-level diffs
        m.is_lossless,
        m.bitrate_kbps or 0,
        m.sample_rate or 0,
        r.size_bytes,
    )


def _close(a: TrackRecord, b: TrackRecord, tol: float) -> bool:
    da, db = a.meta.duration_s, b.meta.duration_s
    return da is not None and db is not None and abs(da - db) <= tol


def find_groups(records: list[TrackRecord], cfg: DedupeConfig) -> list[list[int]]:
    n = len(records)
    uf = _UnionFind(n)

    by_hash: dict[str, list[int]] = defaultdict(list)
    by_name: dict[str, list[int]] = defaultdict(list)
    for i, r in enumerate(records):
        if r.content_hash:
            by_hash[r.content_hash].append(i)
        key = normalise_key(r.meta.artist, r.meta.title)
        if key:
            by_name[key].append(i)

    for idx in by_hash.values():
        for j in idx[1:]:
            uf.union(idx[0], j)
    for idx in by_name.values():
        for x in range(len(idx)):
            for y in range(x + 1, len(idx)):
                if _close(records[idx[x]], records[idx[y]], cfg.duration_tolerance_s):
                    uf.union(idx[x], idx[y])

    # Fingerprint pass: only compare tracks whose durations are within tolerance
    fp = sorted(
        (i for i, r in enumerate(records) if r.fingerprint and r.meta.duration_s),
        key=lambda i: records[i].meta.duration_s,
    )
    for x, i in enumerate(fp):
        for j in fp[x + 1 :]:
            if records[j].meta.duration_s - records[i].meta.duration_s > cfg.duration_tolerance_s:
                break
            if uf.find(i) == uf.find(j):
                continue
            sim = fingerprint.similarity(records[i].fingerprint, records[j].fingerprint)
            if sim >= cfg.fingerprint_similarity:
                uf.union(i, j)

    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        groups[uf.find(i)].append(i)
    return [g for g in groups.values() if len(g) > 1]


def resolve(records: list[TrackRecord], cfg: DedupeConfig) -> int:
    """Mark losers as DUPLICATE in place. Returns number of duplicates found."""
    dupes = 0
    for group in find_groups(records, cfg):
        ranked = sorted(group, key=lambda i: quality_score(records[i]), reverse=True)
        keeper = records[ranked[0]]
        for i in ranked[1:]:
            loser = records[i]
            loser.verdict = Verdict.DUPLICATE
            loser.duplicate_of = keeper.path
            loser.needs_ableton = False
            loser.needs_master = False
            loser.reasons.append(f"duplicate of {keeper.path.name}")
            dupes += 1
    return dupes
