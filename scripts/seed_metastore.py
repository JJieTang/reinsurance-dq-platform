from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import typer
import yaml
from pydantic import ValidationError

from src.contracts import DatasetContract, load_all_contracts
from src.metastore import Metastore
from src.metastore.seed_models import (
    GlossaryConfig,
    GlossaryTermConfig,
    LineageConfig,
    OwnersConfig,
)

app = typer.Typer(add_completion=False)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "metastore.duckdb"
GLOSSARY_PATH = PROJECT_ROOT / "config" / "glossary.yaml"
OWNERS_PATH = PROJECT_ROOT / "config" / "owners.yaml"
LINEAGE_PATH = PROJECT_ROOT / "config" / "lineage.yaml"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def read_yaml_mapping(path: Path) -> dict[str, Any]:
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"expected a top-level mapping in {path}")
    return payload


def load_glossary_config(path: Path) -> GlossaryConfig:
    return _validate_yaml_model(path, GlossaryConfig)


def load_owners_config(path: Path) -> OwnersConfig:
    return _validate_yaml_model(path, OwnersConfig)


def load_lineage_config(path: Path) -> LineageConfig:
    return _validate_yaml_model(path, LineageConfig)


def dataset_record_from_contract(contract: DatasetContract) -> dict[str, Any]:
    dataset = contract.dataset
    glossary_links = sum(1 for column in contract.schema_contract if column.glossary_term)
    glossary_coverage = glossary_links / len(contract.schema_contract)

    return {
        "dataset_id": dataset.id,
        "dataset_name": dataset.name,
        "domain": dataset.domain,
        "tier": dataset.tier,
        "sensitivity": dataset.sensitivity,
        "owner_team": dataset.owner_team,
        "business_owner": dataset.business_owner,
        "data_steward": dataset.data_steward,
        "sla_freshness_hours": dataset.sla_freshness_hours,
        "description": dataset.description,
        "glossary_coverage": glossary_coverage,
    }


def seed_columns(store: Metastore, contract: DatasetContract) -> None:
    now = utc_now()
    connection = store.connect()

    for position, column in enumerate(contract.schema_contract, start=1):
        connection.execute(
            """
            INSERT INTO columns (
                dataset_id,
                column_name,
                ordinal_position,
                data_type,
                is_required,
                glossary_term_id,
                description,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (dataset_id, column_name) DO UPDATE SET
                ordinal_position = EXCLUDED.ordinal_position,
                data_type = EXCLUDED.data_type,
                is_required = EXCLUDED.is_required,
                glossary_term_id = EXCLUDED.glossary_term_id,
                description = EXCLUDED.description,
                updated_at = EXCLUDED.updated_at
            """,
            [
                contract.dataset.id,
                column.name,
                position,
                column.dtype,
                column.required,
                column.glossary_term,
                column.description,
                now,
            ],
        )


