# Pre-vision skip and merged-flat policy — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** (1) Layer 1 stops spending ~100 s of vision-model time per flat on flats that scoring will leave unranked anyway for being on the market too long. (2) When several ads are merged into one flat, the flat takes the newest dates and is judged on the photos of its fullest ad plus only the *new* photos of the other ads, not on every agency's watermarked copy.

**Architecture:** One shared rule `on_market_too_long(listing, as_of)` in `scoring/listing_filters.py` is used both by scoring (as today) and by Layer 1, which drops matching rows from its work list before any download (they stay unscored and retryable). The second-pass merge `opportunity_dedupe._merge_group` gets the date and photo rules the first-pass merge (`collect/util.merge_duplicate_listing_into_kept`) already half-follows; `photo_fingerprints` stays the union of every ad, so duplicate detection keeps all its evidence.

**Tech Stack:** Python 3.14 (`venv/bin/python`), SQLite (JSON1 `json_extract`), pytest.

**Spec:** No separate spec. The decisions were made with the user on 2026-12-01 and are copied under Global Constraints.

## Measured motivation (2026-12-01, read-only on `data/`)

- `final_deals.db`: 406 flats unranked as `on_market_too_long`; 405 of them have a vision score (≈ 11 h of Layer 1 at ~100 s/flat). All 406 are detectable from their own DB row before Layer 1 (the row's `earliest_publication_date` from `raw_json`, else `publication_date`).
- 244 merged flats in `listings.json`. Their photo union holds 1,971 photos beyond the fullest member ad; 1,601 of those are watermarked copies (Hamming ≤ 10 on the full or centre pHash) of a photo the fullest ad already has, 370 (in 64 flats) are genuinely new photos.
- The vision service drops duplicates only at Hamming ≤ 4 (`vision/image_input.py:73`), while two agencies' watermarks put the same photo at 4–10. So today the model scores most copies again.
- The merged flat's `publication_date` is the cheapest ad's; in 28 of 239 merged flats another ad was published later.

## Global Constraints

- Interpreter: `venv/bin/python`. Full suite: `venv/bin/python -m pytest -q` (baseline 2026-12-01: **839 passed, 1 deselected**).
- Time on the market is still counted from the **oldest** ad (`earliest_publication_date` = min; `first_seen_at` = min). Agencies re-post ads, and counting from the newest would reset the clock. "Newest" applies only to the freshness dates.
- Merged-flat photos: the ad with the **most photos** first (the cheapest among equals), then each other ad's photo **unless** it is a copy of a photo already kept: Hamming distance `< NEAR_PHOTO_DISTANCE` (= 11, so ≤ 10) on the full or the centre hash. A photo without a fingerprint is kept, because it cannot be proven a copy. `photo_fingerprints` stays the union of all ads.
- The pre-vision skip uses only `on_market_too_long`. It never moves a row to `removed_listings`: the flat stays unscored, still reaches scoring, and is shown unranked with the same reason. A later change of `MAX_DAYS_ON_MARKET` brings it back to Layer 1 by itself.
- Do not modify `src/greeceapt/main.py`, which has the user's uncommitted work. Layer 1 takes `as_of=None` → `date.today()`, as Layer 0 already does.
- The working tree holds the user's uncommitted work. Stage **only** the files named in each task, never `git add -A` or `git add .`.
- Commit only after the user has said to (project rule). Ask once before Task 1 whether each task may be committed. If not, leave the changes unstaged and report.
- No network, no Ollama, no `./update`: the user runs `./update` themselves.

## File Structure

| File | Change | Responsibility |
|---|---|---|
| `src/greeceapt/scoring/listing_filters.py` | modify | owns the "too long on the market" rule (`on_market_too_long`) |
| `src/greeceapt/storage/db_conductor.py` | modify | `get_layer1_priority_rows` also returns the two publication dates |
| `src/greeceapt/photos/ai_conductor.py` | modify | `skip_too_long_on_market` + wiring in Layer 1 |
| `src/greeceapt/collect/opportunity_dedupe.py` | modify | `_merge_group`: newest dates, newest-first fill, `_merged_photo_urls` |
| `tests/test_listing_filters.py`, `tests/test_db_helpers.py`, `tests/test_ai_agent.py`, `tests/test_opportunity_dedupe.py` | modify | tests for each of the above |
| `docs/ARCHITECTURE.md` | modify | §3 and §4 describe the new behaviour |

---

### Task 1: One shared "too long on the market" rule

**Files:**
- Modify: `src/greeceapt/scoring/listing_filters.py:61-76`
- Test: `tests/test_listing_filters.py`

**Interfaces:**
- Produces: `on_market_too_long(listing: Mapping, *, as_of: date) -> bool`, True when the flat's earliest known publication (`earliest_publication_date`, else `publication_date`) is more than `MAX_DAYS_ON_MARKET` (180) days before `as_of`; False for an unknown date.

- [ ] **Step 1: Write the failing tests** (append to `tests/test_listing_filters.py`; `AS_OF = date(2026, 11, 13)` is already defined there)

```python
def test_on_market_too_long_counts_from_the_oldest_advertisement():
    from greeceapt.scoring.listing_filters import on_market_too_long

    renewed = {"publication_date": "2026-11-01", "earliest_publication_date": "2026-05-01"}  # 196 days
    assert on_market_too_long(renewed, as_of=AS_OF)


def test_on_market_too_long_boundary_and_unknown_date():
    from greeceapt.scoring.listing_filters import on_market_too_long

    assert not on_market_too_long({"publication_date": "2026-05-17"}, as_of=AS_OF)  # exactly 180
    assert on_market_too_long({"publication_date": "2026-05-16"}, as_of=AS_OF)      # 181
    assert not on_market_too_long({}, as_of=AS_OF)
    assert not on_market_too_long({"publication_date": "not a date"}, as_of=AS_OF)
```

- [ ] **Step 2: Run them to confirm they fail**

Run: `venv/bin/python -m pytest tests/test_listing_filters.py -q -k on_market_too_long`
Expected: FAIL with `ImportError: cannot import name 'on_market_too_long'`

- [ ] **Step 3: Implement.** In `src/greeceapt/scoring/listing_filters.py`, add after `no_living_space_seen` (line 49):

```python
def on_market_too_long(listing: Mapping, *, as_of: date) -> bool:
    """First advertised more than ``MAX_DAYS_ON_MARKET`` days before ``as_of``, counted from the
    flat's oldest advertisement. Layer 1 asks this too, so it spends no vision time on a flat
    that is left unranked whatever its photos show."""
    days = seller_signals(listing, as_of=as_of).days_on_market
    return days is not None and days > MAX_DAYS_ON_MARKET
```

and in `apply_listing_filters` replace

```python
        days = seller_signals(listing, as_of=as_of).days_on_market
        area = _number(listing.get("area_sqm"))
        if days is not None and days > MAX_DAYS_ON_MARKET:
            reason = ON_MARKET_TOO_LONG
```

with

```python
        area = _number(listing.get("area_sqm"))
        if on_market_too_long(listing, as_of=as_of):
            reason = ON_MARKET_TOO_LONG
```

- [ ] **Step 4: Run the file's tests**

Run: `venv/bin/python -m pytest tests/test_listing_filters.py -q`
Expected: all PASS (the existing tests prove `apply_listing_filters` is unchanged)

- [ ] **Step 5: Commit** (only with the user's go-ahead)

```bash
git add src/greeceapt/scoring/listing_filters.py tests/test_listing_filters.py
git commit -m "refactor: one on_market_too_long rule, shared by scoring and Layer 1"
```

---

### Task 2: Layer 1 priority rows carry the publication dates

**Files:**
- Modify: `src/greeceapt/storage/db_conductor.py:524-534`
- Test: `tests/test_db_helpers.py`

**Interfaces:**
- Produces: `get_layer1_priority_rows(conn) -> dict[str, dict]`. Each value keeps its current keys (`price_eur`, `area_sqm`, `floor`, `floor_class`, `neighborhood`) and adds `publication_date` (column) and `earliest_publication_date` (from `raw_json`; `None` when absent or `raw_json` is not valid JSON).

- [ ] **Step 1: Write the failing test** (append to `tests/test_db_helpers.py`)

```python
def test_layer1_priority_rows_carry_both_publication_dates():
    import json
    import sqlite3

    from greeceapt.storage import db_conductor

    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE listings (id INTEGER PRIMARY KEY, price_eur REAL, area_sqm REAL, floor REAL, "
        "floor_class TEXT, neighborhood TEXT, publication_date TEXT, raw_json TEXT)"
    )
    conn.executemany(
        "INSERT INTO listings VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (1, 50_000, 40, 2, "upper", "A", "2026-11-01",
             json.dumps({"earliest_publication_date": "2025-03-04"})),
            (2, 50_000, 40, 2, "upper", "A", "2026-11-01", ""),      # not JSON
            (3, 50_000, 40, 2, "upper", "A", None, None),
        ],
    )
    rows = db_conductor.get_layer1_priority_rows(conn)
    assert rows["1"]["publication_date"] == "2026-11-01"
    assert rows["1"]["earliest_publication_date"] == "2025-03-04"
    assert rows["2"]["earliest_publication_date"] is None
    assert rows["3"]["publication_date"] is None and rows["3"]["earliest_publication_date"] is None
    assert rows["1"]["neighborhood"] == "A" and rows["1"]["floor_class"] == "upper"
```

- [ ] **Step 2: Run it to confirm it fails**

Run: `venv/bin/python -m pytest tests/test_db_helpers.py -q -k publication_dates`
Expected: FAIL with `KeyError: 'publication_date'`

- [ ] **Step 3: Implement.** Replace `get_layer1_priority_rows` in `src/greeceapt/storage/db_conductor.py` with:

```python
def get_layer1_priority_rows(conn: sqlite3.Connection) -> dict[str, dict]:
    """{listing id: price/area/floor/neighborhood/publication dates} used to order Layer 1 work
    top-first and to skip flats scoring leaves unranked anyway (on the market too long)."""
    columns = set(_table_columns(conn))
    floor_class = "floor_class" if "floor_class" in columns else "NULL AS floor_class"
    publication = "publication_date" if "publication_date" in columns else "NULL AS publication_date"
    earliest = (
        "CASE WHEN json_valid(raw_json) THEN json_extract(raw_json, '$.earliest_publication_date') END"
        if "raw_json" in columns else "NULL"
    )
    rows = conn.execute(
        f"SELECT id, price_eur, area_sqm, floor, {floor_class}, neighborhood, {publication}, {earliest} "
        "FROM listings"
    ).fetchall()
    return {
        str(r[0]): {
            "price_eur": r[1], "area_sqm": r[2], "floor": r[3], "floor_class": r[4],
            "neighborhood": r[5], "publication_date": r[6], "earliest_publication_date": r[7],
        }
        for r in rows
    }
```

- [ ] **Step 4: Run the tests**

Run: `venv/bin/python -m pytest tests/test_db_helpers.py tests/test_ai_agent.py -q`
Expected: all PASS

- [ ] **Step 5: Commit** (only with the user's go-ahead)

```bash
git add src/greeceapt/storage/db_conductor.py tests/test_db_helpers.py
git commit -m "feat: Layer 1 priority rows carry the flat's publication dates"
```

---

### Task 3: Layer 1 skips flats on the market too long

**Files:**
- Modify: `src/greeceapt/photos/ai_conductor.py` (imports; `run_layer1` at line 182; `_run_layer1_v2_impl` at line 216; the `if priorities:` block at lines 254-258; `run` at line 330)
- Test: `tests/test_ai_agent.py`

**Interfaces:**
- Consumes: `on_market_too_long` (Task 1); the `publication_date` and `earliest_publication_date` keys of `get_layer1_priority_rows` (Task 2).
- Produces: `skip_too_long_on_market(work_items: list[tuple[str, list[str]]], rows: dict[str, dict], *, as_of: date) -> tuple[list[tuple[str, list[str]]], int]`, the kept items (original order) and the number skipped. Plus an `as_of: date | None = None` keyword on `run`, `run_layer1` and `_run_layer1_v2_impl`.

- [ ] **Step 1: Write the failing tests** (append to `tests/test_ai_agent.py`; `_fake_db`, `_service`, `ai_conductor` are defined there)

```python
# ── Pre-vision skip: flats scoring leaves unranked anyway ─────────────────────

def _fake_db_with_rows(rows: dict, saved: list):
    base = _fake_db(0, saved)

    class FakeDb(base):
        @staticmethod
        def get_listings_for_layer1_v2(conn, **kwargs):
            return [(listing_id, [f"https://images.example/{listing_id}.jpg"]) for listing_id in rows]

        @staticmethod
        def get_layer1_priority_rows(conn):
            return rows

    return FakeDb


def _row(publication_date, earliest_publication_date):
    return {"price_eur": 50_000, "area_sqm": 40, "floor": 2, "floor_class": "upper", "neighborhood": "A",
            "publication_date": publication_date, "earliest_publication_date": earliest_publication_date}


def test_layer1_skips_flats_first_advertised_more_than_180_days_ago():
    from datetime import date

    saved: list = []
    rows = {
        "fresh": _row("2026-11-01", "2026-10-01"),
        "renewed": _row("2026-11-01", "2025-03-04"),   # re-posted, on sale since March 2025
        "undated": _row(None, None),                   # an unknown date is never judged
    }
    ai_conductor._run_layer1_v2_impl(
        _fake_db_with_rows(rows, saved), service=_service(["accepted"] * 3), as_of=date(2026, 11, 13)
    )
    assert sorted(listing_id for listing_id, _ in saved) == ["fresh", "undated"]


def test_skip_keeps_order_and_items_without_a_row():
    from datetime import date

    from greeceapt.photos.ai_conductor import skip_too_long_on_market

    items = [("b", ["u"]), ("old", ["u"]), ("a", ["u"])]
    rows = {"old": _row("2025-01-01", None), "a": _row("2026-11-01", None)}
    kept, skipped = skip_too_long_on_market(items, rows, as_of=date(2026, 11, 13))
    assert kept == [("b", ["u"]), ("a", ["u"])] and skipped == 1
```

- [ ] **Step 2: Run them to confirm they fail**

Run: `venv/bin/python -m pytest tests/test_ai_agent.py -q -k "skip"`
Expected: FAIL with `TypeError: _run_layer1_v2_impl() got an unexpected keyword argument 'as_of'` and `ImportError: cannot import name 'skip_too_long_on_market'`

- [ ] **Step 3: Implement.** In `src/greeceapt/photos/ai_conductor.py`:

3a. Add to the imports (after `from collections import Counter, deque`):

```python
from datetime import date
```

3b. Add after `order_work_items` (before `_vision_cache_path`):

```python
def skip_too_long_on_market(work_items, rows: dict, *, as_of: date) -> tuple[list, int]:
    """Drop the listings whose flat was first advertised more than ``MAX_DAYS_ON_MARKET`` days
    ago: scoring leaves them unranked (``on_market_too_long``) whatever their photos show, so a
    vision score (~100 s each) would go unused. 405 of 406 such flats had one (Nov 2026).

    Sound per row: a row's own earliest date is never earlier than that of the merged flat it
    joins in scoring, so a row too old here is too old there. Nothing is removed — the row stays
    unscored and is offered again next run, so a changed rule brings it back by itself.
    """
    from greeceapt.scoring.listing_filters import on_market_too_long

    kept = [
        item for item in work_items
        if not (item[0] in rows and on_market_too_long(rows[item[0]], as_of=as_of))
    ]
    return kept, len(work_items) - len(kept)
```

3c. Give `run_layer1` an `as_of` keyword and pass it on:

```python
def run_layer1(
    *,
    service=None,
    interim_every: int = 0,
    on_interim=None,
    as_of: date | None = None,
) -> None:
```

and inside it:

```python
        _run_layer1_v2_impl(
            db_conductor, service=service, interim_every=interim_every, on_interim=on_interim,
            as_of=as_of,
        )
```

3d. Change the signature of `_run_layer1_v2_impl` to:

```python
def _run_layer1_v2_impl(
    db_conductor, *, service=None, interim_every: int = 0, on_interim=None, as_of: date | None = None
) -> None:
```

and replace

```python
    if priorities:
        bounds = {listing_id: yield_upper_bound(row) for listing_id, row in priorities.items()}
```

with

```python
    if priorities:
        from greeceapt.scoring.listing_filters import MAX_DAYS_ON_MARKET

        work_items, skipped = skip_too_long_on_market(work_items, priorities, as_of=as_of or date.today())
        if skipped:
            logger.info(
                "Layer 1 V2: skipped %s listings first advertised more than %s days ago "
                "(unranked as on_market_too_long whatever their photos show).",
                skipped, MAX_DAYS_ON_MARKET,
            )
        bounds = {listing_id: yield_upper_bound(row) for listing_id, row in priorities.items()}
```

3e. Give `run` the keyword and pass it to `run_layer1`:

```python
def run(*, interim_every: int = 0, on_interim=None, as_of: date | None = None) -> None:
```

```python
    run_layer1(interim_every=interim_every, on_interim=on_interim, as_of=as_of)
```

(`main.py` keeps calling `ai_run(interim_every=..., on_interim=...)`; `as_of` defaults to today. See Global Constraints.)

- [ ] **Step 4: Run the tests**

Run: `venv/bin/python -m pytest tests/test_ai_agent.py tests/test_pipeline_e2e.py -q`
Expected: all PASS (existing fakes have no `get_layer1_priority_rows`, so nothing is skipped there)

- [ ] **Step 5: Commit** (only with the user's go-ahead)

```bash
git add src/greeceapt/photos/ai_conductor.py tests/test_ai_agent.py
git commit -m "feat: Layer 1 skips flats on the market more than 180 days"
```

---

### Task 4: A merged flat takes the newest dates

**Files:**
- Modify: `src/greeceapt/collect/opportunity_dedupe.py` (constants after `_FILL_FIELDS` at line 75; `_merge_group` at lines 458-505)
- Test: `tests/test_opportunity_dedupe.py`

**Interfaces:**
- Produces: in a merged flat, `publication_date` = `latest_publication_date` = the newest member publication date (`YYYY-MM-DD`); `last_seen_at`, `updated_at`, `scraped_at`, `detail_fetched_at` = the newest member value; `first_seen_at` and `earliest_publication_date` = the oldest. A field missing from the cheapest ad is filled from the **most recently published** other ad. Price, area, URL and floor still come from the cheapest ad.

- [ ] **Step 1: Write the failing tests** (append to `tests/test_opportunity_dedupe.py`)

```python
# ── Merged flat: dates and filled fields ──────────────────────────────────────

def test_merged_flat_takes_the_newest_dates_but_keeps_the_oldest_first_sighting():
    cheap_old = _listing("https://a/1", ["p1", "p2", "p3"], price_eur=49_000.0,
                         publication_date="2026-10-09", latest_publication_date="2026-10-09",
                         earliest_publication_date="2026-10-09",
                         last_seen_at="2026-11-20T10:00:00+00:00", first_seen_at="2026-10-10T08:00:00+00:00")
    newer = _listing("https://b/1", ["p1", "p2", "p3"], publication_date="2026-11-22",
                     latest_publication_date="2026-11-22", earliest_publication_date="2025-03-04",
                     last_seen_at="2026-11-22T12:00:00+00:00", first_seen_at="2025-03-05T08:00:00+00:00")
    (flat,) = collapse_opportunities([cheap_old, newer], {}).listings
    assert (flat["url"], flat["price_eur"]) == ("https://a/1", 49_000.0)    # still the cheapest ad
    assert flat["publication_date"] == flat["latest_publication_date"] == "2026-11-22"
    assert flat["last_seen_at"] == "2026-11-22T12:00:00+00:00"
    assert flat["earliest_publication_date"] == "2025-03-04"                 # time on the market
    assert flat["first_seen_at"] == "2025-03-05T08:00:00+00:00"


def test_a_missing_field_is_filled_from_the_most_recent_other_ad():
    cheap = _listing("https://a/1", ["p1", "p2", "p3"], price_eur=49_000.0, publication_date="2026-11-01")
    older = _listing("https://b/1", ["p1", "p2", "p3"], price_eur=50_000.0, energy_class="D",
                     publication_date="2026-09-01")
    newer = _listing("https://c/1", ["p1", "p2", "p3"], price_eur=51_000.0, energy_class="C",
                     publication_date="2026-11-20")
    (flat,) = collapse_opportunities([cheap, older, newer], {}).listings
    assert flat["energy_class"] == "C"
```

- [ ] **Step 2: Run them to confirm they fail**

Run: `venv/bin/python -m pytest tests/test_opportunity_dedupe.py -q -k "newest_dates or most_recent_other_ad"`
Expected: FAIL (`'2026-10-09' == '2026-11-22'` and `'D' == 'C'`)

- [ ] **Step 3: Implement.** In `src/greeceapt/collect/opportunity_dedupe.py`:

3a. Add after `_FILL_FIELDS`:

```python
# A merged flat's freshness dates are its newest ad's; its first sighting stays the oldest
# (time on the market: agencies re-post, so the newest ad's date would reset the clock).
_NEWEST_FIELDS = ("last_seen_at", "updated_at", "scraped_at", "detail_fetched_at")
_OLDEST_FIELDS = ("first_seen_at",)


def _published(row: dict) -> str:
    """The ad's most recent publication date (``YYYY-MM-DD``), or "" when it has none."""
    value = row.get("latest_publication_date") or row.get("publication_date")
    return "" if _missing(value) else str(value)[:10]
```

3b. In `_merge_group`, remove the fill from the shared loop (delete these three lines):

```python
        for name in _FILL_FIELDS:
            if _missing(basis.get(name)) and not _missing(row.get(name)):
                basis[name] = row[name]
```

and add directly after that loop (before `floor_classes = ...`):

```python
    # Missing fields come from the most recently published ad first: its information is newest.
    for row in sorted(ordered, key=_published, reverse=True):
        for name in _FILL_FIELDS:
            if _missing(basis.get(name)) and not _missing(row.get(name)):
                basis[name] = row[name]
```

3c. Directly after the existing `earliest_publication_date` block (`if published: basis["earliest_publication_date"] = min(published)`), add:

```python
    newest = [value for value in (_published(row) for row in ordered) if value]
    if newest:
        basis["publication_date"] = basis["latest_publication_date"] = max(newest)
    for name in _NEWEST_FIELDS:
        values = [str(row[name]) for row in ordered if not _missing(row.get(name))]
        if values:
            basis[name] = max(values)
    for name in _OLDEST_FIELDS:
        values = [str(row[name]) for row in ordered if not _missing(row.get(name))]
        if values:
            basis[name] = min(values)
```

(ISO-8601 strings in one format compare chronologically. Every timestamp here is written by `collect/util.utc_now_iso()`.)

- [ ] **Step 4: Run the merge tests**

Run: `venv/bin/python -m pytest tests/test_opportunity_dedupe.py tests/test_dedupe_pipeline.py -q`
Expected: all PASS. `test_merged_opportunity_dates_from_its_oldest_advertisement` must still pass, because the oldest date is unchanged.

- [ ] **Step 5: Commit** (only with the user's go-ahead)

```bash
git add src/greeceapt/collect/opportunity_dedupe.py tests/test_opportunity_dedupe.py
git commit -m "feat: a merged flat takes its newest ad's dates and fills missing fields newest first"
```

---

### Task 5: A merged flat is judged on its fullest ad plus only new photos

**Files:**
- Modify: `src/greeceapt/collect/opportunity_dedupe.py` (imports; new helpers before `_merge_group`; photo lines inside `_merge_group`)
- Test: `tests/test_opportunity_dedupe.py`

**Interfaces:**
- Consumes: `NEAR_PHOTO_DISTANCE` (= 11, module constant), `PhotoFingerprint.from_json` (`collect/fingerprints.py`).
- Produces: `_merged_photo_urls(ordered: Sequence[dict], fingerprints: Mapping[str, object]) -> list[str]`, where `ordered` is the members cheapest-first and `fingerprints` maps photo URL → fingerprint JSON. `_merge_group` sets `photo_urls` from it and `photos_count = len(photo_urls)`. `photo_fingerprints` stays the union.

- [ ] **Step 1: Write the failing tests** (append to `tests/test_opportunity_dedupe.py`)

```python
# ── Merged flat: which photos the vision model sees ───────────────────────────

def test_merged_flat_keeps_the_fullest_ad_and_only_new_photos_from_the_others():
    from greeceapt.collect.opportunity_dedupe import _merge_group

    fullest = _listing("https://a/1", ["p1", "p2", "p3", "p4"], price_eur=52_000.0)
    cheaper = _listing("https://b/1", [], price_eur=50_000.0)
    cheaper["photo_urls"] = ["https://b/p1.jpg", "https://b/p2.jpg", "https://b/q1.jpg"]
    cheaper["photo_fingerprints"] = {
        "https://b/p1.jpg": _near_fp("p1", 6),     # another agency's watermark on p1
        "https://b/p2.jpg": _near_fp("p2", 10),    # still a copy at the edge
        "https://b/q1.jpg": _fp("q1"),             # a room the fullest ad does not show
    }
    merged = _merge_group([fullest, cheaper])
    assert merged["url"] == "https://b/1"                                   # priced on the cheapest
    assert merged["photo_urls"] == [*fullest["photo_urls"], "https://b/q1.jpg"]
    assert merged["photos_count"] == 5
    # Duplicate detection keeps every ad's fingerprints.
    assert set(merged["photo_fingerprints"]) == set(fullest["photo_urls"]) | set(cheaper["photo_urls"])


def test_a_photo_beyond_the_copy_distance_is_a_new_photo():
    from greeceapt.collect.opportunity_dedupe import NEAR_PHOTO_DISTANCE, _merge_group

    main = _listing("https://a/1", ["p1", "p2", "p3"])
    other = _listing("https://b/1", [], price_eur=51_000.0)
    other["photo_urls"] = ["https://b/p1.jpg"]
    other["photo_fingerprints"] = {"https://b/p1.jpg": _near_fp("p1", NEAR_PHOTO_DISTANCE)}  # 11 bits
    assert _merge_group([main, other])["photo_urls"] == [*main["photo_urls"], "https://b/p1.jpg"]


def test_a_photo_without_a_fingerprint_is_kept():
    from greeceapt.collect.opportunity_dedupe import _merge_group

    main = _listing("https://a/1", ["p1", "p2", "p3"])
    other = _listing("https://b/1", [], price_eur=51_000.0)
    other["photo_urls"] = ["https://b/unhashed.jpg"]
    other["photo_fingerprints"] = {}
    assert _merge_group([main, other])["photo_urls"][-1] == "https://b/unhashed.jpg"


def test_with_equal_photo_counts_the_cheapest_ads_photos_come_first():
    from greeceapt.collect.opportunity_dedupe import _merge_group

    cheap = _listing("https://a/1", ["p1", "p2"], price_eur=50_000.0)
    dear = _listing("https://b/1", ["q1", "q2"], price_eur=51_000.0)
    assert _merge_group([dear, cheap])["photo_urls"] == [*cheap["photo_urls"], *dear["photo_urls"]]
```

- [ ] **Step 2: Run them to confirm they fail**

Run: `venv/bin/python -m pytest tests/test_opportunity_dedupe.py -q -k "photo"`
Expected: `test_merged_flat_keeps_the_fullest_ad_and_only_new_photos_from_the_others` FAILS (today's union puts the cheaper ad's photos first and keeps its copies `https://b/p1.jpg` and `https://b/p2.jpg`). The other three already pass today; they guard the edges (copy distance, missing fingerprint, ties) so the new code must keep them passing.

- [ ] **Step 3: Implement.** In `src/greeceapt/collect/opportunity_dedupe.py`:

3a. Add to the imports:

```python
from greeceapt.collect.fingerprints import PhotoFingerprint
```

3b. Add before `def _merge_group`:

```python
def _fingerprint(fingerprints: Mapping[str, object], url: str) -> PhotoFingerprint | None:
    value = fingerprints.get(url)
    return value if isinstance(value, PhotoFingerprint) else PhotoFingerprint.from_json(value)


def _is_copy(photo: PhotoFingerprint, kept: PhotoFingerprint) -> bool:
    """The same photograph under another agency's watermark (full or centre hash ≤ 10 apart)."""
    return any(
        left is not None and right is not None and (left ^ right).bit_count() < NEAR_PHOTO_DISTANCE
        for left, right in ((photo.full, kept.full), (photo.center, kept.center))
    )


def _merged_photo_urls(ordered: Sequence[dict], fingerprints: Mapping[str, object]) -> list[str]:
    """The photos a merged flat is judged on: every photo of its fullest ad (the cheapest among
    equals), then each other ad's photo that is not a copy of one already kept.

    Two agencies' watermarks put the same photo 4–10 bits apart, beyond the vision service's
    own duplicate check (≤ 4), so the union made the model score most photos twice: 1,601 of
    the 1,971 extra photos of 244 merged flats (Dec 2026). The other 370 show what the fullest
    ad does not (64 flats) and are kept. A photo without a fingerprint cannot be shown to be a
    copy and is kept too.
    """
    fullest = max(ordered, key=lambda row: len(row.get("photo_urls") or []))
    photos: list[str] = []
    kept: list[PhotoFingerprint] = []
    for row in (fullest, *(row for row in ordered if row is not fullest)):
        for url in row.get("photo_urls") or []:
            if url in photos:
                continue
            fingerprint = _fingerprint(fingerprints, url)
            if row is not fullest and fingerprint is not None and any(_is_copy(fingerprint, k) for k in kept):
                continue
            photos.append(url)
            if fingerprint is not None:
                kept.append(fingerprint)
    return photos
```

3c. In `_merge_group`, delete the union lines inside the member loop:

```python
        for url in row.get("photo_urls") or []:
            if url not in photos:
                photos.append(url)
```

delete the now-unused `photos: list[str] = []` near the top of `_merge_group`, and replace

```python
    basis["photo_urls"] = photos
```

with

```python
    basis["photo_urls"] = _merged_photo_urls(ordered, fingerprints)
```

(`basis["photos_count"] = len(photos)` must become `len(basis["photo_urls"])`.)

- [ ] **Step 4: Run the merge and pipeline tests**

Run: `venv/bin/python -m pytest tests/test_opportunity_dedupe.py tests/test_dedupe_pipeline.py tests/test_pipeline_e2e.py -q`
Expected: all PASS. `test_three_photo_matches_merge_and_keep_every_offer` still finds 4 photos: the fullest ad has p1–p4, and the other ad's p1–p3 are the same URLs.

- [ ] **Step 5: Commit** (only with the user's go-ahead)

```bash
git add src/greeceapt/collect/opportunity_dedupe.py tests/test_opportunity_dedupe.py
git commit -m "feat: a merged flat is judged on its fullest ad plus only new photos"
```

---

### Task 6: Documentation

**Files:**
- Modify: `docs/ARCHITECTURE.md` §3 item 3 and §4 "Layers" bullet

- [ ] **Step 1: Edit §3, item 3.** Replace the sentence

```
   Fields missing from the cheapest ad (description, year, energy class …) are filled from the
   others.
```

with

```
   Fields missing from the cheapest ad (description, year, energy class …) are filled from the
   others, the most recently published first. Dates are the newest ad's (publication, last
   seen), except the first publication and first sighting, which stay the oldest (time on the
   market). The photos are every photo of the ad with the most photos plus each other ad's photo
   that is not a watermarked copy of one kept (pHash ≤ 10 apart); every ad's fingerprints stay
   for matching.
```

- [ ] **Step 2: Edit §4, "Layers".** Replace

```
- **Layers.** Layer 0 drops ads without a neighborhood, older than 180 days or with < 3 photos;
  Layer 2 drops flats whose accepted condition is below 3.0.
```

with

```
- **Layers.** Layer 0 drops ads without a neighborhood, older than 180 days or with < 3 photos;
  Layer 1 skips a flat first advertised more than 180 days ago (its oldest ad), which scoring
  leaves unranked as `on_market_too_long` whatever its photos show; Layer 2 drops flats whose
  accepted condition is below 3.0.
```

- [ ] **Step 3: Commit, only if the file has no other changes.** Run `git diff --stat docs/ARCHITECTURE.md`. The file already held the user's uncommitted edits on 2026-12-01. If any change other than Steps 1–2 is present, **do not commit**: leave it unstaged and tell the user. Otherwise, with the user's go-ahead:

```bash
git add docs/ARCHITECTURE.md
git commit -m "docs: pre-vision skip and the merged-flat date and photo rules"
```

---

### Task 7: Verify on the real data (read-only)

**Files:**
- Create: `<scratchpad>/verify_merge_policy.py` (not in the repo)

- [ ] **Step 1: Full test suite**

Run: `venv/bin/python -m pytest -q`
Expected: 839 + 11 new (2 + 1 + 2 + 2 + 4) = **850 passed**, 1 deselected

- [ ] **Step 2: Write the read-only check script** at `<scratchpad>/verify_merge_policy.py`

```python
"""Read-only: what the new rules would do to the current data (opens nothing for writing)."""
import json
import sqlite3
import sys
from datetime import date

sys.path.insert(0, "src")
from greeceapt.collect.opportunity_dedupe import _merged_photo_urls  # noqa: E402
from greeceapt.scoring.listing_filters import on_market_too_long  # noqa: E402

today = date.today()
u = sqlite3.connect("file:data/updated_listings.db?mode=ro", uri=True)
rows = u.execute(
    "SELECT visual_status_v2, publication_date, "
    "CASE WHEN json_valid(raw_json) THEN json_extract(raw_json, '$.earliest_publication_date') END "
    "FROM listings"
).fetchall()
skip_now = sum(
    1 for status, pub, earliest in rows
    if status != "accepted"
    and on_market_too_long({"publication_date": pub, "earliest_publication_date": earliest}, as_of=today)
)
too_old = sum(
    1 for _s, pub, earliest in rows
    if on_market_too_long({"publication_date": pub, "earliest_publication_date": earliest}, as_of=today)
)
print(f"rows {len(rows)}; too long on the market {too_old}; would be skipped by the next Layer 1 run {skip_now}")

ads = {}
for path in ("data/spitogatos_listings.json",):
    for ad in json.load(open(path)):
        if isinstance(ad, dict) and ad.get("url"):
            ads[ad["url"]] = ad
union = new = flats = 0
for flat in json.load(open("data/listings.json")):
    members = [ads.get(url) for url in flat.get("source_urls") or []]
    if len(members) < 2 or not all(members):
        continue
    members.sort(key=lambda m: (m.get("price_eur") is None, m.get("price_eur") or 0, m["url"]))
    flats += 1
    union += len(flat.get("photo_urls") or [])
    new += len(_merged_photo_urls(members, flat.get("photo_fingerprints") or {}))
print(f"merged flats {flats}: photos today {union} -> with the new rule {new}")
```

- [ ] **Step 3: Run it from the repo root**

Run: `venv/bin/python <scratchpad>/verify_merge_policy.py`
Expected: about 466 rows too long on the market, and the merged flats' photos down by roughly a quarter (about 3,900 → about 3,000; the member stores are newer than `listings.json`, so the numbers are approximate). Report the actual numbers to the user.

- [ ] **Step 4: Tell the user what the next `./update` will do** (they run it, not you):
  - Flats first advertised more than 180 days ago are not sent to the vision model, and appear unranked as before. The 405 already scored keep their scores.
  - The ~244 merged flats get a new photo set, so Layer 1 re-scores them once. Their photos are already in the vision cache, so this costs mostly downloads, not model time. Their condition scores may shift slightly, because duplicate photos no longer double-weight a room.
  - The `publication_date` shown for a merged flat is now its newest ad's. "Days on market" is unchanged.
