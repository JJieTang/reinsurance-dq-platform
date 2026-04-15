from __future__ import annotations

from pathlib import Path

import pytest

from src.contracts import ContractLoadError, load_contract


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
