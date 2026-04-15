from __future__ import annotations

import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import typer
from faker import Faker

app = typer.Typer(add_completion=False)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"
SOURCE_DATA_DIR = RAW_DATA_DIR / "source"
FREQ_SOURCE_PATH = SOURCE_DATA_DIR / "freMTPL2freq.csv"
SEV_SOURCE_PATH = SOURCE_DATA_DIR / "freMTPL2sev.csv"
CEDENT_COUNT = 100
CONTRACT_COUNT = 10_000
CLAIM_BACKED_CONTRACT_SHARE = 0.35
BASELINE_DAY = 1

COUNTRY_CODES = ("FR", "DE", "CH", "IT", "ES", "BE", "NL", "AT", "GB", "SE")
RATINGS = ("AAA", "AA", "A", "BBB", "BB", "B")
TREATY_TYPES = ("quota_share", "surplus", "excess_of_loss", "stop_loss")
LINES_OF_BUSINESS = ("motor", "property", "liability", "marine", "agriculture")
CURRENCIES = ("EUR", "EUR", "EUR", "USD", "GBP", "CHF")
REGULATORY_TIERS = ("gold", "silver", "bronze")

DAY_STORY = {
    1: "baseline_with_seeded_defects",
    2: "stable_baseline",
    3: "stable_baseline",
    4: "loss_ratio_nulls_start_rising",
    5: "loss_ratio_nulls_worse",
    6: "schema_drift_regulatory_tier_added",
    7: "claims_volume_drop",
    8: "claims_volume_partial_recovery",
    9: "claims_volume_back_to_normal",
    10: "all_green",
}

OUTPUT_DATASETS = ("cedents", "contracts", "claims")


@dataclass(frozen=True)
class DayScenario:
    loss_ratio_null_rate: float
    non_iso_country_rate: float
    contract_date_error_rate: float
    contract_cedent_orphan_rate: float
    claim_contract_orphan_rate: float
    claim_volume_ratio: float
    add_regulatory_tier: bool


DAY_SCENARIOS = {
    1: DayScenario(0.02, 0.03, 0.01, 0.01, 0.01, 1.0, False),
    2: DayScenario(0.02, 0.03, 0.01, 0.01, 0.01, 1.0, False),
    3: DayScenario(0.02, 0.03, 0.01, 0.01, 0.01, 1.0, False),
    4: DayScenario(0.04, 0.03, 0.01, 0.01, 0.01, 1.0, False),
    5: DayScenario(0.06, 0.03, 0.01, 0.01, 0.01, 1.0, False),
    6: DayScenario(0.06, 0.03, 0.01, 0.01, 0.01, 1.0, True),
    7: DayScenario(0.06, 0.03, 0.01, 0.01, 0.01, 0.60, True),
    8: DayScenario(0.06, 0.03, 0.01, 0.01, 0.01, 0.75, True),
    9: DayScenario(0.06, 0.03, 0.01, 0.01, 0.01, 1.0, True),
    10: DayScenario(0.00, 0.00, 0.00, 0.00, 0.00, 1.0, False),
}


def validate_day(day: int) -> int:
    if day not in DAY_STORY:
        raise typer.BadParameter("day must be an integer between 1 and 10")
    return day


def output_dir_for_day(day: int) -> Path:
    return RAW_DATA_DIR / f"day_{day}"


def planned_output_paths(day: int) -> list[Path]:
    output_dir = output_dir_for_day(day)
    return [output_dir / f"{dataset_name}.csv" for dataset_name in OUTPUT_DATASETS]


def build_rng(day: int, label: str) -> random.Random:
    seed = day * 1_000 + sum(ord(character) for character in label)
    return random.Random(seed)


def build_faker(day: int) -> Faker:
    fake = Faker()
    Faker.seed(day)
    fake.seed_instance(day)
    return fake


