from __future__ import annotations

from datetime import date

import pytest

from src.contracts import DatasetContract
from src.pipeline import (
    DEMO_START_DATE,
    business_date_to_day_number,
    resolve_required_dataset_ids,
    resolve_selected_dataset_ids,
)


def make_contract(dataset_id: str, references_dataset: str | None = None) -> DatasetContract:
    rules: list[dict[str, object]] = [
        {
            "id": f"schema_contract.{dataset_id}",
            "type": "schema_contract",
            "severity": "critical",
            "owner": "governance",
            "description": f"{dataset_id} schema must match.",
            "slo": {"target_pass_rate": 1.0, "window_days": 30},
        }
    ]
    if references_dataset is not None:
        rules.append(
            {
                "id": f"referential.{dataset_id}",
                "type": "referential_integrity",
                "column": "foreign_id",
                "references": {
                    "dataset": references_dataset,
                    "column": "id",
                },
                "severity": "critical",
                "owner": "governance",
                "description": f"{dataset_id} must reference {references_dataset}.",
                "slo": {"target_pass_rate": 1.0, "window_days": 30},
            }
        )

    return DatasetContract.model_validate(
        {
            "dataset": {
                "id": dataset_id,
                "name": dataset_id.title(),
                "domain": "claims",
                "tier": 1,
                "sensitivity": "internal",
                "owner_team": "governance",
                "business_owner": "owner@example.com",
                "data_steward": "steward@example.com",
                "sla_freshness_hours": 24,
                "description": f"{dataset_id} dataset for runner tests.",
            },
            "schema_contract": [
                {"name": "id", "dtype": "string", "required": True},
                {"name": "foreign_id", "dtype": "string", "required": False},
            ],
            "rules": rules,
        }
    )


def test_business_date_to_day_number_uses_demo_anchor() -> None:
    assert business_date_to_day_number(DEMO_START_DATE) == 1
    assert business_date_to_day_number(date(2025, 1, 4)) == 4


def test_business_date_to_day_number_rejects_dates_before_demo() -> None:
    with pytest.raises(ValueError, match="before demo start"):
        business_date_to_day_number(date(2024, 12, 31))


def test_resolve_selected_dataset_ids_preserves_order_and_deduplicates() -> None:
    contracts_by_id = {
        "claims": make_contract("claims"),
        "contracts": make_contract("contracts"),
        "cedents": make_contract("cedents"),
    }

    selected_ids = resolve_selected_dataset_ids(
        ["claims", "contracts", "claims"],
        contracts_by_id,
    )

    assert selected_ids == ["claims", "contracts"]


def test_resolve_required_dataset_ids_adds_reference_dependencies() -> None:
    contracts_by_id = {
        "claims": make_contract("claims", references_dataset="contracts"),
        "contracts": make_contract("contracts", references_dataset="cedents"),
        "cedents": make_contract("cedents"),
    }

    required_ids = resolve_required_dataset_ids(["claims"], contracts_by_id)

    assert required_ids == ["claims", "contracts", "cedents"]
