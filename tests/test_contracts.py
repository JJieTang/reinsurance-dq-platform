from __future__ import annotations

from pathlib import Path

import pytest

from src.contracts import ContractLoadError, load_all_contracts, load_contract


CONTRACT_EXPECTATIONS = [
    (
        "contracts/cedents.contract.yaml",
        "cedents",
        "schema_contract.cedents_shape",
        ["cedent_id", "cedent_name", "country", "rating", "onboarded_date"],
    ),
    (
        "contracts/contracts.contract.yaml",
        "contracts",
        "schema_contract.contracts_shape",
        [
            "contract_id",
            "cedent_id",
            "treaty_type",
            "inception_date",
            "expiry_date",
            "premium_eur",
            "currency",
            "line_of_business",
        ],
    ),
    (
        "contracts/claims.contract.yaml",
        "claims",
        "schema_contract.claims_shape",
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
        ],
    ),
]


def test_load_contract_returns_validated_dataset_contract() -> None:
    contract = load_contract("contracts/claims.contract.yaml")

    assert contract.dataset.id == "claims"
    assert contract.dataset.owner_team == "claims-analytics"
    assert any(rule.type == "referential_integrity" for rule in contract.rules)
    assert {"claim_id", "contract_id", "loss_ratio"}.issubset(
        {column.name for column in contract.schema_contract}
    )


def test_load_contract_rejects_invalid_contract_payload(tmp_path: Path) -> None:
    contract_path = tmp_path / "invalid.contract.yaml"
    contract_path.write_text(
        """
dataset:
  name: Broken Contract
  domain: claims
  tier: 1
  sensitivity: confidential
  owner_team: claims-analytics
  business_owner: owner@example.com
  data_steward: steward@example.com
  sla_freshness_hours: 24
  description: Missing the dataset id on purpose.
schema_contract:
  - name: claim_id
    dtype: string
    required: true
rules:
  - id: completeness.claim_id
    type: completeness
    column: claim_id
    max_null_rate: 0.0
    severity: critical
    owner: claims-analytics
    description: Claim id must be present.
    slo:
      target_pass_rate: 1.0
      window_days: 30
""".strip(),
        encoding="utf-8",
    )

    with pytest.raises(ContractLoadError, match=r"dataset\.id: Field required"):
        load_contract(contract_path)


@pytest.mark.parametrize(
    ("contract_path", "dataset_id", "schema_rule_id", "expected_columns"),
    CONTRACT_EXPECTATIONS,
)
def test_each_contract_declares_one_blocking_schema_contract_rule(
    contract_path: str,
    dataset_id: str,
    schema_rule_id: str,
    expected_columns: list[str],
) -> None:
    contract = load_contract(contract_path)

    assert contract.dataset.id == dataset_id
    assert [column.name for column in contract.schema_contract] == expected_columns

    schema_rules = [rule for rule in contract.rules if rule.type == "schema_contract"]
    assert len(schema_rules) == 1
    assert schema_rules[0].id == schema_rule_id
    assert schema_rules[0].severity == "critical"
    assert schema_rules[0].blocking is True


def test_load_all_contracts_preserves_unique_schema_contract_rule_ids() -> None:
    contracts = load_all_contracts()

    schema_rule_ids = [
        rule.id
        for contract in contracts
        for rule in contract.rules
        if rule.type == "schema_contract"
    ]

    assert sorted(contract.dataset.id for contract in contracts) == ["cedents", "claims", "contracts"]
    assert sorted(schema_rule_ids) == [
        "schema_contract.cedents_shape",
        "schema_contract.claims_shape",
        "schema_contract.contracts_shape",
    ]
