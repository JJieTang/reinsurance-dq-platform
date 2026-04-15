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


def test_get_dataset_checks_returns_empty_list_for_existing_run_without_checks(
    tmp_path: Path,
) -> None:
    app, _store, seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get(
            "/datasets/claims/checks",
            params={"run_id": seeded["claims_failed_run_id"]},
        )

    assert response.status_code == 200
    assert response.json() == []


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
    assert "Run 'missing-run' was not found." == response.json()["detail"]


def test_get_dataset_checks_rejects_run_id_from_another_dataset(tmp_path: Path) -> None:
    app, _store, seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get(
            "/datasets/claims/checks",
            params={"run_id": seeded["contracts_run_id"]},
        )

    assert response.status_code == 400
    assert "belongs to dataset 'contracts'" in response.json()["detail"]


def test_list_incidents_defaults_to_open_only(tmp_path: Path) -> None:
    app, _store, seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/incidents")

    assert response.status_code == 200
    payload = response.json()
    assert [incident["incident_id"] for incident in payload] == [seeded["open_incident_id"]]
    assert payload[0]["status"] == "open"
    assert payload[0]["dataset_id"] == "claims"


def test_list_incidents_accepts_all_statuses_filter(tmp_path: Path) -> None:
    app, _store, seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/incidents", params={"status": "all"})

    assert response.status_code == 200
    payload = response.json()
    assert {incident["incident_id"] for incident in payload} == {
        seeded["open_incident_id"],
        seeded["resolved_incident_id"],
    }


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


def test_list_incidents_rejects_blank_status_value(tmp_path: Path) -> None:
    app, _store, _seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/incidents", params={"status": ""})

    assert response.status_code == 422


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


def test_list_glossary_terms_returns_business_terms(tmp_path: Path) -> None:
    app, _store, _seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/glossary")

    assert response.status_code == 200
    payload = response.json()
    assert [term["term_id"] for term in payload] == ["claim_amount", "loss_ratio"]
    assert payload[1]["used_in"] == [{"dataset": "claims", "column": "loss_ratio"}]


def test_get_glossary_term_returns_one_term_detail(tmp_path: Path) -> None:
    app, _store, _seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/glossary/loss_ratio")

    assert response.status_code == 200
    payload = response.json()
    assert payload["term_name"] == "Loss Ratio"
    assert payload["domain"] == "claims"


def test_get_lineage_returns_nodes_and_edges(tmp_path: Path) -> None:
    app, _store, _seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/lineage")

    assert response.status_code == 200
    payload = response.json()
    assert len(payload["nodes"]) == 3
    assert len(payload["edges"]) == 2
    edge_ids = {edge["edge_id"] for edge in payload["edges"]}
    assert edge_ids == {
        "raw.contracts->raw.claims",
        "raw.claims->reporting.loss_ratios",
    }


def test_get_dataset_quarantine_returns_decoded_row_payloads(tmp_path: Path) -> None:
    app, _store, _seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/datasets/claims/quarantine", params={"limit": 2})

    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 2
    assert payload[0]["dataset_id"] == "claims"
    assert payload[0]["rule_id"] == "referential.contract_id"
    assert payload[0]["row_payload"]["claim_id"] == "CLM-003"
    assert payload[1]["row_payload"]["contract_id"] is None


def test_get_dataset_quarantine_returns_empty_list_when_dataset_has_no_samples(
    tmp_path: Path,
) -> None:
    app, _store, _seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/datasets/contracts/quarantine")

    assert response.status_code == 200
    assert response.json() == []


def test_get_dataset_quarantine_returns_404_for_unknown_dataset(tmp_path: Path) -> None:
    app, _store, _seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/datasets/missing/quarantine")

    assert response.status_code == 404
    assert "Dataset 'missing' was not found." == response.json()["detail"]


def test_search_returns_matching_datasets_ordered_by_relevance(tmp_path: Path) -> None:
    app, _store, _seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/search", params={"q": "claims"})

    assert response.status_code == 200
    payload = response.json()
    assert [dataset["dataset_id"] for dataset in payload] == ["claims"]
    assert payload[0]["open_incident_count"] == 1


def test_search_can_match_owner_team_metadata(tmp_path: Path) -> None:
    app, _store, _seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/search", params={"q": "underwriting-platform"})

    assert response.status_code == 200
    payload = response.json()
    assert [dataset["dataset_id"] for dataset in payload] == ["contracts"]


def test_search_rejects_blank_query_string(tmp_path: Path) -> None:
    app, _store, _seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/search", params={"q": ""})

    assert response.status_code == 422


def test_get_glossary_term_returns_404_for_unknown_term(tmp_path: Path) -> None:
    app, _store, _seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        response = client.get("/glossary/missing-term")

    assert response.status_code == 404
    assert "was not found" in response.json()["detail"]


def test_dataset_and_glossary_lists_support_limit_parameter(tmp_path: Path) -> None:
    app, _store, _seeded = build_seeded_api_app(tmp_path)

    with TestClient(app) as client:
        datasets_response = client.get("/datasets", params={"limit": 1})
        glossary_response = client.get("/glossary", params={"limit": 1})

    assert datasets_response.status_code == 200
    assert len(datasets_response.json()) == 1
    assert glossary_response.status_code == 200
    assert len(glossary_response.json()) == 1