def build_cedents(day: int) -> pd.DataFrame:
    fake = build_faker(day)
    rng = build_rng(day, "cedents")
    rows: list[dict[str, Any]] = []

    for number in range(1, CEDENT_COUNT + 1):
        rows.append(
            {
                "cedent_id": f"CED{number:03d}",
                "cedent_name": fake.company(),
                "country": rng.choice(COUNTRY_CODES),
                "rating": rng.choices(RATINGS, weights=[8, 16, 28, 24, 16, 8], k=1)[0],
                "onboarded_date": fake.date_between(start_date="-8y", end_date="-60d").isoformat(),
            }
        )

    return pd.DataFrame(rows).sort_values("cedent_id").reset_index(drop=True)


def build_contracts(day: int, cedents_df: pd.DataFrame) -> pd.DataFrame:
    rng = build_rng(day, "contracts")
    cedent_ids = cedents_df["cedent_id"].tolist()
    rows: list[dict[str, Any]] = []

    for number in range(1, CONTRACT_COUNT + 1):
        inception_year = rng.randint(2018, 2024)
        inception_month = rng.randint(1, 12)
        inception_day = rng.randint(1, 28)
        inception_date = f"{inception_year}-{inception_month:02d}-{inception_day:02d}"
        expiry_year = inception_year + rng.choice((1, 2, 3))
        expiry_date = f"{expiry_year}-{inception_month:02d}-{inception_day:02d}"

        rows.append(
            {
                "contract_id": f"CTR{number:05d}",
                "cedent_id": rng.choice(cedent_ids),
                "treaty_type": rng.choices(TREATY_TYPES, weights=[35, 15, 35, 15], k=1)[0],
                "inception_date": inception_date,
                "expiry_date": expiry_date,
                "premium_eur": round(rng.uniform(25_000, 1_500_000), 2),
                "currency": rng.choice(CURRENCIES),
                "line_of_business": rng.choices(
                    LINES_OF_BUSINESS, weights=[40, 20, 20, 10, 10], k=1
                )[0],
            }
        )

    return pd.DataFrame(rows).sort_values("contract_id").reset_index(drop=True)


def load_fremtpl_sources() -> tuple[pd.DataFrame, pd.DataFrame]:
    if not FREQ_SOURCE_PATH.exists():
        raise typer.BadParameter(f"missing source file: {FREQ_SOURCE_PATH.relative_to(PROJECT_ROOT)}")
    if not SEV_SOURCE_PATH.exists():
        raise typer.BadParameter(f"missing source file: {SEV_SOURCE_PATH.relative_to(PROJECT_ROOT)}")

    freq_df = pd.read_csv(
        FREQ_SOURCE_PATH,
        usecols=[
            "IDpol",
            "ClaimNb",
            "Exposure",
            "Area",
            "VehPower",
            "VehAge",
            "DrivAge",
            "BonusMalus",
            "VehBrand",
            "VehGas",
            "Density",
            "Region",
        ],
    )
    sev_df = pd.read_csv(SEV_SOURCE_PATH)
    return freq_df, sev_df


