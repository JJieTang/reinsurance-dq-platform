from __future__ import annotations

from pathlib import Path

import typer

app = typer.Typer(add_completion=False)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"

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


def build_day(day: int) -> None:
    validate_day(day)
    output_dir = output_dir_for_day(day)
    output_dir.mkdir(parents=True, exist_ok=True)

    typer.echo(f"Preparing generator scaffold for day {day}")
    typer.echo(f"Scenario: {DAY_STORY[day]}")
    typer.echo("Planned outputs:")

    for path in planned_output_paths(day):
        relative_path = path.relative_to(PROJECT_ROOT)
        typer.echo(f"  - {relative_path}")

    typer.echo("")
    typer.echo("Generation logic is not implemented yet.")
    typer.echo("Next commits will add cedents, contracts, and claims builders.")


@app.command()
def main(
    day: int = typer.Option(..., "--day", help="Demo day to prepare, from 1 to 10."),
) -> None:
    build_day(day)


if __name__ == "__main__":
    app()
