"""
Merge-phase helpers for ``run_all``: the publication-date stale filter, the photo-hash cache and
listing photo fingerprinting. (Merging itself: ``opportunity_dedupe.merge_advertisements``.)
"""

from __future__ import annotations

import asyncio
import io
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

from greeceapt.storage import paths
from greeceapt.collect.fingerprints import PhotoFingerprint, fingerprint_image
from greeceapt.rules import MAX_DAYS_ON_MARKET

# ── Scrape output filters (Spitogatos) ───────────────────────────────────


def parse_publication_date_string(value: Any) -> datetime | None:
    """Parse ``publication_date`` text (``YYYY-MM-DD`` or ISO). Returns None if unknown."""
    if value is None:
        return None
    s = str(value).strip()
    if len(s) < 10:
        return None
    if s[4] == "-" and s[7] == "-":
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


# ── Merge / dedupe (run_all) ─────────────────────────────────────────────────

IMAGE_CONCURRENCY = 10
STALE_DAYS = MAX_DAYS_ON_MARKET   # an ad published longer ago is set aside (stale_listings.json)

_stale_cutoff_cache: dict[int, datetime] = {}


def publication_stale_cutoff_utc(days: int = STALE_DAYS) -> datetime:
    if days not in _stale_cutoff_cache:
        _stale_cutoff_cache[days] = datetime.now(timezone.utc) - timedelta(days=days)
    return _stale_cutoff_cache[days]


def parse_listing_publication_utc(listing: dict) -> datetime | None:
    return parse_publication_date_string(listing.get("publication_date"))


def is_listing_stale_by_publication(listing: dict, days: int = STALE_DAYS) -> bool:
    dt = parse_listing_publication_utc(listing)
    return dt is not None and dt < publication_stale_cutoff_utc(days)


def load_standalone_phash_cache(cache_json: Path | None = None) -> dict[str, PhotoFingerprint]:
    """Load legacy strings and versioned URL→fingerprint cache records."""
    path = cache_json if cache_json is not None else paths.PHASH_CACHE_JSON
    if not path.exists():
        return {}
    try:
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    cache: dict[str, PhotoFingerprint] = {}
    for url, value in data.items():
        fingerprint = PhotoFingerprint.from_json(value)
        if url and fingerprint is not None:
            cache[str(url)] = fingerprint
    return cache


def save_standalone_phash_cache(
    cache: dict[str, PhotoFingerprint | str],
    cache_json: Path | None = None,
) -> None:
    """Persist versioned records atomically so a wiped listing store costs no re-downloads."""
    path = cache_json if cache_json is not None else paths.PHASH_CACHE_JSON
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    serialized = {}
    for url, value in cache.items():
        fingerprint = value if isinstance(value, PhotoFingerprint) else PhotoFingerprint.from_json(value)
        if fingerprint is not None:
            serialized[url] = fingerprint.to_json()
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(serialized, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def load_url_hash_cache_from_listings_json(output_json: Path) -> dict[str, PhotoFingerprint]:
    """
    Build ``{photo_url: phash hex}`` for the merge.

    Seeded from the standalone cache (which outlives ``listings.json``), then
    overlaid with ``photo_url_hashes`` from an existing ``listings.json`` when present.
    """
    cache = load_standalone_phash_cache()
    if not output_json.exists():
        return cache
    try:
        with output_json.open(encoding="utf-8") as f:
            data = json.load(f)
        for listing in data:
            for url, h in (listing.get("photo_url_hashes") or {}).items():
                fingerprint = PhotoFingerprint.from_json(h)
                current = cache.get(url)
                if fingerprint is not None and (
                    current is None or fingerprint.is_complete_v2 or not current.is_complete_v2
                ):
                    cache[url] = fingerprint
            for url, value in (listing.get("photo_fingerprints") or {}).items():
                fingerprint = PhotoFingerprint.from_json(value)
                current = cache.get(url)
                if fingerprint is not None and (
                    current is None or fingerprint.is_complete_v2 or not current.is_complete_v2
                ):
                    cache[url] = fingerprint
    except Exception:
        return cache
    return cache


async def compute_listing_photo_fingerprints(
    photo_urls: list[str],
    url_cache: dict[str, PhotoFingerprint],
    sem: asyncio.Semaphore,
    client: httpx.AsyncClient,
) -> dict[str, PhotoFingerprint]:
    """Return complete v2 fingerprints, lazily upgrading full-only legacy entries."""
    result: dict[str, PhotoFingerprint] = {}
    to_download: list[str] = []
    for url in photo_urls:
        cached = url_cache.get(url)
        if cached is not None and cached.is_complete_v2:
            result[url] = cached
        else:
            to_download.append(url)

    async def _one(url: str) -> tuple[str, PhotoFingerprint | None]:
        async with sem:
            try:
                resp = await client.get(url, timeout=15.0)
                resp.raise_for_status()
                with Image.open(io.BytesIO(resp.content)) as image:
                    return url, fingerprint_image(image)
            except Exception:
                return url, None

    if to_download:
        downloads = await asyncio.gather(*(_one(u) for u in to_download))
        for url, fingerprint in downloads:
            if fingerprint is not None:
                result[url] = fingerprint
                url_cache[url] = fingerprint
    return result