def build_policy_contract_map(
    day: int, contracts_df: pd.DataFrame, freq_df: pd.DataFrame, sev_df: pd.DataFrame
) -> pd.DataFrame:
    rng = build_rng(day, "policy_contract_map")
    sev_policy_ids = set(sev_df["IDpol"].unique())
    claim_policy_pool = freq_df[
        (freq_df["ClaimNb"] > 0) & (freq_df["IDpol"].isin(sev_policy_ids))
    ].copy()
    no_claim_policy_pool = freq_df[freq_df["ClaimNb"] == 0].copy()

    target_claim_contracts = min(
        len(claim_policy_pool),
        max(1, int(len(contracts_df) * CLAIM_BACKED_CONTRACT_SHARE)),
    )
    target_no_claim_contracts = len(contracts_df) - target_claim_contracts

    selected_claim_policies = claim_policy_pool.sample(
        n=target_claim_contracts,
        random_state=rng.randint(0, 1_000_000),
    )
    selected_no_claim_policies = no_claim_policy_pool.sample(
        n=target_no_claim_contracts,
        random_state=rng.randint(0, 1_000_000),
    )

    selected_policies = (
        pd.concat([selected_claim_policies, selected_no_claim_policies], ignore_index=True)
        .sample(frac=1.0, random_state=rng.randint(0, 1_000_000))
        .reset_index(drop=True)
    )

    selected_policies = selected_policies.rename(
        columns={
            "IDpol": "source_policy_id",
            "ClaimNb": "claim_count_reported",
            "Exposure": "exposure",
            "Area": "area_code",
            "VehPower": "vehicle_power",
            "VehAge": "vehicle_age",
            "DrivAge": "driver_age",
            "BonusMalus": "bonus_malus",
            "VehBrand": "vehicle_brand",
            "VehGas": "fuel_type",
            "Density": "population_density",
            "Region": "region_code",
        }
    )

    assignment_order = list(range(len(contracts_df)))
    shuffled_contracts = contracts_df.sample(
        frac=1.0,
        random_state=rng.randint(0, 1_000_000),
    ).reset_index(drop=True)
    shuffled_contracts = shuffled_contracts[
        ["contract_id", "cedent_id", "premium_eur", "currency", "line_of_business"]
    ].copy()
    shuffled_contracts["assignment_order"] = assignment_order

    selected_policies = selected_policies.reset_index(drop=True).copy()
    selected_policies["assignment_order"] = assignment_order

    policy_map = shuffled_contracts.merge(selected_policies, on="assignment_order", how="inner")
    return policy_map.drop(columns="assignment_order")


def build_claims(
    day: int, contracts_df: pd.DataFrame, freq_df: pd.DataFrame, sev_df: pd.DataFrame
) -> pd.DataFrame:
    policy_map = build_policy_contract_map(day, contracts_df, freq_df, sev_df)
    claims_df = sev_df.merge(
        policy_map,
        left_on="IDpol",
        right_on="source_policy_id",
        how="inner",
    ).copy()
    claims_df = claims_df.sort_values(["contract_id", "ClaimAmount"]).reset_index(drop=True)

    rng = build_rng(day, "claims")
    inception_dates = pd.to_datetime(
        contracts_df.set_index("contract_id").loc[claims_df["contract_id"], "inception_date"]
    ).reset_index(drop=True)
    expiry_dates = pd.to_datetime(
        contracts_df.set_index("contract_id").loc[claims_df["contract_id"], "expiry_date"]
    ).reset_index(drop=True)

    loss_dates: list[str] = []
    reported_dates: list[str] = []
    claim_statuses: list[str] = []

    for inception_date, expiry_date in zip(inception_dates, expiry_dates):
        coverage_days = max(1, (expiry_date - inception_date).days)
        loss_date = inception_date + pd.Timedelta(days=rng.randint(0, coverage_days - 1))
        report_delay_days = rng.randint(1, 45)
        reported_date = loss_date + pd.Timedelta(days=report_delay_days)
        loss_dates.append(loss_date.date().isoformat())
        reported_dates.append(reported_date.date().isoformat())
        claim_statuses.append("closed" if rng.random() < 0.82 else "open")

    claims_df["claim_id"] = [f"CLM{number:07d}" for number in range(1, len(claims_df) + 1)]
    claims_df["claim_amount_eur"] = claims_df["ClaimAmount"].round(2)
    claims_df["loss_ratio"] = (claims_df["claim_amount_eur"] / claims_df["premium_eur"]).round(6)
    claims_df["loss_date"] = loss_dates
    claims_df["reported_date"] = reported_dates
    claims_df["claim_status"] = claim_statuses

    claims_df = claims_df[
        [
            "claim_id",
            "contract_id",
            "cedent_id",
            "source_policy_id",
            "claim_amount_eur",
            "claim_status",
            "loss_date",
            "reported_date",
            "loss_ratio",
            "claim_count_reported",
            "exposure",
            "area_code",
            "vehicle_power",
            "vehicle_age",
            "driver_age",
            "bonus_malus",
            "vehicle_brand",
            "fuel_type",
            "population_density",
            "region_code",
        ]
    ]

    return claims_df.sort_values("claim_id").reset_index(drop=True)


