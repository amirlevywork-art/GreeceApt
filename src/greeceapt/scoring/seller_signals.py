"""
Display-only negotiation signals (never part of the ranking).

* price_cut_pct — how far the asking price is below the publisher's earlier price
  (Spitogatos ``price_pre_reduction``);
* days_on_market — days since the earliest known publication (merged across duplicate ads),
  relative to the run's explicit ``as_of`` (``listing_filters.on_market_too_long`` judges it).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Mapping



@dataclass(frozen=True)
class SellerSignals:
    price_cut_pct: float | None
    days_on_market: int | None
    first_published: str | None = None   # ISO date of the flat's earliest advertisement


def _number(value: object) -> float | None:
    try:
        number = float(str(value))
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _date(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def seller_signals(listing: Mapping[str, object], *, as_of: date) -> SellerSignals:
    price, before = _number(listing.get("price_eur")), _number(listing.get("price_pre_reduction"))
    cut = (before - price) / before * 100 if price and before and before > price else None

    published = _date(listing.get("earliest_publication_date")) or _date(listing.get("publication_date"))
    days = (as_of - published).days if published and published <= as_of else None

    return SellerSignals(cut, days, published.isoformat() if published else None)
