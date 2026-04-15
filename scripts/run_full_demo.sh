#!/usr/bin/env bash

set -euo pipefail

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")"/.. && pwd)"
PYTHON_BIN="${PYTHON_BIN:-$PROJECT_ROOT/.venv/bin/python}"
DB_PATH="${DB_PATH:-$PROJECT_ROOT/data/metastore.duckdb}"
FROM_DATE="${FROM_DATE:-2025-01-01}"
TO_DATE="${TO_DATE:-2025-01-10}"

if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "Python interpreter not found at $PYTHON_BIN"
  echo "Create the virtual environment first, for example: python3.11 -m venv .venv"
  exit 1
fi

mkdir -p "$(dirname "$DB_PATH")"
rm -f "$DB_PATH" "$DB_PATH.wal"

echo "Rebuilding day-by-day demo data"
"$PYTHON_BIN" scripts/build_day_n.py --all

echo
echo "Seeding metastore into $DB_PATH"
"$PYTHON_BIN" -m src.cli seed --db-path "$DB_PATH"

echo
echo "Running backfill from $FROM_DATE to $TO_DATE"
"$PYTHON_BIN" -m src.cli backfill --from "$FROM_DATE" --to "$TO_DATE" --db-path "$DB_PATH"

echo
echo "Demo summary"
"$PYTHON_BIN" - <<PY
from pathlib import Path

import duckdb

db_path = Path(r"$DB_PATH")

with duckdb.connect(str(db_path)) as connection:
    dataset_count = connection.execute("SELECT COUNT(*) FROM datasets").fetchone()[0]
    run_count = connection.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
    check_count = connection.execute("SELECT COUNT(*) FROM checks").fetchone()[0]
    failed_check_count = connection.execute(
        "SELECT COUNT(*) FROM checks WHERE passed = FALSE"
    ).fetchone()[0]
    quarantine_count = connection.execute("SELECT COUNT(*) FROM quarantine").fetchone()[0]
    recent_runs = connection.execute(
        '''
        SELECT dataset_id, business_date, status, row_count, pass_rate
        FROM runs
        ORDER BY business_date DESC, dataset_id
        LIMIT 6
        '''
    ).fetchall()

print(f"Database: {db_path}")
print(f"Datasets: {dataset_count}")
print(f"Runs: {run_count}")
print(f"Checks: {check_count}")
print(f"Failed checks: {failed_check_count}")
print(f"Quarantine rows: {quarantine_count}")
print("Recent runs:")
for dataset_id, business_date, status, row_count, pass_rate in recent_runs:
    percent = "n/a" if pass_rate is None else f"{pass_rate:.2%}"
    print(
        f"  - {business_date} {dataset_id}: status={status}, "
        f"row_count={row_count}, pass_rate={percent}"
    )
PY