def build_baseline_frames() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    freq_df, sev_df = load_fremtpl_sources()
    cedents_df = build_cedents(BASELINE_DAY)
    contracts_df = build_contracts(BASELINE_DAY, cedents_df)
    claims_df = build_claims(BASELINE_DAY, contracts_df, freq_df, sev_df)
    return cedents_df, contracts_df, claims_df


def build_index_order(length: int, label: str) -> list[int]:
    indices = list(range(length))
    build_rng(BASELINE_DAY, label).shuffle(indices)
    return indices


def select_defect_indices(length: int, label: str, rate: float) -> list[int]:
    if length == 0 or rate <= 0:
        return []

    count = min(length, int(round(length * rate)))
    if count == 0:
        count = 1
    return build_index_order(length, label)[:count]


def apply_country_defects(cedents_df: pd.DataFrame, rate: float) -> pd.DataFrame:
    result = cedents_df.copy()
    invalid_codes = ("ZZZ", "EU1", "??", "12")
    indices = select_defect_indices(len(result), "country_defects", rate)

    for offset, index in enumerate(indices):
        result.at[index, "country"] = invalid_codes[offset % len(invalid_codes)]
    return result


def apply_contract_date_defects(contracts_df: pd.DataFrame, rate: float) -> pd.DataFrame:
    result = contracts_df.copy()
    indices = select_defect_indices(len(result), "contract_date_defects", rate)

    for index in indices:
        inception = pd.Timestamp(result.at[index, "inception_date"])
        backwards_expiry = inception - pd.Timedelta(days=30)
        result.at[index, "expiry_date"] = backwards_expiry.date().isoformat()
    return result


def apply_contract_orphans(contracts_df: pd.DataFrame, rate: float) -> pd.DataFrame:
    result = contracts_df.copy()
    indices = select_defect_indices(len(result), "contract_orphans", rate)

    for offset, index in enumerate(indices):
        result.at[index, "cedent_id"] = f"CED_ORPHAN_{offset:03d}"
    return result


def propagate_contract_cedents_to_claims(
    claims_df: pd.DataFrame, contracts_df: pd.DataFrame
) -> pd.DataFrame:
    result = claims_df.copy()
    contract_to_cedent = contracts_df.set_index("contract_id")["cedent_id"]
    result["cedent_id"] = result["contract_id"].map(contract_to_cedent)
    return result


def apply_claim_volume_scenario(claims_df: pd.DataFrame, volume_ratio: float) -> pd.DataFrame:
    if volume_ratio >= 1.0:
        return claims_df.copy().reset_index(drop=True)

    target_rows = max(1, int(round(len(claims_df) * volume_ratio)))
    keep_indices = build_index_order(len(claims_df), "claim_volume_keep")[:target_rows]
    return claims_df.iloc[sorted(keep_indices)].reset_index(drop=True)


def apply_loss_ratio_nulls(claims_df: pd.DataFrame, rate: float) -> pd.DataFrame:
    result = claims_df.copy()
    indices = select_defect_indices(len(result), "loss_ratio_nulls", rate)
    if indices:
        result.loc[indices, "loss_ratio"] = pd.NA
    return result


def apply_claim_contract_orphans(claims_df: pd.DataFrame, rate: float) -> pd.DataFrame:
    result = claims_df.copy()
    indices = select_defect_indices(len(result), "claim_contract_orphans", rate)

    for offset, index in enumerate(indices):
        result.at[index, "contract_id"] = f"CTR_ORPHAN_{offset:05d}"
        result.at[index, "cedent_id"] = f"CED_ORPHAN_CLAIM_{offset:05d}"
    return result


def apply_schema_drift(cedents_df: pd.DataFrame, enabled: bool) -> pd.DataFrame:
    result = cedents_df.copy()
    if not enabled:
        return result

    tiers = [
        REGULATORY_TIERS[position % len(REGULATORY_TIERS)]
        for position in build_index_order(len(result), "regulatory_tier_values")
    ]
    result["regulatory_tier"] = tiers
    return result


