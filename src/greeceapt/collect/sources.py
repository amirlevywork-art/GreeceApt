"""Which collectors run: ``GREECEAPT_SOURCES`` (comma-separated), default all known (Spitogatos)."""

from __future__ import annotations

import os

KNOWN = ("spitogatos",)


def enabled_sources() -> tuple[str, ...]:
    raw = os.getenv("GREECEAPT_SOURCES", ",".join(KNOWN))
    wanted = {part.strip().lower() for part in raw.split(",") if part.strip()}
    return tuple(name for name in KNOWN if name in wanted)
