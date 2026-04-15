from __future__ import annotations

from collections.abc import Mapping
from contextlib import contextmanager
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "metastore.duckdb"
SCHEMA_PATH = Path(__file__).with_name("schema.sql")


class Metastore:
    """Small DuckDB-backed repository for metadata, run history, and check results."""

    def __init__(self, db_path: str | Path = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self._connection: duckdb.DuckDBPyConnection | None = None

    def connect(self) -> duckdb.DuckDBPyConnection:
        """Return a lazily opened DuckDB connection."""
        if self._connection is None:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
            self._connection = duckdb.connect(str(self.db_path))
        return self._connection

    def close(self) -> None:
        """Close the cached DuckDB connection if one is open."""
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def bootstrap(self) -> None:
        """Create the metastore tables if they do not already exist."""
        schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
        self.connect().execute(schema_sql)

    @contextmanager
    def transaction(self) -> Any:
        """Wrap a block in a DuckDB transaction."""
        connection = self.connect()
        connection.execute("BEGIN")
        try:
            yield connection
        except Exception:
            connection.execute("ROLLBACK")
            raise
        else:
            connection.execute("COMMIT")

    def start_run(
        self,
        dataset_id: str,
        business_date: date,
        status: str = "running",
        started_at: datetime | None = None,
    ) -> str:
        """Insert a run row and return the generated run identifier."""
        run_id = f"{dataset_id}-{business_date:%Y%m%d}-{uuid4().hex[:8]}"
        started_timestamp = started_at or _utc_now()

        self.connect().execute(
            """
            INSERT INTO runs (
                run_id,
                dataset_id,
                business_date,
                status,
                started_at
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            [run_id, dataset_id, business_date, status, started_timestamp],
        )
        return run_id

    def finish_run(
        self,
        run_id: str,
        status: str,
        finished_at: datetime | None = None,
        row_count: int | None = None,
        schema_hash: str | None = None,
        pass_rate: float | None = None,
        error_message: str | None = None,
    ) -> None:
        """Mark a run as finished and persist its summary fields."""
        finished_timestamp = finished_at or _utc_now()

        self.connect().execute(
            """
            UPDATE runs
            SET status = ?,
                finished_at = ?,
                row_count = ?,
                schema_hash = ?,
                pass_rate = ?,
                error_message = ?
            WHERE run_id = ?
            """,
            [
                status,
                finished_timestamp,
                row_count,
                schema_hash,
                pass_rate,
                error_message,
                run_id,
            ],
        )

    def upsert_dataset(self, dataset: Mapping[str, Any]) -> None:
        """Insert or update a dataset metadata record."""
        now = _utc_now()
        search_document = _build_search_document(dataset)

        self.connect().execute(
            """
            INSERT INTO datasets (
                dataset_id,
                dataset_name,
                domain,
                tier,
                sensitivity,
                owner_team,
                business_owner,
                data_steward,
                sla_freshness_hours,
                description,
                source_path,
                current_schema_hash,
                certification,
                glossary_coverage,
                search_document,
                created_at,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (dataset_id) DO UPDATE SET
                dataset_name = EXCLUDED.dataset_name,
                domain = EXCLUDED.domain,
                tier = EXCLUDED.tier,
                sensitivity = EXCLUDED.sensitivity,
                owner_team = EXCLUDED.owner_team,
                business_owner = EXCLUDED.business_owner,
                data_steward = EXCLUDED.data_steward,
                sla_freshness_hours = EXCLUDED.sla_freshness_hours,
                description = EXCLUDED.description,
                source_path = EXCLUDED.source_path,
                current_schema_hash = EXCLUDED.current_schema_hash,
                certification = EXCLUDED.certification,
                glossary_coverage = EXCLUDED.glossary_coverage,
                search_document = EXCLUDED.search_document,
                updated_at = EXCLUDED.updated_at
            """,
            [
                dataset["dataset_id"],
                dataset["dataset_name"],
                dataset["domain"],
                dataset["tier"],
                dataset["sensitivity"],
                dataset["owner_team"],
                dataset["business_owner"],
                dataset["data_steward"],
                dataset["sla_freshness_hours"],
                dataset.get("description"),
                dataset.get("source_path"),
                dataset.get("current_schema_hash"),
                dataset.get("certification", "uncertified"),
                dataset.get("glossary_coverage", 0.0),
                search_document,
                now,
                now,
            ],
        )

    def get_dataset_schema_hash(self, dataset_id: str) -> str | None:
        """Return the current stored schema hash for a dataset, if any."""
        row = self.connect().execute(
            """
            SELECT current_schema_hash
            FROM datasets
            WHERE dataset_id = ?
            """,
            [dataset_id],
        ).fetchone()
        if row is None:
            return None
        return row[0]

    def get_dataset_record(self, dataset_id: str) -> dict[str, Any] | None:
        """Return one dataset metadata record as a dictionary."""
        row = self.connect().execute(
            """
            SELECT dataset_id,
                   dataset_name,
                   domain,
                   tier,
                   sensitivity,
                   owner_team,
                   business_owner,
                   data_steward,
                   sla_freshness_hours,
                   description,
                   source_path,
                   current_schema_hash,
                   certification,
                   glossary_coverage
            FROM datasets
            WHERE dataset_id = ?
            """,
            [dataset_id],
        ).fetchone()
        if row is None:
            return None

        return {
            "dataset_id": row[0],
            "dataset_name": row[1],
            "domain": row[2],
            "tier": row[3],
            "sensitivity": row[4],
            "owner_team": row[5],
            "business_owner": row[6],
            "data_steward": row[7],
            "sla_freshness_hours": row[8],
            "description": row[9],
            "source_path": row[10],
            "current_schema_hash": row[11],
            "certification": row[12],
            "glossary_coverage": row[13],
        }

    def get_dataset_summary_record(self, dataset_id: str) -> dict[str, Any] | None:
        """Return one dataset summary row including current open incident count."""
        row = self.connect().execute(
            """
            SELECT datasets.dataset_id,
                   datasets.dataset_name,
                   datasets.domain,
                   datasets.tier,
                   datasets.sensitivity,
                   datasets.owner_team,
                   datasets.business_owner,
                   datasets.data_steward,
                   datasets.sla_freshness_hours,
                   datasets.description,
                   datasets.source_path,
                   datasets.current_schema_hash,
                   datasets.certification,
                   datasets.glossary_coverage,
                   COALESCE(incident_counts.open_incident_count, 0) AS open_incident_count
            FROM datasets
            LEFT JOIN (
                SELECT dataset_id, COUNT(*) AS open_incident_count
                FROM incidents
                WHERE status = 'open'
                GROUP BY dataset_id
            ) AS incident_counts
              ON datasets.dataset_id = incident_counts.dataset_id
            WHERE datasets.dataset_id = ?
            """,
            [dataset_id],
        ).fetchone()
        if row is None:
            return None

        return {
            "dataset_id": row[0],
            "dataset_name": row[1],
            "domain": row[2],
            "tier": row[3],
            "sensitivity": row[4],
            "owner_team": row[5],
            "business_owner": row[6],
            "data_steward": row[7],
            "sla_freshness_hours": row[8],
            "description": row[9],
            "source_path": row[10],
            "current_schema_hash": row[11],
            "certification": row[12],
            "glossary_coverage": row[13],
            "open_incident_count": row[14],
        }

    def list_datasets(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return all datasets with their current open incident count."""
        rows = self.connect().execute(
            """
            SELECT datasets.dataset_id,
                   datasets.dataset_name,
                   datasets.domain,
                   datasets.tier,
                   datasets.sensitivity,
                   datasets.owner_team,
                   datasets.business_owner,
                   datasets.data_steward,
                   datasets.sla_freshness_hours,
                   datasets.description,
                   datasets.source_path,
                   datasets.current_schema_hash,
                   datasets.certification,
                   datasets.glossary_coverage,
                   COALESCE(incident_counts.open_incident_count, 0) AS open_incident_count
            FROM datasets
            LEFT JOIN (
                SELECT dataset_id, COUNT(*) AS open_incident_count
                FROM incidents
                WHERE status = 'open'
                GROUP BY dataset_id
            ) AS incident_counts
              ON datasets.dataset_id = incident_counts.dataset_id
            ORDER BY datasets.domain, datasets.dataset_name, datasets.dataset_id
            LIMIT ?
            """,
            [limit],
        ).fetchall()
        return [
            {
                "dataset_id": row[0],
                "dataset_name": row[1],
                "domain": row[2],
                "tier": row[3],
                "sensitivity": row[4],
                "owner_team": row[5],
                "business_owner": row[6],
                "data_steward": row[7],
                "sla_freshness_hours": row[8],
                "description": row[9],
                "source_path": row[10],
                "current_schema_hash": row[11],
                "certification": row[12],
                "glossary_coverage": row[13],
                "open_incident_count": row[14],
            }
            for row in rows
        ]

    def count_open_incidents(self, dataset_id: str) -> int:
        """Return how many incidents are still open for a dataset."""
        row = self.connect().execute(
            """
            SELECT COUNT(*)
            FROM incidents
            WHERE dataset_id = ?
              AND status = 'open'
            """,
            [dataset_id],
        ).fetchone()
        if row is None:
            return 0
        return int(row[0])

    def get_dataset_columns(self, dataset_id: str) -> list[dict[str, Any]]:
        """Return catalog column metadata for one dataset."""
        rows = self.connect().execute(
            """
            SELECT column_name,
                   ordinal_position,
                   data_type,
                   is_required,
                   glossary_term_id,
                   description,
                   last_profiled_run_id,
                   null_rate,
                   distinct_count,
                   sample_values,
                   pii_flag,
                   updated_at
            FROM columns
            WHERE dataset_id = ?
            ORDER BY ordinal_position NULLS LAST, column_name
            """,
            [dataset_id],
        ).fetchall()
        return [
            {
                "column_name": row[0],
                "ordinal_position": row[1],
                "data_type": row[2],
                "is_required": row[3],
                "glossary_term_id": row[4],
                "description": row[5],
                "last_profiled_run_id": row[6],
                "null_rate": row[7],
                "distinct_count": row[8],
                "sample_values": json.loads(row[9]) if row[9] else [],
                "pii_flag": row[10],
                "updated_at": row[11],
            }
            for row in rows
        ]

    def list_dataset_runs(
        self,
        dataset_id: str,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Return the most recent runs for a dataset."""
        rows = self.connect().execute(
            """
            SELECT run_id,
                   business_date,
                   status,
                   started_at,
                   finished_at,
                   row_count,
                   schema_hash,
                   pass_rate,
                   error_message
            FROM runs
            WHERE dataset_id = ?
            ORDER BY business_date DESC, started_at DESC, run_id DESC
            LIMIT ?
            """,
            [dataset_id, limit],
        ).fetchall()
        return [
            {
                "run_id": row[0],
                "business_date": row[1],
                "status": row[2],
                "started_at": row[3],
                "finished_at": row[4],
                "row_count": row[5],
                "schema_hash": row[6],
                "pass_rate": row[7],
                "error_message": row[8],
            }
            for row in rows
        ]

    def list_dataset_checks(
        self,
        dataset_id: str,
        run_id: str,
    ) -> list[dict[str, Any]]:
        """Return all persisted check results for one dataset run."""
        rows = self.connect().execute(
            """
            SELECT rule_id,
                   rule_name,
                   rule_type,
                   severity,
                   column_ref,
                   passed,
                   records_checked,
                   records_failed,
                   failure_rate,
                   threshold_value,
                   details,
                   checked_at,
                   business_date
            FROM checks
            WHERE dataset_id = ?
              AND run_id = ?
            ORDER BY checked_at, rule_id
            """,
            [dataset_id, run_id],
        ).fetchall()
        return [
            {
                "rule_id": row[0],
                "rule_name": row[1],
                "rule_type": row[2],
                "severity": row[3],
                "column_ref": row[4],
                "passed": row[5],
                "records_checked": row[6],
                "records_failed": row[7],
                "failure_rate": row[8],
                "threshold": row[9],
                "details": row[10],
                "checked_at": row[11],
                "business_date": row[12],
            }
            for row in rows
        ]

    def get_run_record(self, run_id: str) -> dict[str, Any] | None:
        """Return one run record so API handlers can validate cross-resource references."""
        row = self.connect().execute(
            """
            SELECT run_id,
                   dataset_id,
                   business_date,
                   status,
                   started_at,
                   finished_at,
                   row_count,
                   schema_hash,
                   pass_rate,
                   error_message
            FROM runs
            WHERE run_id = ?
            """,
            [run_id],
        ).fetchone()
        if row is None:
            return None

        return {
            "run_id": row[0],
            "dataset_id": row[1],
            "business_date": row[2],
            "status": row[3],
            "started_at": row[4],
            "finished_at": row[5],
            "row_count": row[6],
            "schema_hash": row[7],
            "pass_rate": row[8],
            "error_message": row[9],
        }

    def list_dataset_rule_trends(
        self,
        dataset_id: str,
        days: int = 30,
    ) -> list[dict[str, Any]]:
        """Return daily pass rates for each rule using the latest run date as the anchor."""
        latest_business_date = self.get_latest_run_date(dataset_id)
        if latest_business_date is None:
            return []

        cutoff_date = latest_business_date - timedelta(days=max(days - 1, 0))
        rows = self.connect().execute(
            """
            SELECT rule_id,
                   COALESCE(NULLIF(rule_name, ''), rule_id) AS rule_name,
                   business_date,
                   AVG(CASE WHEN passed THEN 1.0 ELSE 0.0 END) AS pass_rate,
                   COUNT(*) AS checks_evaluated
            FROM checks
            WHERE dataset_id = ?
              AND business_date >= ?
              AND business_date <= ?
            GROUP BY rule_id, COALESCE(NULLIF(rule_name, ''), rule_id), business_date
            ORDER BY rule_id, business_date
            """,
            [dataset_id, cutoff_date, latest_business_date],
        ).fetchall()
        return [
            {
                "rule_id": row[0],
                "rule_name": row[1],
                "business_date": row[2],
                "pass_rate": float(row[3]),
                "checks_evaluated": row[4],
            }
            for row in rows
        ]

    def get_latest_run_date(self, dataset_id: str) -> date | None:
        """Return the latest business date recorded for a dataset."""
        row = self.connect().execute(
            """
            SELECT MAX(business_date)
            FROM runs
            WHERE dataset_id = ?
            """,
            [dataset_id],
        ).fetchone()
        if row is None:
            return None
        return row[0]

    def list_glossary_terms(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return all glossary terms with their dataset-column usage links."""
        rows = self.connect().execute(
            """
            SELECT term_id,
                   term_name,
                   domain,
                   definition,
                   owner,
                   used_in,
                   created_at,
                   updated_at
            FROM glossary_terms
            ORDER BY domain, term_name, term_id
            LIMIT ?
            """,
            [limit],
        ).fetchall()
        return [
            {
                "term_id": row[0],
                "term_name": row[1],
                "domain": row[2],
                "definition": row[3],
                "owner": row[4],
                "used_in": json.loads(row[5]) if row[5] else [],
                "created_at": row[6],
                "updated_at": row[7],
            }
            for row in rows
        ]

    def get_glossary_term(self, term_id: str) -> dict[str, Any] | None:
        """Return one glossary term by identifier."""
        row = self.connect().execute(
            """
            SELECT term_id,
                   term_name,
                   domain,
                   definition,
                   owner,
                   used_in,
                   created_at,
                   updated_at
            FROM glossary_terms
            WHERE term_id = ?
            """,
            [term_id],
        ).fetchone()
        if row is None:
            return None
        return {
            "term_id": row[0],
            "term_name": row[1],
            "domain": row[2],
            "definition": row[3],
            "owner": row[4],
            "used_in": json.loads(row[5]) if row[5] else [],
            "created_at": row[6],
            "updated_at": row[7],
        }

    def get_lineage_graph(self) -> dict[str, list[dict[str, Any]]]:
        """Return lineage nodes and edges assembled from the lineage edge table."""
        rows = self.connect().execute(
            """
            SELECT edge_id,
                   from_node_id,
                   from_label,
                   from_layer,
                   from_dataset_id,
                   to_node_id,
                   to_label,
                   to_layer,
                   to_dataset_id,
                   transformation
            FROM lineage_edges
            ORDER BY edge_id
            """
        ).fetchall()

        nodes_by_id: dict[str, dict[str, Any]] = {}
        edges: list[dict[str, Any]] = []
        for row in rows:
            from_node = {
                "node_id": row[1],
                "label": row[2],
                "layer": row[3],
                "dataset_id": row[4],
            }
            to_node = {
                "node_id": row[5],
                "label": row[6],
                "layer": row[7],
                "dataset_id": row[8],
            }
            nodes_by_id[from_node["node_id"]] = from_node
            nodes_by_id[to_node["node_id"]] = to_node
            edges.append(
                {
                    "edge_id": row[0],
                    "from_node_id": row[1],
                    "to_node_id": row[5],
                    "transformation": row[9],
                }
            )

        nodes = sorted(nodes_by_id.values(), key=lambda node: node["node_id"])
        return {"nodes": nodes, "edges": edges}

    def search_datasets(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        """Search datasets using the denormalized search document column."""
        normalized_query = query.strip().lower()
        if not normalized_query:
            return []

        like_pattern = f"%{normalized_query}%"
        rows = self.connect().execute(
            """
            SELECT datasets.dataset_id,
                   datasets.dataset_name,
                   datasets.domain,
                   datasets.tier,
                   datasets.sensitivity,
                   datasets.owner_team,
                   datasets.business_owner,
                   datasets.data_steward,
                   datasets.sla_freshness_hours,
                   datasets.description,
                   datasets.source_path,
                   datasets.current_schema_hash,
                   datasets.certification,
                   datasets.glossary_coverage,
                   COALESCE(incident_counts.open_incident_count, 0) AS open_incident_count,
                   CASE
                       WHEN lower(datasets.dataset_id) = ? THEN 300
                       WHEN lower(datasets.dataset_name) = ? THEN 250
                       WHEN lower(datasets.dataset_id) LIKE ? THEN 200
                       WHEN lower(datasets.dataset_name) LIKE ? THEN 150
                       WHEN lower(datasets.search_document) LIKE ? THEN 100
                       ELSE 0
                   END AS search_score
            FROM datasets
            LEFT JOIN (
                SELECT dataset_id, COUNT(*) AS open_incident_count
                FROM incidents
                WHERE status = 'open'
                GROUP BY dataset_id
            ) AS incident_counts
              ON datasets.dataset_id = incident_counts.dataset_id
            WHERE lower(datasets.search_document) LIKE ?
            ORDER BY search_score DESC, datasets.dataset_name, datasets.dataset_id
            LIMIT ?
            """,
            [
                normalized_query,
                normalized_query,
                like_pattern,
                like_pattern,
                like_pattern,
                like_pattern,
                limit,
            ],
        ).fetchall()
        return [
            {
                "dataset_id": row[0],
                "dataset_name": row[1],
                "domain": row[2],
                "tier": row[3],
                "sensitivity": row[4],
                "owner_team": row[5],
                "business_owner": row[6],
                "data_steward": row[7],
                "sla_freshness_hours": row[8],
                "description": row[9],
                "source_path": row[10],
                "current_schema_hash": row[11],
                "certification": row[12],
                "glossary_coverage": row[13],
                "open_incident_count": row[14],
            }
            for row in rows
        ]

    def update_dataset_runtime_metadata(
        self,
        dataset_id: str,
        source_path: str | None,
        schema_hash: str,
    ) -> None:
        """Persist runtime metadata learned during a pipeline run."""
        self.connect().execute(
            """
            UPDATE datasets
            SET source_path = ?,
                current_schema_hash = ?,
                updated_at = ?
            WHERE dataset_id = ?
            """,
            [source_path, schema_hash, _utc_now(), dataset_id],
        )

    def update_dataset_certification(
        self,
        dataset_id: str,
        certification: str,
    ) -> None:
        """Persist the latest certification label for a dataset."""
        self.connect().execute(
            """
            UPDATE datasets
            SET certification = ?,
                updated_at = ?
            WHERE dataset_id = ?
            """,
            [certification, _utc_now(), dataset_id],
        )

    def upsert_column_profile(
        self,
        dataset_id: str,
        profile: Mapping[str, Any],
        run_id: str,
    ) -> None:
        """Insert or update catalog column stats computed during a pipeline run."""
        sample_values = profile.get("sample_values", [])
        self.connect().execute(
            """
            INSERT INTO columns (
                dataset_id,
                column_name,
                ordinal_position,
                data_type,
                last_profiled_run_id,
                null_rate,
                distinct_count,
                sample_values,
                pii_flag,
                updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (dataset_id, column_name) DO UPDATE SET
                ordinal_position = EXCLUDED.ordinal_position,
                data_type = EXCLUDED.data_type,
                last_profiled_run_id = EXCLUDED.last_profiled_run_id,
                null_rate = EXCLUDED.null_rate,
                distinct_count = EXCLUDED.distinct_count,
                sample_values = EXCLUDED.sample_values,
                pii_flag = EXCLUDED.pii_flag,
                updated_at = EXCLUDED.updated_at
            """,
            [
                dataset_id,
                profile["column_name"],
                profile.get("ordinal_position"),
                profile["data_type"],
                run_id,
                profile.get("null_rate"),
                profile.get("distinct_count"),
                json.dumps(sample_values),
                profile.get("pii_flag", False),
                _utc_now(),
            ],
        )

    def list_incidents(
        self,
        status: str | None = None,
        dataset_id: str | None = None,
        severity: str | None = None,
        owner_team: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Return incident rows as dictionaries for CLI and API consumers."""
        query = """
            SELECT incident_id,
                   dataset_id,
                   rule_id,
                   status,
                   severity,
                   title,
                   description,
                   assigned_team,
                   assigned_to,
                   notes,
                   first_seen_run_id,
                   last_seen_run_id,
                   opened_at,
                   last_seen_date,
                   resolved_at,
                   updated_at
            FROM incidents
        """
        parameters: list[Any] = []
        filters: list[str] = []
        if status is not None:
            filters.append("status = ?")
            parameters.append(status)
        if dataset_id is not None:
            filters.append("dataset_id = ?")
            parameters.append(dataset_id)
        if severity is not None:
            filters.append("severity = ?")
            parameters.append(severity)
        if owner_team is not None:
            filters.append("assigned_team = ?")
            parameters.append(owner_team)
        if filters:
            query += " WHERE " + " AND ".join(filters)
        query += " ORDER BY updated_at DESC, incident_id LIMIT ?"
        parameters.append(limit)

        rows = self.connect().execute(query, parameters).fetchall()
        return [
            {
                "incident_id": row[0],
                "dataset_id": row[1],
                "rule_id": row[2],
                "status": row[3],
                "severity": row[4],
                "title": row[5],
                "description": row[6],
                "assigned_team": row[7],
                "assigned_to": row[8],
                "notes": row[9],
                "first_seen_run_id": row[10],
                "last_seen_run_id": row[11],
                "opened_at": row[12],
                "last_seen_date": row[13],
                "resolved_at": row[14],
                "updated_at": row[15],
            }
            for row in rows
        ]

    def get_incident(self, incident_id: str) -> dict[str, Any] | None:
        """Return one incident by identifier."""
        row = self.connect().execute(
            """
            SELECT incident_id,
                   dataset_id,
                   rule_id,
                   status,
                   severity,
                   title,
                   description,
                   assigned_team,
                   assigned_to,
                   notes,
                   first_seen_run_id,
                   last_seen_run_id,
                   opened_at,
                   last_seen_date,
                   resolved_at,
                   updated_at
            FROM incidents
            WHERE incident_id = ?
            """,
            [incident_id],
        ).fetchone()
        if row is None:
            return None

        return {
            "incident_id": row[0],
            "dataset_id": row[1],
            "rule_id": row[2],
            "status": row[3],
            "severity": row[4],
            "title": row[5],
            "description": row[6],
            "assigned_team": row[7],
            "assigned_to": row[8],
            "notes": row[9],
            "first_seen_run_id": row[10],
            "last_seen_run_id": row[11],
            "opened_at": row[12],
            "last_seen_date": row[13],
            "resolved_at": row[14],
            "updated_at": row[15],
        }

    def update_incident(
        self,
        incident_id: str,
        *,
        status: str | None = None,
        assigned_to: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any] | None:
        """Apply partial incident updates and return the updated row."""
        current = self.get_incident(incident_id)
        if current is None:
            return None

        next_status = status if status is not None else current["status"]
        next_assigned_to = assigned_to if assigned_to is not None else current["assigned_to"]
        next_notes = notes if notes is not None else current["notes"]
        resolved_at = current["resolved_at"]

        if status is not None:
            if next_status == "resolved":
                resolved_at = _utc_now().date()
            else:
                resolved_at = None

        self.connect().execute(
            """
            UPDATE incidents
            SET status = ?,
                assigned_to = ?,
                notes = ?,
                resolved_at = ?,
                updated_at = ?
            WHERE incident_id = ?
            """,
            [
                next_status,
                next_assigned_to,
                next_notes,
                resolved_at,
                _utc_now(),
                incident_id,
            ],
        )
        return self.get_incident(incident_id)

    def get_dataset_owner_team(self, dataset_id: str) -> str | None:
        """Return the dataset owner team if the dataset is known in the metastore."""
        row = self.connect().execute(
            """
            SELECT owner_team
            FROM datasets
            WHERE dataset_id = ?
            """,
            [dataset_id],
        ).fetchone()
        if row is None:
            return None
        return row[0]

    def get_open_incident(self, dataset_id: str, rule_id: str) -> dict[str, Any] | None:
        """Return the current open incident for a dataset-rule pair, if one exists."""
        row = self.connect().execute(
            """
            SELECT incident_id,
                   dataset_id,
                   rule_id,
                   status,
                   severity,
                   title,
                   description,
                   assigned_team,
                   assigned_to,
                   notes,
                   first_seen_run_id,
                   last_seen_run_id,
                   opened_at,
                   last_seen_date,
                   resolved_at,
                   updated_at
            FROM incidents
            WHERE dataset_id = ?
              AND rule_id = ?
              AND status = 'open'
            ORDER BY opened_at DESC, updated_at DESC, incident_id DESC
            LIMIT 1
            """,
            [dataset_id, rule_id],
        ).fetchone()
        if row is None:
            return None

        return {
            "incident_id": row[0],
            "dataset_id": row[1],
            "rule_id": row[2],
            "status": row[3],
            "severity": row[4],
            "title": row[5],
            "description": row[6],
            "assigned_team": row[7],
            "assigned_to": row[8],
            "notes": row[9],
            "first_seen_run_id": row[10],
            "last_seen_run_id": row[11],
            "opened_at": row[12],
            "last_seen_date": row[13],
            "resolved_at": row[14],
            "updated_at": row[15],
        }

    def create_incident(
        self,
        dataset_id: str,
        rule_id: str,
        severity: str,
        title: str,
        description: str | None,
        first_seen_run_id: str,
        last_seen_run_id: str,
        opened_at: date,
        last_seen_date: date,
        assigned_team: str | None = None,
    ) -> str:
        """Insert a new open incident and return its identifier."""
        incident_id = f"inc-{uuid4().hex[:12]}"
        self.connect().execute(
            """
            INSERT INTO incidents (
                incident_id,
                dataset_id,
                rule_id,
                status,
                severity,
                title,
                description,
                assigned_team,
                first_seen_run_id,
                last_seen_run_id,
                opened_at,
                last_seen_date,
                resolved_at,
                updated_at
            )
            VALUES (?, ?, ?, 'open', ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
            """,
            [
                incident_id,
                dataset_id,
                rule_id,
                severity,
                title,
                description,
                assigned_team,
                first_seen_run_id,
                last_seen_run_id,
                opened_at,
                last_seen_date,
                _utc_now(),
            ],
        )
        return incident_id

    def update_incident_last_seen(
        self,
        incident_id: str,
        *,
        severity: str,
        title: str,
        description: str | None,
        assigned_team: str | None,
        last_seen_run_id: str,
        last_seen_date: date,
    ) -> None:
        """Refresh an open incident with the latest failing run details."""
        self.connect().execute(
            """
            UPDATE incidents
            SET severity = ?,
                title = ?,
                description = ?,
                assigned_team = COALESCE(?, assigned_team),
                last_seen_run_id = ?,
                last_seen_date = ?,
                updated_at = ?
            WHERE incident_id = ?
            """,
            [
                severity,
                title,
                description,
                assigned_team,
                last_seen_run_id,
                last_seen_date,
                _utc_now(),
                incident_id,
            ],
        )

    def resolve_incident(
        self,
        incident_id: str,
        resolved_at: date,
    ) -> None:
        """Close an open incident without changing its first-seen metadata."""
        self.connect().execute(
            """
            UPDATE incidents
            SET status = 'resolved',
                resolved_at = ?,
                updated_at = ?
            WHERE incident_id = ?
            """,
            [resolved_at, _utc_now(), incident_id],
        )

    def record_check(
        self,
        run_id: str,
        dataset_id: str,
        check_result: Mapping[str, Any],
    ) -> None:
        """Persist one rule evaluation result for a run."""
        checked_at = check_result.get("checked_at", _utc_now())

        self.connect().execute(
            """
            INSERT INTO checks (
                run_id,
                dataset_id,
                rule_id,
                rule_name,
                rule_type,
                severity,
                column_ref,
                passed,
                records_checked,
                records_failed,
                failure_rate,
                threshold_value,
                details,
                checked_at,
                business_date
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (run_id, rule_id) DO UPDATE SET
                dataset_id = EXCLUDED.dataset_id,
                rule_name = EXCLUDED.rule_name,
                rule_type = EXCLUDED.rule_type,
                severity = EXCLUDED.severity,
                column_ref = EXCLUDED.column_ref,
                passed = EXCLUDED.passed,
                records_checked = EXCLUDED.records_checked,
                records_failed = EXCLUDED.records_failed,
                failure_rate = EXCLUDED.failure_rate,
                threshold_value = EXCLUDED.threshold_value,
                details = EXCLUDED.details,
                checked_at = EXCLUDED.checked_at,
                business_date = EXCLUDED.business_date
            """,
            [
                run_id,
                dataset_id,
                check_result["rule_id"],
                check_result.get("rule_name"),
                check_result["rule_type"],
                check_result["severity"],
                check_result.get("column_ref"),
                check_result["passed"],
                check_result["records_checked"],
                check_result["records_failed"],
                check_result.get("failure_rate"),
                check_result.get("threshold"),
                check_result.get("details"),
                checked_at,
                check_result["business_date"],
            ],
        )

    def record_quarantine(
        self,
        run_id: str,
        dataset_id: str,
        rule_id: str,
        business_date: date,
        row_payloads: list[Mapping[str, Any]],
    ) -> None:
        """Persist up to 100 quarantined row payloads for a failed rule."""
        captured_at = _utc_now()
        payloads = row_payloads[:100]
        connection = self.connect()
        connection.execute(
            """
            DELETE FROM quarantine
            WHERE run_id = ?
              AND dataset_id = ?
              AND rule_id = ?
            """,
            [run_id, dataset_id, rule_id],
        )

        for row_payload in payloads:
            connection.execute(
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
                    f"{run_id}-{rule_id}-{uuid4().hex[:8]}",
                    run_id,
                    dataset_id,
                    rule_id,
                    business_date,
                    captured_at,
                    json.dumps(dict(row_payload), default=str, sort_keys=True),
                ],
            )

    def list_quarantine_rows(
        self,
        dataset_id: str,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Return recent quarantine rows for one dataset with decoded payloads."""
        rows = self.connect().execute(
            """
            SELECT quarantine_id,
                   run_id,
                   dataset_id,
                   rule_id,
                   business_date,
                   captured_at,
                   row_payload
            FROM quarantine
            WHERE dataset_id = ?
            ORDER BY business_date DESC, captured_at DESC, quarantine_id DESC
            LIMIT ?
            """,
            [dataset_id, limit],
        ).fetchall()
        return [
            {
                "quarantine_id": row[0],
                "run_id": row[1],
                "dataset_id": row[2],
                "rule_id": row[3],
                "business_date": row[4],
                "captured_at": row[5],
                "row_payload": json.loads(row[6]) if row[6] else {},
            }
            for row in rows
        ]

    def get_recent_row_counts(
        self,
        dataset_id: str,
        before_business_date: date,
        limit: int = 7,
    ) -> list[int]:
        """Return recent completed run row counts before the given business date."""
        rows = self.connect().execute(
            """
            SELECT row_count
            FROM runs
            WHERE dataset_id = ?
              AND business_date < ?
              AND status = 'succeeded'
              AND row_count IS NOT NULL
            ORDER BY business_date DESC
            LIMIT ?
            """,
            [dataset_id, before_business_date, limit],
        ).fetchall()
        return [int(row[0]) for row in rows]

    def get_average_pass_rate(
        self,
        dataset_id: str,
        start_business_date: date,
        end_business_date: date,
    ) -> float | None:
        """Return the average dataset pass rate across succeeded runs in a date window."""
        row = self.connect().execute(
            """
            SELECT AVG(pass_rate)
            FROM runs
            WHERE dataset_id = ?
              AND business_date >= ?
              AND business_date <= ?
              AND status = 'succeeded'
              AND pass_rate IS NOT NULL
            """,
            [dataset_id, start_business_date, end_business_date],
        ).fetchone()
        if row is None or row[0] is None:
            return None
        return float(row[0])

    def get_average_critical_signal_rate(
        self,
        dataset_id: str,
        start_business_date: date,
        end_business_date: date,
    ) -> float | None:
        """Return the 30d quality signal used for certification.

        Successful runs are scored by their critical-check pass fraction. Failed runs
        contribute 0.0 so missing data or broken pipelines still count against the SLO.
        When a successful run has no critical checks, the dataset-level pass rate is used
        as a conservative fallback.
        """
        row = self.connect().execute(
            """
            WITH window_runs AS (
                SELECT run_id, status, pass_rate
                FROM runs
                WHERE dataset_id = ?
                  AND business_date >= ?
                  AND business_date <= ?
            ),
            critical_checks AS (
                SELECT run_id,
                       AVG(CASE WHEN passed THEN 1.0 ELSE 0.0 END) AS critical_signal_rate,
                       COUNT(*) AS critical_check_count
                FROM checks
                WHERE dataset_id = ?
                  AND business_date >= ?
                  AND business_date <= ?
                  AND severity = 'critical'
                GROUP BY run_id
            )
            SELECT AVG(
                CASE
                    WHEN window_runs.status != 'succeeded' THEN 0.0
                    WHEN critical_checks.critical_check_count IS NULL
                        THEN COALESCE(window_runs.pass_rate, 1.0)
                    ELSE critical_checks.critical_signal_rate
                END
            )
            FROM window_runs
            LEFT JOIN critical_checks USING (run_id)
            """,
            [
                dataset_id,
                start_business_date,
                end_business_date,
                dataset_id,
                start_business_date,
                end_business_date,
            ],
        ).fetchone()
        if row is None or row[0] is None:
            return None
        return float(row[0])

    def get_latest_successful_run_date(
        self,
        dataset_id: str,
        as_of_date: date,
    ) -> date | None:
        """Return the latest successful run date on or before the provided date."""
        row = self.connect().execute(
            """
            SELECT business_date
            FROM runs
            WHERE dataset_id = ?
              AND business_date <= ?
              AND status = 'succeeded'
            ORDER BY business_date DESC, finished_at DESC NULLS LAST, run_id DESC
            LIMIT 1
            """,
            [dataset_id, as_of_date],
        ).fetchone()
        if row is None:
            return None
        return row[0]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _build_search_document(dataset: Mapping[str, Any]) -> str:
    searchable_fields = (
        dataset["dataset_id"],
        dataset["dataset_name"],
        dataset["domain"],
        dataset["owner_team"],
        dataset["business_owner"],
        dataset["data_steward"],
        dataset.get("description", ""),
    )
    return " ".join(str(value).strip() for value in searchable_fields if value)
