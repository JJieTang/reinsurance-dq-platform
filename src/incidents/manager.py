from __future__ import annotations

from datetime import date
from typing import Sequence

from src.dq import DQResult
from src.metastore import Metastore


class IncidentManager:
    """Deduplicate repeated DQ failures into a stable incident lifecycle."""

    def __init__(self, store: Metastore) -> None:
        self.store = store

    def reconcile(
        self,
        run_id: str,
        dataset_id: str,
        business_date: date,
        check_results: Sequence[DQResult],
    ) -> None:
        """Open, update, or auto-resolve incidents for one dataset run."""
        assigned_team = self.store.get_dataset_owner_team(dataset_id)

        for result in check_results:
            open_incident = self.store.get_open_incident(
                dataset_id=dataset_id,
                rule_id=result.rule_id,
            )

            if result.passed:
                if open_incident is not None:
                    self.store.resolve_incident(
                        incident_id=open_incident["incident_id"],
                        resolved_at=business_date,
                    )
                continue

            title = self._incident_title(result)
            if open_incident is None:
                self.store.create_incident(
                    dataset_id=dataset_id,
                    rule_id=result.rule_id,
                    severity=result.severity,
                    title=title,
                    description=result.details,
                    first_seen_run_id=run_id,
                    last_seen_run_id=run_id,
                    opened_at=business_date,
                    last_seen_date=business_date,
                    assigned_team=assigned_team,
                )
                continue

            self.store.update_incident_last_seen(
                incident_id=open_incident["incident_id"],
                severity=result.severity,
                title=title,
                description=result.details,
                assigned_team=assigned_team,
                last_seen_run_id=run_id,
                last_seen_date=business_date,
            )

    @staticmethod
    def _incident_title(result: DQResult) -> str:
        """Prefer the human-readable rule name, with a safe fallback for system rules."""
        title = result.rule_name.strip() if result.rule_name else ""
        if title:
            return title
        return result.rule_id
