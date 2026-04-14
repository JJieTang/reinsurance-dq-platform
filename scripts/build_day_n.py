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
CEDENT_COUNT = 100
CONTRACT_COUNT = 10_000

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


def write_csv(df: pd.DataFrame, path: Path) -> None:
    df.to_csv(path, index=False)


def build_day(day: int) -> None:
    validate_day(day)
    output_dir = output_dir_for_day(day)
    output_dir.mkdir(parents=True, exist_ok=True)
    cedents_df = build_cedents(day)
    contracts_df = build_contracts(day, cedents_df)
    write_csv(cedents_df, output_dir / "cedents.csv")
    write_csv(contracts_df, output_dir / "contracts.csv")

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
    typer.echo("Pending next commit:")
    typer.echo(
        f"  - {(output_dir / 'claims.csv').relative_to(PROJECT_ROOT)} "
        "(will be generated from freMTPL sources)"
    )


@app.command()
def main(
    day: int = typer.Option(..., "--day", help="Demo day to prepare, from 1 to 10."),
) -> None:
    build_day(day)


if __name__ == "__main__":
    app()
