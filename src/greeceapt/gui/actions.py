"""
The GUI's buttons: a closed list of commands, never arbitrary input.

Each action names the resources it holds while running; a job waits in the queue until none of
its resources is held by a running job. ``network`` actions ask for confirmation first and say
what will be requested; the collectors keep their own stop-at-once handling of refusals.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Sequence

from greeceapt.rent import config as rent_cfg
from greeceapt.storage import paths
from greeceapt.gui.progress import (
    FINGERPRINT_START, FINGERPRINT_TICK, LAYER1_TICK, LAYER1_TOTAL, PHASE_A_TICK, PHASE_B_START,
    PHASE_B_TICK, RENTALS_DETAIL_START, RENTALS_TICK, Stage, rx,
)

ALL = frozenset({"network", "update", "final_db", "rent_model", "rentals", "ollama"})


def last_sweep_total() -> int | None:
    """Result count of the last Spitogatos sweep: the expected total of the next one."""
    for path in (paths.SPITOGATOS_SWEEP_JSON, paths.SPITOGATOS_LAST_RUN_JSON):
        try:
            value = json.loads(path.read_text(encoding="utf-8")).get("total_results")
        except (OSError, ValueError, AttributeError):
            continue
        if isinstance(value, int) and value > 0:
            return value
    return None


@dataclass(frozen=True)
class Action:
    key: str
    label: str
    group: str
    description: str
    build: Callable[[Mapping[str, Any]], list[list[str]]]   # params → argv lists, run in order
    stages: Sequence[Stage]
    resources: frozenset[str]
    network: str | None = None        # what is requested on the network (confirmation text)
    hidden: bool = False              # started from elsewhere in the GUI, not listed under Tasks

    def to_json(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label, "group": self.group,
                "description": self.description, "network": self.network,
                "resources": sorted(self.resources),
                "hidden": self.hidden}


def _py(*args: str) -> list[str]:
    return [sys.executable, "-m", *args]


SWEEP = Stage("sweep", "Reading Spitogatos search pages", rx(r"--- Stage 1"), expected_s=150,
              tick=PHASE_A_TICK, per_item_s=0.1, default_total=last_sweep_total)

ACTIONS: dict[str, Action] = {a.key: a for a in (
    Action(
        "update", "Update", "Update",
        "Backup, collect what changed on Spitogatos, score new photos with the local image "
        "model, re-rank and write the change report. Flats already scored keep their score.",
        lambda p: [_py("greeceapt.update")],
        [
            Stage("backup", "Backing up", expected_s=20),
            SWEEP,
            Stage("details", "Fetching ad details", PHASE_B_START, total=PHASE_B_START,
                  tick=PHASE_B_TICK, per_item_s=1.0, expected_s=60),
            Stage("fingerprints", "Photo fingerprints", FINGERPRINT_START, total=FINGERPRINT_START,
                  tick=FINGERPRINT_TICK, per_item_s=0.05, expected_s=60),
            Stage("merge", "Merging and removing duplicates", rx(r"Fingerprint cache persisted"), expected_s=30),
            Stage("ingest", "Loading into the database", rx(r"--- Stage 2"), expected_s=15),
            Stage("layer0", "Filtering (Layer 0)", rx(r"--- Stage 3: AI"), expected_s=30),
            Stage("layer1", "Image model (Layer 1)", LAYER1_TOTAL, total=LAYER1_TOTAL, tick=LAYER1_TICK,
                  per_item_s=100.0, expected_s=1800),
            Stage("rent", "Rent model refresh (monthly)", rx(r"--- Stage 3b"), expected_s=10),
            Stage("score", "Ranking", rx(r"--- Stage 4"), expected_s=60),
        ],
        ALL,
        network="Spitogatos search pages and the detail of new or changed ads, plus their photos; "
                "once a month the Spitogatos rental search. Stops at once if the site refuses; the ranking is "
                "then left as it was.",
    ),
    Action(
        "rent_update", "Update rent model", "Rent model",
        "Collect the Athens rentals, add up to 100 new ones to the image sample and score them "
        "(about 2.5 min each; rentals already scored are skipped), retrain the rent model and "
        "re-rank. The full update re-collects rentals and retrains once a month, but only this "
        "task scores new rentals with the image model.",
        lambda p: [_py("greeceapt.rent", "scrape"),
                   _py("greeceapt.rent", "sample", "--grow", str(rent_cfg.SAMPLE_GROW_PER_RUN)),
                   _py("greeceapt.rent", "vision"), _py("greeceapt.rent", "train"),
                   _py("greeceapt.main", "--score-only")],
        [Stage("search", "Rental search pages", expected_s=120),
         Stage("details", "Rental details", RENTALS_DETAIL_START, total=RENTALS_DETAIL_START,
               tick=RENTALS_TICK, per_item_s=0.5, expected_s=300),
         Stage("sample", "Adding new rentals to the image sample", rx(r"Vision sample grown"), expected_s=5),
         Stage("vision", "Image model on new rentals", LAYER1_TOTAL, total=LAYER1_TOTAL, tick=LAYER1_TICK,
               per_item_s=150.0, expected_s=15000),
         Stage("train", "Training", rx(r"Rent model: \d+ training rentals"), expected_s=75),
         Stage("score", "Ranking", rx(r"=== GreeceApt: Scoring only"), expected_s=45)],
        frozenset({"network", "rentals", "rent_model", "ollama", "final_db"}),
        network="Spitogatos rental search pages (about 6,000 results), the detail of new rentals and "
                "the photos of new sampled rentals. Stops at once if Spitogatos refuses.",
    ),
    # Not on the Tasks page: the Duplicates page and the side bar start it after a decision or a
    # newer rent model (seconds, offline).
    Action(
        "score_only", "Re-score", "Update",
        "Re-rank from the data already collected (after a duplicate decision or a rent model change).",
        lambda p: [_py("greeceapt.main", "--score-only")],
        [Stage("score", "Ranking", expected_s=45)],
        frozenset({"final_db"}),
        hidden=True,
    ),
)}
