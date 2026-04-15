from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from src import cli

runner = CliRunner()


class FakeSparkSession:
    def __init__(self) -> None:
        self.stop_calls = 0

    def stop(self) -> None:
        self.stop_calls += 1


class FakeStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.close_calls = 0
        self.bootstrap_calls = 0
        self.incidents: list[dict[str, object]] = []

    def close(self) -> None:
        self.close_calls += 1

    def bootstrap(self) -> None:
        self.bootstrap_calls += 1

    def list_incidents(self, status: str | None = None) -> list[dict[str, object]]:
        del status
        return self.incidents


def test_iter_business_dates_is_inclusive() -> None:
    dates = list(cli.iter_business_dates(date(2025, 1, 1), date(2025, 1, 3)))

    assert dates == [date(2025, 1, 1), date(2025, 1, 2), date(2025, 1, 3)]


def test_parse_business_date_rejects_invalid_format() -> None:
    with pytest.raises(cli.typer.BadParameter, match="expected YYYY-MM-DD date"):
        cli.parse_business_date("2025/01/01")


def test_run_command_invokes_pipeline_once(monkeypatch: Any, tmp_path: Path) -> None:
    fake_spark = FakeSparkSession()
    created_stores: list[FakeStore] = []
    pipeline_calls: list[dict[str, Any]] = []

    monkeypatch.setattr(cli, "build_spark_session", lambda: fake_spark)

    def fake_metastore(db_path: Path) -> FakeStore:
        store = FakeStore(db_path)
        created_stores.append(store)
        return store

    def fake_run_pipeline(
        business_date: date,
        dataset_ids: list[str] | None,
        spark: FakeSparkSession,
        store: FakeStore,
    ) -> Any:
        pipeline_calls.append(
            {
                "business_date": business_date,
                "dataset_ids": dataset_ids,
                "spark": spark,
                "store": store,
            }
        )
        return type(
            "Artifacts",
            (),
            {
                "datasets": [
                    type(
                        "DatasetArtifact",
                        (),
                        {
                            "dataset_id": "claims",
                            "status": "succeeded",
                            "check_results": [object(), object()],
                            "pass_rate": 0.75,
                            "row_count": 42,
                            "error_message": None,
                        },
                    )()
                ]
            },
        )()

    monkeypatch.setattr(cli, "Metastore", fake_metastore)
    monkeypatch.setattr(cli, "run_pipeline", fake_run_pipeline)

    result = runner.invoke(
        cli.app,
        [
            "run",
            "--business-date",
            "2025-01-04",
            "--dataset",
            "claims",
            "--db-path",
            str(tmp_path / "metastore.duckdb"),
        ],
    )

    assert result.exit_code == 0
    assert len(pipeline_calls) == 1
    assert pipeline_calls[0]["business_date"] == date(2025, 1, 4)
    assert pipeline_calls[0]["dataset_ids"] == ["claims"]
    assert pipeline_calls[0]["spark"] is fake_spark
    assert pipeline_calls[0]["store"] is created_stores[0]
    assert created_stores[0].close_calls == 1
    assert fake_spark.stop_calls == 1
    assert "Completed 1 dataset run(s) for 2025-01-04." in result.stdout


def test_backfill_reuses_one_spark_session(monkeypatch: Any, tmp_path: Path) -> None:
    fake_spark = FakeSparkSession()
    created_stores: list[FakeStore] = []
    seen_dates: list[date] = []
    seen_spark_ids: list[int] = []

    monkeypatch.setattr(cli, "build_spark_session", lambda: fake_spark)

    def fake_metastore(db_path: Path) -> FakeStore:
        store = FakeStore(db_path)
        created_stores.append(store)
        return store

    def fake_run_pipeline(
        business_date: date,
        dataset_ids: list[str] | None,
        spark: FakeSparkSession,
        store: FakeStore,
    ) -> Any:
        seen_dates.append(business_date)
        seen_spark_ids.append(id(spark))
        assert dataset_ids == ["claims"]
        assert store is created_stores[0]
        return type("Artifacts", (), {"datasets": [object(), object()]})()

    monkeypatch.setattr(cli, "Metastore", fake_metastore)
    monkeypatch.setattr(cli, "run_pipeline", fake_run_pipeline)

    result = runner.invoke(
        cli.app,
        [
            "backfill",
            "--from",
            "2025-01-01",
            "--to",
            "2025-01-03",
            "--dataset",
            "claims",
            "--db-path",
            str(tmp_path / "metastore.duckdb"),
        ],
    )

    assert result.exit_code == 0
    assert seen_dates == [date(2025, 1, 1), date(2025, 1, 2), date(2025, 1, 3)]
    assert len(set(seen_spark_ids)) == 1
    assert created_stores[0].close_calls == 1
    assert fake_spark.stop_calls == 1
    assert "Backfill complete for 2025-01-01 to 2025-01-03 (3 day(s), 6 dataset run(s))." in result.stdout


def test_backfill_rejects_reversed_date_window(tmp_path: Path) -> None:
    result = runner.invoke(
        cli.app,
        [
            "backfill",
            "--from",
            "2025-01-03",
            "--to",
            "2025-01-01",
            "--db-path",
            str(tmp_path / "metastore.duckdb"),
        ],
    )

    assert result.exit_code == 2
    assert isinstance(result.exception, SystemExit)


def test_seed_command_uses_shared_seeder(monkeypatch: Any, tmp_path: Path) -> None:
    calls: list[Path] = []

    def fake_seed_metastore(db_path: Path) -> Any:
        calls.append(db_path)
        return type(
            "SeedSummary",
            (),
            {
                "db_path": db_path,
                "dataset_count": 3,
                "glossary_count": 19,
                "team_count": 3,
                "lineage_count": 6,
            },
        )()

    monkeypatch.setattr(cli, "seed_metastore", fake_seed_metastore)
    monkeypatch.setattr(
        cli,
        "render_seed_summary",
        lambda summary: [
            f"Seeded {summary.dataset_count} datasets into {summary.db_path}",
            f"Seeded {summary.glossary_count} glossary terms",
        ],
    )

    result = runner.invoke(
        cli.app,
        ["seed", "--db-path", str(tmp_path / "metastore.duckdb")],
    )

    assert result.exit_code == 0
    assert calls == [tmp_path / "metastore.duckdb"]
    assert "Seeded 3 datasets" in result.stdout


def test_status_command_prints_open_incidents(monkeypatch: Any, tmp_path: Path) -> None:
    created_stores: list[FakeStore] = []

    def fake_metastore(db_path: Path) -> FakeStore:
        store = FakeStore(db_path)
        store.incidents = [
            {
                "incident_id": "inc-001",
                "dataset_id": "claims",
                "rule_id": "system.schema_drift",
                "severity": "warning",
                "status": "open",
            }
        ]
        created_stores.append(store)
        return store

    monkeypatch.setattr(cli, "Metastore", fake_metastore)

    result = runner.invoke(
        cli.app,
        ["status", "--db-path", str(tmp_path / "metastore.duckdb")],
    )

    assert result.exit_code == 0
    assert created_stores[0].bootstrap_calls == 1
    assert created_stores[0].close_calls == 1
    assert "Open incidents: 1" in result.stdout
    assert "inc-001" in result.stdout
