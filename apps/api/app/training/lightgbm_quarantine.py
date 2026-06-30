from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

LIGHTGBM_QUARANTINE_LOG_LOSS_THRESHOLD = 2.0
LIGHTGBM_QUARANTINE_EPSILON = 1e-12
LIGHTGBM_QUARANTINE_MODEL_KEYS = ("lightgbm_multiclass", "blender_v2")


@dataclass(frozen=True)
class LightGBMQuarantineDecision:
    quarantined: bool
    reason: str | None
    lightgbm_log_loss: float | None
    conservative_log_loss: float | None = None
    feature_blender_log_loss: float | None = None
    threshold: float = LIGHTGBM_QUARANTINE_LOG_LOSS_THRESHOLD

    def to_metadata(self) -> dict[str, object] | None:
        if not self.quarantined or self.reason is None:
            return None
        metadata: dict[str, object] = {
            "reason": self.reason,
            "lightgbm_log_loss": self.lightgbm_log_loss,
            "threshold": self.threshold,
        }
        if self.conservative_log_loss is not None:
            metadata["conservative_log_loss"] = self.conservative_log_loss
        if self.feature_blender_log_loss is not None:
            metadata["feature_blender_log_loss"] = self.feature_blender_log_loss
        return metadata


def decide_lightgbm_quarantine(
    *,
    lightgbm_log_loss: float | None,
    conservative_log_loss: float | None = None,
    feature_blender_log_loss: float | None = None,
) -> LightGBMQuarantineDecision:
    if lightgbm_log_loss is None or not isfinite(lightgbm_log_loss):
        return LightGBMQuarantineDecision(
            quarantined=True,
            reason="lightgbm_log_loss_invalid",
            lightgbm_log_loss=lightgbm_log_loss,
            conservative_log_loss=conservative_log_loss,
            feature_blender_log_loss=feature_blender_log_loss,
        )
    if lightgbm_log_loss >= LIGHTGBM_QUARANTINE_LOG_LOSS_THRESHOLD:
        return LightGBMQuarantineDecision(
            quarantined=True,
            reason="lightgbm_log_loss_catastrophic",
            lightgbm_log_loss=lightgbm_log_loss,
            conservative_log_loss=conservative_log_loss,
            feature_blender_log_loss=feature_blender_log_loss,
        )
    if (
        conservative_log_loss is not None
        and isfinite(conservative_log_loss)
        and lightgbm_log_loss > conservative_log_loss + LIGHTGBM_QUARANTINE_EPSILON
    ):
        return LightGBMQuarantineDecision(
            quarantined=True,
            reason="lightgbm_worse_than_conservative",
            lightgbm_log_loss=lightgbm_log_loss,
            conservative_log_loss=conservative_log_loss,
            feature_blender_log_loss=feature_blender_log_loss,
        )
    if (
        feature_blender_log_loss is not None
        and isfinite(feature_blender_log_loss)
        and lightgbm_log_loss > feature_blender_log_loss + LIGHTGBM_QUARANTINE_EPSILON
    ):
        return LightGBMQuarantineDecision(
            quarantined=True,
            reason="lightgbm_worse_than_feature_blender",
            lightgbm_log_loss=lightgbm_log_loss,
            conservative_log_loss=conservative_log_loss,
            feature_blender_log_loss=feature_blender_log_loss,
        )
    return LightGBMQuarantineDecision(
        quarantined=False,
        reason=None,
        lightgbm_log_loss=lightgbm_log_loss,
        conservative_log_loss=conservative_log_loss,
        feature_blender_log_loss=feature_blender_log_loss,
    )
