from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from api.main import create_app
from src.metastore import Metastore


def test_health_endpoint_returns_ok(tmp_path: Path) -> None:
    app = create_app(store=Metastore(tmp_path / "metastore.duckdb"))

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_docs_endpoint_is_available(tmp_path: Path) -> None:
    app = create_app(store=Metastore(tmp_path / "metastore.duckdb"))

    with TestClient(app) as client:
        response = client.get("/docs")

    assert response.status_code == 200
    assert "Swagger UI" in response.text


def test_openapi_lists_day6_tag_groups(tmp_path: Path) -> None:
    app = create_app(store=Metastore(tmp_path / "metastore.duckdb"))

    with TestClient(app) as client:
        response = client.get("/openapi.json")

    assert response.status_code == 200
    payload = response.json()
    tag_names = {tag["name"] for tag in payload["tags"]}
    assert {
        "system",
        "datasets",
        "incidents",
        "glossary",
        "lineage",
        "search",
    }.issubset(tag_names)


def test_create_app_keeps_injected_metastore_instance(tmp_path: Path) -> None:
    store = Metastore(tmp_path / "metastore.duckdb")
    app = create_app(store=store)

    assert app.state.metastore is store


def test_list_datasets_returns_certification_and_open_incident_count(
    tmp_path: Path,
) -> None:
    app, _store, seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/datasets")

    assert response.status_code == 200
    payload = response.json()
    assert [dataset["dataset_id"] for dataset in payload] == ["claims", "contracts"]
    claims = payload[0]
    assert claims["certification"] == "silver"
    assert claims["open_incident_count"] == 1
    assert claims["current_schema_hash"] == "schema-claims-v2"
    assert seeded["claims_run_day_2"].startswith("claims-20250102-")


def test_get_dataset_detail_includes_columns(tmp_path: Path) -> None:
    app, _store, _seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/datasets/claims")

    assert response.status_code == 200
    payload = response.json()
    assert payload["dataset_id"] == "claims"
    assert payload["open_incident_count"] == 1
    assert [column["column_name"] for column in payload["columns"]] == [
        "claim_id",
        "loss_ratio",
    ]
    assert payload["columns"][1]["sample_values"] == ["0.12", "0.47"]


def test_get_dataset_runs_returns_recent_runs_in_descending_order(tmp_path: Path) -> None:
    app, _store, seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/datasets/claims/runs", params={"limit": 2})

    assert response.status_code == 200
    payload = response.json()
    assert [run["run_id"] for run in payload] == [
        seeded["claims_run_day_2"],
        seeded["claims_run_day_1"],
    ]
    assert payload[0]["pass_rate"] == 1.0
    assert payload[1]["pass_rate"] == 0.0


def test_get_dataset_checks_returns_one_run_of_rule_results(tmp_path: Path) -> None:
    app, _store, seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get(
            "/datasets/claims/checks",
            params={"run_id": seeded["claims_run_day_2"]},
        )

    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 1
    assert payload[0]["rule_id"] == "completeness.loss_ratio"
    assert payload[0]["passed"] is True


def test_get_dataset_trend_groups_points_by_rule(tmp_path: Path) -> None:
    app, _store, _seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/datasets/claims/trend", params={"days": 2})

    assert response.status_code == 200
    payload = response.json()
    assert payload["dataset_id"] == "claims"
    assert payload["days"] == 2
    assert len(payload["series"]) == 1
    series = payload["series"][0]
    assert series["rule_id"] == "completeness.loss_ratio"
    assert [point["pass_rate"] for point in series["points"]] == [0.0, 1.0]
    assert [point["business_date"] for point in series["points"]] == [
        "2025-01-01",
        "2025-01-02",
    ]


def test_get_dataset_checks_returns_404_for_unknown_run(tmp_path: Path) -> None:
    app, _store, _seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/datasets/claims/checks", params={"run_id": "missing-run"})

    assert response.status_code == 404
    assert "No checks found" in response.json()["detail"]


def test_list_incidents_defaults_to_open_only(tmp_path: Path) -> None:
    app, _store, seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/incidents")

    assert response.status_code == 200
    payload = response.json()
    assert [incident["incident_id"] for incident in payload] == [seeded["open_incident_id"]]
    assert payload[0]["status"] == "open"
    assert payload[0]["dataset_id"] == "claims"


def test_list_incidents_supports_status_and_owner_filters(tmp_path: Path) -> None:
    app, _store, seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get(
            "/incidents",
            params={"status": "resolved", "owner_team": "underwriting-platform"},
        )

    assert response.status_code == 200
    payload = response.json()
    assert [incident["incident_id"] for incident in payload] == [seeded["resolved_incident_id"]]
    assert payload[0]["resolved_at"] == "2025-01-02"


