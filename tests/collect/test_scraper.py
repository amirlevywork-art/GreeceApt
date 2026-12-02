"""Tests for greeceapt.collect (imports and pure helpers; no live scrape)."""

from greeceapt.collect.scrape_spitogatos import SEARCH_API


def test_spitogatos_search_api_url():
    assert "spitogatos" in SEARCH_API.lower()


# ── Duplicate merge: price and area come from the same advertisement ──────────

from greeceapt.collect.opportunity_dedupe import merge_advertisements


def _fresh_listing(url, price, area):
    return {
        "url": url, "source": "spitogatos", "price_eur": price, "area_sqm": area,
        "publication_date": "2099-01-01", "photo_urls": [], "source_urls": [url],
    }


def test_merge_takes_price_and_area_together_from_the_cheaper_ad():
    kept = merge_advertisements([_fresh_listing("https://a/1", 52_000.0, 50.0),
                                 _fresh_listing("https://b/1", 50_000.0, 46.0)], keep_url="https://a/1")
    assert (kept["price_eur"], kept["area_sqm"]) == (50_000.0, 46.0)
    assert kept["url"] == "https://a/1"      # the database row of the kept ad stays


def test_merge_records_every_advertised_offer_once():
    kept = merge_advertisements([_fresh_listing("https://a/1", 52_000.0, 50.0),
                                 _fresh_listing("https://b/1", 50_000.0, 46.0),
                                 _fresh_listing("https://c/1", 55_000.0, 47.0)], keep_url="https://a/1")
    offers = {(o["url"], o["price_eur"], o["area_sqm"]) for o in kept["advertised_offers"]}
    assert offers == {
        ("https://a/1", 52_000.0, 50.0),
        ("https://b/1", 50_000.0, 46.0),
        ("https://c/1", 55_000.0, 47.0),
    }


def test_first_pass_merge_fills_a_blank_description_from_the_other_ad():
    """The first pass used to keep a blank Spitogatos description (24 flats, Nov 2026)."""
    blank = dict(_fresh_listing("https://a/1", 50_000.0, 46.0), description="")
    other = dict(_fresh_listing("https://b/1", 51_000.0, 46.0), description="Bright studio near the metro.")
    kept = merge_advertisements([blank, other], keep_url="https://a/1")
    assert kept["description"] == "Bright studio near the metro."
