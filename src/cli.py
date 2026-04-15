from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

import typer
from pyspark.sql import SparkSession

from src.metastore import render_seed_summary, seed_metastore
from src.metastore.store import DEFAULT_DB_PATH, Metastore
from src.pipeline import run_pipeline

app = typer.Typer(add_completion=False, help="Run the reinsurance data quality pipeline.")


def parse_business_date(raw_value: str) -> date:
    """Parse the CLI's YYYY-MM-DD date inputs."""
    try:
        return datetime.strptime(raw_value, "%Y-%m-%d").date()
    except ValueError as exc:
        raise typer.BadParameter(
            f"expected YYYY-MM-DD date, got '{raw_value}'"
        ) from exc


def iter_business_dates(start_date: date, end_date: date) -> Iterator[date]:
    """Yield every business date in an inclusive date range."""
    if end_date < start_date:
        raise ValueError(
            f"end date {end_date.isoformat()} must be on or after "
            f"start date {start_date.isoformat()}"
        )

    current_date = start_date
    while current_date <= end_date:
        yield current_date
        current_date += timedelta(days=1)


def build_spark_session() -> SparkSession:
    """Create the shared Spark session used by CLI commands."""
    return SparkSession.builder.appName("insurance-dq").master("local[*]").getOrCreate()


@contextmanager
def pipeline_runtime(db_path: Path) -> Iterator[tuple[SparkSession, Metastore]]:
    """Provide one Spark session and metastore handle for a CLI command."""
    spark = build_spark_session()
    store = Metastore(db_path)
    try:
        yield spark, store
    finally:
        store.close()
        spark.stop()


@contextmanager
def open_metastore(db_path: Path) -> Iterator[Metastore]:
    """Provide a metastore handle for non-Spark CLI commands."""
    store = Metastore(db_path)
    try:
        yield store
    finally:
        store.close()


@app.command()
def seed(
    db_path: Path = typer.Option(
        DEFAULT_DB_PATH,
        "--db-path",
        help="DuckDB file to create or update.",
    ),
) -> None:
    """Seed dataset metadata, glossary, owners, and lineage into the metastore."""
    summary = seed_metastore(db_path)
    for line in render_seed_summary(summary):
        typer.echo(line)


@app.command()
def status(
    db_path: Path = typer.Option(
        DEFAULT_DB_PATH,
        "--db-path",
        help="DuckDB file to inspect.",
    ),
) -> None:
    """Print the currently open incidents."""
    with open_metastore(db_path) as store:
        store.bootstrap()
        incidents = store.list_incidents(status="open")

    if not incidents:
        typer.echo("No open incidents.")
        return

    typer.echo(f"Open incidents: {len(incidents)}")
    for incident in incidents:
        typer.echo(
            f"- {incident['incident_id']}: dataset={incident['dataset_id']}, "
            f"rule={incident['rule_id']}, severity={incident['severity']}, "
            f"status={incident['status']}"
        )


@app.command()
def run(
    business_date: str = typer.Option(..., "--business-date", help="Business date in YYYY-MM-DD."),
    dataset: list[str] | None = typer.Option(
        None,
        "--dataset",
        help="Optional dataset id to run. Pass multiple times to run more than one dataset.",
    ),
    db_path: Path = typer.Option(
        DEFAULT_DB_PATH,
        "--db-path",
        help="DuckDB file to write runtime metadata into.",
    ),
) -> None:
    """Run the pipeline for one business date."""
    parsed_business_date = parse_business_date(business_date)
    with pipeline_runtime(db_path) as (spark, store):
        artifacts = run_pipeline(
            business_date=parsed_business_date,
            dataset_ids=dataset,
            spark=spark,
            store=store,
        )

    typer.echo(
        f"Completed {len(artifacts.datasets)} dataset run(s) for "
        f"{parsed_business_date.isoformat()}."
    )
    for artifact in artifacts.datasets:
        pass_rate_text = "n/a" if artifact.pass_rate is None else f"{artifact.pass_rate:.2%}"
        row_count_text = "n/a" if artifact.row_count is None else str(artifact.row_count)
        error_suffix = "" if artifact.error_message is None else f", error={artifact.error_message}"
        typer.echo(
            f"- {artifact.dataset_id}: status={artifact.status}, "
            f"checks={len(artifact.check_results)}, "
            f"pass_rate={pass_rate_text}, "
            f"row_count={row_count_text}"
            f"{error_suffix}"
        )


@app.command()
def backfill(
    from_: str = typer.Option(..., "--from", help="Inclusive start date in YYYY-MM-DD."),
    to: str = typer.Option(..., "--to", help="Inclusive end date in YYYY-MM-DD."),
    dataset: list[str] | None = typer.Option(
        None,
        "--dataset",
        help="Optional dataset id to backfill. Pass multiple times to backfill more than one dataset.",
    ),
    db_path: Path = typer.Option(
        DEFAULT_DB_PATH,
        "--db-path",
        help="DuckDB file to write runtime metadata into.",
    ),
) -> None:
    """Run the pipeline for every date in an inclusive window using one Spark session."""
    start_date = parse_business_date(from_)
    end_date = parse_business_date(to)
    try:
        business_dates = list(iter_business_dates(start_date, end_date))
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--to") from exc

    with pipeline_runtime(db_path) as (spark, store):
        total_dataset_runs = 0
        for business_date in business_dates:
            artifacts = run_pipeline(
                business_date=business_date,
                dataset_ids=dataset,
                spark=spark,
                store=store,
            )
            total_dataset_runs += len(artifacts.datasets)
            typer.echo(
                f"{business_date.isoformat()}: completed {len(artifacts.datasets)} dataset run(s)"
            )

    typer.echo(
        f"Backfill complete for {start_date.isoformat()} to {end_date.isoformat()} "
        f"({len(business_dates)} day(s), {total_dataset_runs} dataset run(s))."
    )


def main() -> None:
    """Run the Typer application entry point."""
    app()


if __name__ == "__main__":
    main()