def test_localhost_origin_receives_cors_header(tmp_path: Path) -> None:
    app = create_app(store=Metastore(tmp_path / "metastore.duckdb"))

    with TestClient(app) as client:
        response = client.get("/health", headers={"Origin": "http://localhost:8501"})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:8501"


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
    claims_failed_run_id = store.start_run(
        "claims",
        date(2024, 12, 31),
        started_at=datetime(2024, 12, 31, 8, 0, tzinfo=timezone.utc),
    )
    store.finish_run(
        run_id=claims_failed_run_id,
        status="failed",
        finished_at=datetime(2024, 12, 31, 8, 3, tzinfo=timezone.utc),
        error_message="Upstream file missing; checks were not executed.",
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
    _insert_glossary_term(
        store=store,
        term_id="claim_amount",
        term_name="Claim Amount",
        domain="claims",
        definition="Monetary amount booked on a claim.",
        owner="governance.ops@example.com",
        used_in=[{"dataset": "claims", "column": "claim_amount_eur"}],
    )
    _insert_glossary_term(
        store=store,
        term_id="loss_ratio",
        term_name="Loss Ratio",
        domain="claims",
        definition="Ratio of claim amount to premium.",
        owner="governance.ops@example.com",
        used_in=[{"dataset": "claims", "column": "loss_ratio"}],
    )
    _insert_lineage_edge(
        store=store,
        edge_id="raw.contracts->raw.claims",
        from_node_id="raw.contracts",
        from_label="Raw Contracts",
        from_layer="raw",
        from_dataset_id="contracts",
        to_node_id="raw.claims",
        to_label="Raw Claims",
        to_layer="raw",
        to_dataset_id="claims",
        transformation="Contract context attached to claims.",
    )
    _insert_lineage_edge(
        store=store,
        edge_id="raw.claims->reporting.loss_ratios",
        from_node_id="raw.claims",
        from_label="Raw Claims",
        from_layer="raw",
        from_dataset_id="claims",
        to_node_id="reporting.loss_ratios",
        to_label="Reporting Loss Ratios",
        to_layer="reporting",
        to_dataset_id="claims",
        transformation="Aggregated profitability reporting.",
    )
    _insert_quarantine_row(
        store=store,
        quarantine_id="q-001",
        run_id=day_2_run_id,
        dataset_id="claims",
        rule_id="completeness.contract_id",
        business_date=date(2025, 1, 2),
        row_payload={"claim_id": "CLM-002", "contract_id": None},
    )
    _insert_quarantine_row(
        store=store,
        quarantine_id="q-002",
        run_id=day_2_run_id,
        dataset_id="claims",
        rule_id="referential.contract_id",
        business_date=date(2025, 1, 2),
        row_payload={"claim_id": "CLM-003", "contract_id": "CTR-MISSING"},
    )
    return {
        "claims_failed_run_id": claims_failed_run_id,
        "contracts_run_id": contracts_run_id,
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


def _insert_glossary_term(
    store: Metastore,
    term_id: str,
    term_name: str,
    domain: str,
    definition: str,
    owner: str,
    used_in: list[dict[str, str]],
) -> None:
    store.connect().execute(
        """
        INSERT INTO glossary_terms (
            term_id,
            term_name,
            domain,
            definition,
            owner,
            used_in,
            created_at,
            updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            term_id,
            term_name,
            domain,
            definition,
            owner,
            json.dumps(used_in),
            datetime(2025, 1, 2, 10, 0, tzinfo=timezone.utc),
            datetime(2025, 1, 2, 10, 0, tzinfo=timezone.utc),
        ],
    )


def _insert_lineage_edge(
    store: Metastore,
    edge_id: str,
    from_node_id: str,
    from_label: str,
    from_layer: str,
    from_dataset_id: str | None,
    to_node_id: str,
    to_label: str,
    to_layer: str,
    to_dataset_id: str | None,
    transformation: str,
) -> None:
    store.connect().execute(
        """
        INSERT INTO lineage_edges (
            edge_id,
            from_node_id,
            from_label,
            from_layer,
            from_dataset_id,
            to_node_id,
            to_label,
            to_layer,
            to_dataset_id,
            transformation,
            created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            edge_id,
            from_node_id,
            from_label,
            from_layer,
            from_dataset_id,
            to_node_id,
            to_label,
            to_layer,
            to_dataset_id,
            transformation,
            datetime(2025, 1, 2, 11, 0, tzinfo=timezone.utc),
        ],
    )


def _insert_quarantine_row(
    store: Metastore,
    quarantine_id: str,
    run_id: str,
    dataset_id: str,
    rule_id: str,
    business_date: date,
    row_payload: dict[str, object],
) -> None:
    store.connect().execute(
        """
        INSERT INTO quarantine (
            quarantine_id,
            run_id,
            dataset_id,
            rule_id,
            business_date,
            captured_at,
            row_payload
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            quarantine_id,
            run_id,
            dataset_id,
            rule_id,
            business_date,
            datetime(2025, 1, 2, 12, 0, tzinfo=timezone.utc),
            json.dumps(row_payload),
        ],
    )
