"""
The image scorer the bake-off evaluates: a candidate = model × resolution, scored through the
production V2 contract (``vision.ollama.OllamaVisionScorer``), so the harness measures exactly
what Layer 1 runs.

The historical baselines (P0 caption + llama3, P1 free 1–10 number, P2 class, P3/P4 attribute
JSON without the production schema) were removed on 2026-12-01; their results stay in
``docs/vision_model_survey.md``. The finding they produced is the production design: asking
for a free 1–10 number snaps to a few anchors (46 % of images got exactly 5.0), so the model
reports pixel-grounded observations and Python combines them with fixed weights.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from greeceapt.vision.image_input import InvalidImageError, prepare_image
from greeceapt.vision.ollama import (
    PROMPT_VERSION,
    OllamaVisionScorer,
    VisionConfig,
)
from greeceapt.vision.types import SCHEMA_VERSION

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ScorerConfig:
    model: str = "qwen3-vl:4b-instruct"
    strategy: str = "V2"  # the production contract, the only one left
    resolution: int = 512

    def __post_init__(self) -> None:
        if self.strategy != "V2":
            raise ValueError(f"unknown strategy {self.strategy!r}: only V2 remains (P0–P4 removed 2026-12-01)")

    @property
    def name(self) -> str:
        return f"{self.model}__{self.strategy}__{self.resolution}"

    @property
    def prompt_version(self) -> str:
        return PROMPT_VERSION

    @property
    def schema_version(self) -> str:
        return SCHEMA_VERSION


def score_image_detailed(
    path: str,
    cfg: ScorerConfig,
    *,
    scorer: OllamaVisionScorer | None = None,
) -> dict:
    """Return one serializable prediction using the production V2 implementation."""
    try:
        prepared = prepare_image(Path(path).read_bytes(), max_edge=cfg.resolution)
    except (OSError, InvalidImageError, ValueError) as exc:
        logger.warning("image load failed %s: %s", path, exc)
        return {
            "score": None,
            "status": "invalid_image",
            "room_type": "other",
            "evidence_coverage": 0.0,
            "effective_confidence": 0.0,
            "latency_ms": 0.0,
            "attempts": 0,
            "evidence": None,
            "error_category": "invalid_image",
            "model_tag": cfg.model,
            "prompt_version": cfg.prompt_version,
            "schema_version": cfg.schema_version,
            "resolution": cfg.resolution,
        }

    production_scorer = scorer or OllamaVisionScorer(
        VisionConfig(model=cfg.model, resolution=cfg.resolution)
    )
    inference = production_scorer.score(prepared.jpeg_bytes)
    verdict = inference.verdict
    return {
        "score": inference.score.condition_score,
        "status": inference.score.status,
        "room_type": inference.score.room_type,
        "evidence_coverage": inference.score.evidence_coverage,
        "effective_confidence": inference.score.effective_confidence,
        "latency_ms": sum(inference.attempt_latencies_ms),
        "attempts": inference.attempt_count,
        "evidence": verdict.model_dump() if verdict is not None else None,
        "raw_response_sha256": inference.raw_response_sha256,
        "error_category": inference.error_category,
        "diagnostic_excerpt": inference.diagnostic_excerpt,
        "model_tag": inference.model_tag,
        "prompt_version": inference.prompt_version,
        "schema_version": inference.schema_version,
        "resolution": cfg.resolution,
        "prepared_sha256": prepared.sha256,
        "prepared_width": prepared.width,
        "prepared_height": prepared.height,
    }
