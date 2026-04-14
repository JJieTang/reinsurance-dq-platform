from __future__ import annotations

from pathlib import Path

import yaml
from pydantic import ValidationError

from src.contracts.models import DatasetContract

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONTRACTS_DIR = PROJECT_ROOT / "contracts"


class ContractLoadError(ValueError):
    """Raised when a contract file cannot be read or validated."""


def load_contract(contract_path: str | Path) -> DatasetContract:
    """Load one dataset contract YAML file and validate it."""
    path = Path(contract_path)
    if not path.is_absolute():
        path = PROJECT_ROOT / path

    if not path.exists():
        raise ContractLoadError(f"contract file does not exist: {path}")
    if path.suffix not in {".yaml", ".yml"}:
        raise ContractLoadError(f"contract file must be YAML: {path}")

    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ContractLoadError(f"invalid YAML in {path}: {exc}") from exc

    if not isinstance(payload, dict):
        raise ContractLoadError(f"contract file must contain a top-level mapping: {path}")

    try:
        return DatasetContract.model_validate(payload)
    except ValidationError as exc:
        raise ContractLoadError(_format_validation_error(path, exc)) from exc


def load_all_contracts(contracts_dir: str | Path = DEFAULT_CONTRACTS_DIR) -> list[DatasetContract]:
    """Load every `*.contract.yaml` file from the contracts directory."""
    directory = Path(contracts_dir)
    if not directory.is_absolute():
        directory = PROJECT_ROOT / directory

    if not directory.exists():
        raise ContractLoadError(f"contracts directory does not exist: {directory}")
    if not directory.is_dir():
        raise ContractLoadError(f"contracts path is not a directory: {directory}")

    contract_paths = sorted(directory.glob("*.contract.yaml"))
    if not contract_paths:
        raise ContractLoadError(f"no contract files found in {directory}")

    return [load_contract(path) for path in contract_paths]


def _format_validation_error(path: Path, exc: ValidationError) -> str:
    first_error = exc.errors()[0]
    location = ".".join(str(part) for part in first_error["loc"])
    message = first_error["msg"]
    return f"contract validation failed for {path} at '{location}': {message}"