def seed_glossary_terms(store: Metastore, glossary_path: Path) -> None:
    now = utc_now()
    glossary = load_glossary_config(glossary_path)
    connection = store.connect()

    for term in glossary.terms:
        connection.execute(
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
            ON CONFLICT (term_id) DO UPDATE SET
                term_name = EXCLUDED.term_name,
                domain = EXCLUDED.domain,
                definition = EXCLUDED.definition,
                owner = EXCLUDED.owner,
                used_in = EXCLUDED.used_in,
                updated_at = EXCLUDED.updated_at
            """,
            [
                term.id,
                term.name,
                term.domain,
                term.definition,
                term.owner,
                json.dumps([usage.model_dump() for usage in term.used_in]),
                now,
                now,
            ],
        )


def seed_teams(store: Metastore, owners_path: Path) -> None:
    now = utc_now()
    owners = load_owners_config(owners_path)
    connection = store.connect()

    for team in owners.teams:
        connection.execute(
            """
            INSERT INTO teams (
                team_id,
                team_name,
                manager,
                slack_channel,
                pager_rotation,
                responsibilities,
                created_at,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (team_id) DO UPDATE SET
                team_name = EXCLUDED.team_name,
                manager = EXCLUDED.manager,
                slack_channel = EXCLUDED.slack_channel,
                pager_rotation = EXCLUDED.pager_rotation,
                responsibilities = EXCLUDED.responsibilities,
                updated_at = EXCLUDED.updated_at
            """,
            [
                team.id,
                team.name,
                team.manager,
                team.slack_channel,
                team.pager_rotation,
                json.dumps(team.responsibilities),
                now,
                now,
            ],
        )


def seed_lineage(store: Metastore, lineage_path: Path) -> None:
    now = utc_now()
    lineage = load_lineage_config(lineage_path)
    nodes = {node.id: node for node in lineage.nodes}
    connection = store.connect()

    for edge in lineage.edges:
        if edge.from_ not in nodes or edge.to not in nodes:
            raise ValueError(
                f"lineage edge references unknown nodes: {edge.from_} -> {edge.to}"
            )
        from_node = nodes[edge.from_]
        to_node = nodes[edge.to]
        edge_id = f"{edge.from_}->{edge.to}"
        connection.execute(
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
            ON CONFLICT (edge_id) DO UPDATE SET
                from_label = EXCLUDED.from_label,
                from_layer = EXCLUDED.from_layer,
                from_dataset_id = EXCLUDED.from_dataset_id,
                to_label = EXCLUDED.to_label,
                to_layer = EXCLUDED.to_layer,
                to_dataset_id = EXCLUDED.to_dataset_id,
                transformation = EXCLUDED.transformation
            """,
            [
                edge_id,
                edge.from_,
                from_node.label,
                from_node.layer,
                from_node.dataset,
                edge.to,
                to_node.label,
                to_node.layer,
                to_node.dataset,
                edge.transformation,
                now,
            ],
        )


def validate_contract_glossary_terms(
    contracts: list[DatasetContract],
    glossary_terms: list[GlossaryTermConfig],
) -> None:
    valid_term_ids = {term.id for term in glossary_terms}
    missing_refs: list[str] = []

    for contract in contracts:
        for column in contract.schema_contract:
            if column.glossary_term and column.glossary_term not in valid_term_ids:
                missing_refs.append(
                    f"{contract.dataset.id}.{column.name} -> {column.glossary_term}"
                )

    if missing_refs:
        missing_text = ", ".join(missing_refs)
        raise ValueError(f"unknown glossary term references in contracts: {missing_text}")


def print_summary(store: Metastore) -> None:
    connection = store.connect()
    dataset_count = connection.execute("SELECT COUNT(*) FROM datasets").fetchone()[0]
    glossary_count = connection.execute("SELECT COUNT(*) FROM glossary_terms").fetchone()[0]
    team_count = connection.execute("SELECT COUNT(*) FROM teams").fetchone()[0]
    lineage_count = connection.execute("SELECT COUNT(*) FROM lineage_edges").fetchone()[0]

    typer.echo(f"Seeded {dataset_count} datasets into {store.db_path}")
    typer.echo(f"Seeded {glossary_count} glossary terms")
    typer.echo(f"Seeded {team_count} teams")
    typer.echo(f"Seeded {lineage_count} lineage edges")


def _validate_yaml_model(path: Path, model_type: type[Any]) -> Any:
    payload = read_yaml_mapping(path)
    try:
        return model_type.model_validate(payload)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        )
        raise ValueError(f"invalid config in {path}: {details}") from exc


@app.command()
def main(
    db_path: Path = typer.Option(
        DEFAULT_DB_PATH,
        "--db-path",
        help="DuckDB file to create or update.",
    ),
) -> None:
    store = Metastore(db_path)
    contracts = load_all_contracts()
    glossary = load_glossary_config(GLOSSARY_PATH)
    transaction_started = False

    try:
        validate_contract_glossary_terms(contracts, glossary.terms)
        store.bootstrap()
        connection = store.connect()
        connection.execute("BEGIN")
        transaction_started = True

        for contract in contracts:
            store.upsert_dataset(dataset_record_from_contract(contract))
            seed_columns(store, contract)

        seed_glossary_terms(store, GLOSSARY_PATH)
        seed_teams(store, OWNERS_PATH)
        seed_lineage(store, LINEAGE_PATH)
        connection.execute("COMMIT")
        transaction_started = False
        print_summary(store)
    except Exception:
        if transaction_started:
            store.connect().execute("ROLLBACK")
        raise
    finally:
        store.close()


if __name__ == "__main__":
    app()
