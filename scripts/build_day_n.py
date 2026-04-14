from __future__ import annotations

import random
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

COUNTRY_CODES = ("FR", "DE", "CH", "IT", "ES", "BE", "NL", "AT", "GB", "SE")
RATINGS = ("AAA", "AA", "A", "BBB", "BB", "B")
TREATY_TYPES = ("quota_share", "surplus", "excess_of_loss", "stop_loss")
LINES_OF_BUSINESS = ("motor", "property", "liability", "marine", "agriculture")
CURRENCIES = ("EUR", "EUR", "EUR", "USD", "GBP", "CHF")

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

    contract_columns = contracts_df[
        ["contract_id", "cedent_id", "premium_eur", "currency", "line_of_business"]
    ].reset_index(drop=True)
    policy_map = pd.concat([contract_columns, selected_policies.reset_index(drop=True)], axis=1)
    return policy_map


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


def write_csv(df: pd.DataFrame, path: Path) -> None:
    df.to_csv(path, index=False)


def build_day(day: int) -> None:
    validate_day(day)
    output_dir = output_dir_for_day(day)
    output_dir.mkdir(parents=True, exist_ok=True)
    cedents_df = build_cedents(day)
    contracts_df = build_contracts(day, cedents_df)
    freq_df, sev_df = load_fremtpl_sources()
    claims_df = build_claims(day, contracts_df, freq_df, sev_df)
    write_csv(cedents_df, output_dir / "cedents.csv")
    write_csv(contracts_df, output_dir / "contracts.csv")
    write_csv(claims_df, output_dir / "claims.csv")

    typer.echo(f"Generating baseline datasets for day {day}")
    typer.echo(f"Scenario: {DAY_STORY[day]}")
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


@app.command()
def main(
    day: int = typer.Option(..., "--day", help="Demo day to prepare, from 1 to 10."),
) -> None:
    build_day(day)


if __name__ == "__main__":
    app()
