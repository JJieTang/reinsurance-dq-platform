from __future__ import annotations

from scripts.build_day_n import apply_scenario


def test_loss_ratio_null_story_gets_worse_on_days_4_and_5() -> None:
    _, _, day_1_claims = apply_scenario(1)
    _, _, day_4_claims = apply_scenario(4)
    _, _, day_5_claims = apply_scenario(5)

    day_1_null_rate = day_1_claims["loss_ratio"].isna().mean()
    day_4_null_rate = day_4_claims["loss_ratio"].isna().mean()
    day_5_null_rate = day_5_claims["loss_ratio"].isna().mean()

    assert day_1_null_rate < day_4_null_rate < day_5_null_rate


def test_schema_drift_turns_on_day_6_and_clears_by_day_10() -> None:
    day_5_cedents, _, _ = apply_scenario(5)
    day_6_cedents, _, _ = apply_scenario(6)
    day_10_cedents, _, _ = apply_scenario(10)

    assert "regulatory_tier" not in day_5_cedents.columns
    assert "regulatory_tier" in day_6_cedents.columns
    assert "regulatory_tier" not in day_10_cedents.columns


def test_claims_volume_drops_on_day_7_and_recovers_by_day_9() -> None:
    _, _, day_6_claims = apply_scenario(6)
    _, _, day_7_claims = apply_scenario(7)
    _, _, day_8_claims = apply_scenario(8)
    _, _, day_9_claims = apply_scenario(9)

    assert len(day_7_claims) < len(day_8_claims) < len(day_9_claims)
    assert len(day_9_claims) == len(day_6_claims)
