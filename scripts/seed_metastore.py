from __future__ import annotations

from pathlib import Path

import typer

from src.metastore.seeder import render_seed_summary, seed_metastore
from src.metastore.store import DEFAULT_DB_PATH

app = typer.Typer(add_completion=False)


@app.command()
def main(
    db_path: Path = typer.Option(
        DEFAULT_DB_PATH,
        "--db-path",
        help="DuckDB file to create or update.",
    ),
) -> None:
    summary = seed_metastore(db_path)
    for line in render_seed_summary(summary):
        typer.echo(line)


if __name__ == "__main__":
    app()
