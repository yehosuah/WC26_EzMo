from __future__ import annotations

from typing import Literal
from typing import Optional

TargetWDL = Literal["H", "D", "A"]


def build_target_wdl(
    status: Optional[str], home_score_ft: Optional[int], away_score_ft: Optional[int]
) -> Optional[TargetWDL]:
    if status != "final" or home_score_ft is None or away_score_ft is None:
        return None
    if home_score_ft > away_score_ft:
        return "H"
    if home_score_ft < away_score_ft:
        return "A"
    return "D"