def apply_scenario(day: int) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    scenario = DAY_SCENARIOS[day]
    cedents_df, contracts_df, claims_df = build_baseline_frames()

    cedents_df = apply_country_defects(cedents_df, scenario.non_iso_country_rate)
    contracts_df = apply_contract_date_defects(contracts_df, scenario.contract_date_error_rate)
    contracts_df = apply_contract_orphans(contracts_df, scenario.contract_cedent_orphan_rate)
    cedents_df = apply_schema_drift(cedents_df, scenario.add_regulatory_tier)

    claims_df = propagate_contract_cedents_to_claims(claims_df, contracts_df)
    claims_df = apply_claim_volume_scenario(claims_df, scenario.claim_volume_ratio)
    claims_df = apply_claim_contract_orphans(claims_df, scenario.claim_contract_orphan_rate)
    claims_df = apply_loss_ratio_nulls(claims_df, scenario.loss_ratio_null_rate)
    claims_df["claim_id"] = [f"CLM{number:07d}" for number in range(1, len(claims_df) + 1)]

    return cedents_df, contracts_df, claims_df


def describe_scenario(day: int, claims_df: pd.DataFrame) -> list[str]:
    scenario = DAY_SCENARIOS[day]
    return [
        f"loss_ratio null rate target: {scenario.loss_ratio_null_rate:.0%}",
        f"non-ISO country rate target: {scenario.non_iso_country_rate:.0%}",
        f"contract expiry-before-inception target: {scenario.contract_date_error_rate:.0%}",
        f"contract cedent orphan target: {scenario.contract_cedent_orphan_rate:.0%}",
        f"claim contract orphan target: {scenario.claim_contract_orphan_rate:.0%}",
        f"claims volume ratio target: {scenario.claim_volume_ratio:.0%} ({len(claims_df)} rows)",
        f"schema drift regulatory_tier: {'on' if scenario.add_regulatory_tier else 'off'}",
    ]


def write_csv(df: pd.DataFrame, path: Path) -> None:
    df.to_csv(path, index=False)


def build_day(day: int) -> None:
    validate_day(day)
    output_dir = output_dir_for_day(day)
    output_dir.mkdir(parents=True, exist_ok=True)
    cedents_df, contracts_df, claims_df = apply_scenario(day)
    write_csv(cedents_df, output_dir / "cedents.csv")
    write_csv(contracts_df, output_dir / "contracts.csv")
    write_csv(claims_df, output_dir / "claims.csv")

    typer.echo(f"Generating scenario datasets for day {day}")
    typer.echo(f"Scenario: {DAY_STORY[day]}")
    typer.echo("Scenario details:")
    for detail in describe_scenario(day, claims_df):
        typer.echo(f"  - {detail}")
    typer.echo("Created files:")
    typer.echo(
        f"  - {(output_dir / 'cedents.csv').relative_to(PROJECT_ROOT)} "
        f"({len(cedents_df)} rows)"
    )
    typer.echo(
        f"  - {(output_dir / 'contracts.csv').relative_to(PROJECT_ROOT)} "
        f"({len(contracts_df)} rows)"
    )
    typer.echo(
        f"  - {(output_dir / 'claims.csv').relative_to(PROJECT_ROOT)} "
        f"({len(claims_df)} rows from freMTPL sources)"
    )


def build_all_days() -> None:
    for day in DAY_STORY:
        build_day(day)


@app.command()
def main(
    day: int | None = typer.Option(None, "--day", help="Demo day to prepare, from 1 to 10."),
    all_days: bool = typer.Option(
        False,
        "--all",
        help="Generate scenario data for all ten demo days.",
    ),
) -> None:
    if all_days and day is not None:
        raise typer.BadParameter("choose either --day or --all, not both")
    if not all_days and day is None:
        raise typer.BadParameter("provide --day or pass --all")
    if all_days:
        build_all_days()
        return
    build_day(validate_day(day))


if __name__ == "__main__":
    app()