def test_patch_incident_updates_triage_fields_without_touching_first_seen(tmp_path: Path) -> None:
    app, store, seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.patch(
            f"/incidents/{seeded['open_incident_id']}",
            json={
                "status": "acknowledged",
                "assigned_to": "zoe.analyst@example.com",
                "notes": "Watching the null-rate spike with upstream ops.",
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "acknowledged"
    assert payload["assigned_to"] == "zoe.analyst@example.com"
    assert payload["notes"] == "Watching the null-rate spike with upstream ops."
    assert payload["first_seen_run_id"] == seeded["claims_run_day_1"]
    assert payload["resolved_at"] is None

    stored = store.get_incident(seeded["open_incident_id"])
    assert stored is not None
    assert stored["first_seen_run_id"] == seeded["claims_run_day_1"]
    assert stored["status"] == "acknowledged"


def test_patch_incident_can_resolve_incident(tmp_path: Path) -> None:
    app, _store, seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.patch(
            f"/incidents/{seeded['open_incident_id']}",
            json={"status": "resolved"},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "resolved"
    assert payload["resolved_at"] is not None


def test_patch_incident_returns_404_for_unknown_id(tmp_path: Path) -> None:
    app, _store, _seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.patch("/incidents/inc-missing", json={"status": "resolved"})

    assert response.status_code == 404
    assert "was not found" in response.json()["detail"]


def build_seeded_api_app(tmp_path: Path) -> tuple[object, Metastore, dict[str, str]]:
    store = Metastore(tmp_path / "metastore.duckdb")
    seeded = seed_api_store(store)
    app = create_app(store=store)
    identifiers = {
        "claims_run_day_1": "claims-20250101-",
        "claims_run_day_2": "claims-20250102-",
    }

    claims_runs = store.list_dataset_runs("claims", limit=2)
    identifiers["claims_run_day_2"] = claims_runs[0]["run_id"]
    identifiers["claims_run_day_1"] = claims_runs[1]["run_id"]
    identifiers.update(seeded)
    return app, store, identifiers


def seed_api_store(store: Metastore) -> dict[str, str]:
    store.bootstrap()
    store.upsert_dataset(
        {
            "dataset_id": "claims",
            "dataset_name": "Claims",
            "domain": "claims",
            "tier": 1,
            "sensitivity": "confidential",
            "owner_team": "claims-analytics",
            "business_owner": "owner@example.com",
            "data_steward": "steward@example.com",
            "sla_freshness_hours": 24,
            "description": "Claims facts for the API tests.",
            "glossary_coverage": 0.9,
            "certification": "silver",
        }
    )
    store.upsert_dataset(
        {
            "dataset_id": "contracts",
            "dataset_name": "Contracts",
            "domain": "underwriting",
            "tier": 2,
            "sensitivity": "internal",
            "owner_team": "underwriting-platform",
            "business_owner": "uw-owner@example.com",
            "data_steward": "uw-steward@example.com",
            "sla_freshness_hours": 24,
            "description": "Contract dimension for API tests.",
            "glossary_coverage": 1.0,
            "certification": "gold",
        }
    )
    store.update_dataset_runtime_metadata(
        dataset_id="claims",
        source_path="data/raw/day_2/claims.csv",
        schema_hash="schema-claims-v2",
    )
    _insert_column(
        store=store,
        dataset_id="claims",
        column_name="claim_id",
        ordinal_position=1,
        data_type="string",
        is_required=True,
        description="Unique claim key.",
        sample_values=["CLM-001", "CLM-002"],
        null_rate=0.0,
        distinct_count=2,
        pii_flag=False,
    )
    _insert_column(
        store=store,
        dataset_id="claims",
        column_name="loss_ratio",
        ordinal_position=2,
        data_type="double",
        is_required=False,
        description="Claim amount divided by premium.",
        sample_values=["0.12", "0.47"],
        null_rate=0.1,
        distinct_count=2,
        pii_flag=False,
    )

    day_1_run_id = store.start_run(
        "claims",
        date(2025, 1, 1),
        started_at=datetime(2025, 1, 1, 8, 0, tzinfo=timezone.utc),
    )
    store.record_check(
        run_id=day_1_run_id,
        dataset_id="claims",
        check_result={
            "rule_id": "completeness.loss_ratio",
            "rule_name": "Loss ratio completeness",
            "rule_type": "completeness",
            "severity": "warning",
            "column_ref": "loss_ratio",
            "passed": False,
            "records_checked": 10,
            "records_failed": 1,
            "failure_rate": 0.1,
            "threshold": "<= 0.05",
            "details": "1 loss_ratio value was null.",
            "checked_at": datetime(2025, 1, 1, 8, 5, tzinfo=timezone.utc),
            "business_date": date(2025, 1, 1),
        },
    )
    store.finish_run(
        run_id=day_1_run_id,
        status="succeeded",
        finished_at=datetime(2025, 1, 1, 8, 10, tzinfo=timezone.utc),
        row_count=10,
        schema_hash="schema-claims-v1",
        pass_rate=0.0,
    )

    day_2_run_id = store.start_run(
        "claims",
        date(2025, 1, 2),
        started_at=datetime(2025, 1, 2, 8, 0, tzinfo=timezone.utc),
    )
    store.record_check(
        run_id=day_2_run_id,
        dataset_id="claims",
        check_result={
            "rule_id": "completeness.loss_ratio",
            "rule_name": "Loss ratio completeness",
            "rule_type": "completeness",
            "severity": "warning",
            "column_ref": "loss_ratio",
            "passed": True,
            "records_checked": 10,
            "records_failed": 0,
            "failure_rate": 0.0,
            "threshold": "<= 0.05",
            "details": "All rows had loss_ratio values.",
            "checked_at": datetime(2025, 1, 2, 8, 5, tzinfo=timezone.utc),
            "business_date": date(2025, 1, 2),
        },
    )
    store.finish_run(
        run_id=day_2_run_id,
        status="succeeded",
        finished_at=datetime(2025, 1, 2, 8, 10, tzinfo=timezone.utc),
        row_count=10,
        schema_hash="schema-claims-v2",
        pass_rate=1.0,
    )

    contracts_run_id = store.start_run(
        "contracts",
        date(2025, 1, 2),
        started_at=datetime(2025, 1, 2, 7, 0, tzinfo=timezone.utc),
    )
    store.finish_run(
        run_id=contracts_run_id,
        status="succeeded",
        finished_at=datetime(2025, 1, 2, 7, 5, tzinfo=timezone.utc),
        row_count=20,
        schema_hash="schema-contracts-v1",
        pass_rate=1.0,
    )

    open_incident_id = store.create_incident(
        dataset_id="claims",
        rule_id="completeness.loss_ratio",
        severity="warning",
        title="Loss ratio completeness",
        description="Still watching null loss_ratio values.",
        first_seen_run_id=day_1_run_id,
        last_seen_run_id=day_2_run_id,
        opened_at=date(2025, 1, 1),
        last_seen_date=date(2025, 1, 2),
        assigned_team="claims-analytics",
    )
    resolved_incident_id = store.create_incident(
        dataset_id="contracts",
        rule_id="volume.contracts",
        severity="critical",
        title="Contracts volume anomaly",
        description="Contract row count dropped below the rolling baseline.",
        first_seen_run_id=contracts_run_id,
        last_seen_run_id=contracts_run_id,
        opened_at=date(2025, 1, 2),
        last_seen_date=date(2025, 1, 2),
        assigned_team="underwriting-platform",
    )
    store.update_incident(
        resolved_incident_id,
        status="resolved",
        assigned_to="nina.lead@example.com",
        notes="Upstream batch replayed and counts recovered.",
    )
    store.connect().execute(
        """
        UPDATE incidents
        SET resolved_at = ?
        WHERE incident_id = ?
        """,
        [date(2025, 1, 2), resolved_incident_id],
    )
    return {
        "open_incident_id": open_incident_id,
        "resolved_incident_id": resolved_incident_id,
    }


def _insert_column(
    store: Metastore,
    dataset_id: str,
    column_name: str,
    ordinal_position: int,
    data_type: str,
    is_required: bool,
    description: str,
    sample_values: list[str],
    null_rate: float,
    distinct_count: int,
    pii_flag: bool,
) -> None:
    store.connect().execute(
        """
        INSERT INTO columns (
            dataset_id,
            column_name,
            ordinal_position,
            data_type,
            is_required,
            description,
            null_rate,
            distinct_count,
            sample_values,
            pii_flag,
            updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            dataset_id,
            column_name,
            ordinal_position,
            data_type,
            is_required,
            description,
            null_rate,
            distinct_count,
            json.dumps(sample_values),
            pii_flag,
            datetime(2025, 1, 2, 9, 0, tzinfo=timezone.utc),
        ],
    )
