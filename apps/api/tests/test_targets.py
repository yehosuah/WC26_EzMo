from app.domain.targets import build_target_wdl


def test_target_wdl_home_draw_away() -> None:
    assert build_target_wdl("final", 2, 1) == "H"
    assert build_target_wdl("final", 1, 1) == "D"
    assert build_target_wdl("final", 0, 2) == "A"


def test_scheduled_or_missing_scores_have_null_target() -> None:
    assert build_target_wdl("scheduled", 2, 1) is None
    assert build_target_wdl("postponed", 1, 1) is None
    assert build_target_wdl("final", None, 1) is None
    assert build_target_wdl("final", 2, None) is None
