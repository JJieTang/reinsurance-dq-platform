# Reinsurance DQ Platform

[![CI](https://github.com/JJieTang/reinsurance-dq-platform/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/JJieTang/reinsurance-dq-platform/actions/workflows/ci.yml)
[![Python 3.11](https://img.shields.io/badge/python-3.11-blue.svg)](https://www.python.org/downloads/release/python-3110/)
[![PySpark](https://img.shields.io/badge/PySpark-3.5-E25A1C?logo=apachespark&logoColor=white)](https://spark.apache.org/)
[![DuckDB](https://img.shields.io/badge/DuckDB-1.x-FFF000?logo=duckdb&logoColor=black)](https://duckdb.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Streamlit](https://img.shields.io/badge/Streamlit-1.44-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/)

PySpark, DuckDB, FastAPI, and Streamlit prototype for a reinsurance data quality and data governance workflow.

**Detects loss-ratio drift, schema violations, referential breaks, and volume anomalies before downstream reinsurance reporting.**

This project simulates what an internal data platform can look like when data quality is treated as an operational product, not just a notebook or a one-off validation script. It generates a 10-business-day history for three insurance datasets, backfills each day through a PySpark pipeline, persists metadata and rule results in DuckDB, exposes the metastore through FastAPI, and lets users explore the system in a seven-page Streamlit UI.

## Architecture

```mermaid
flowchart TD
    A["Synthetic raw data<br/>data/raw/day_N/*.csv"] --> B["PySpark pipeline<br/>ingest -> profile -> checks -> incidents"]
    C["YAML contracts + glossary + owners + lineage"] --> B
    B --> D["DuckDB metastore<br/>datasets, runs, checks, incidents, quarantine"]
    D --> E["FastAPI service layer<br/>datasets, checks, incidents, glossary, lineage, search"]
    E --> F["Streamlit dashboard<br/>Home, Catalog, Dataset, Incidents, Trends, Glossary, Lineage"]
```

### Main Components

| Layer | What it does |
| --- | --- |
| `scripts/build_day_n.py` | Builds a 10-day synthetic history with planted data quality events. |
| `src/pipeline/runner.py` | Loads one business date, profiles data, runs checks, writes results, and reconciles incidents. |
| `src/dq/engine.py` | Evaluates declarative rules against Spark DataFrames and captures quarantine samples. |
| `src/metastore/` | Stores catalog metadata, runs, checks, incidents, glossary terms, teams, and lineage in DuckDB. |
| `api/` | Exposes the metastore through typed FastAPI endpoints. |
| `dashboards/` | Renders operational and catalog views in Streamlit. |

## What This Project Demonstrates

For a resume or portfolio review, the strongest signals are:

- designing a multi-layer data application instead of a single script
- using PySpark for rule execution and backfills
- modeling metadata, incidents, and historical runs in DuckDB
- exposing backend capabilities through FastAPI with typed models
- building an interactive UI for catalog and operational use cases
- writing tests around pipeline logic, contracts, API endpoints, incidents, and certification

## Foundry-Style Conceptual Mapping

If your team uses Palantir Foundry, the core ideas map fairly directly to familiar platform concepts:

| This project | Rough analogue |
| --- | --- |
| DuckDB metastore | Metadata store / catalog backbone |
| business-date pipeline runs | Backfills and scheduled transform runs |
| YAML contracts | Dataset expectations and semantic contracts |
| incident state machine | Operational alerting and triage workflow |
| Streamlit scorecards | Internal data product or operational workshop UI |

## Key Features

- Business-date aware pipeline and backfill flow instead of "run for now only" logic.
- Declarative YAML contracts for schema, rules, ownership, glossary coverage, and lineage.
- Structured DQ engine with 10 rule types, quarantine capture, and per-run pass-rate history.
- Incident lifecycle that deduplicates recurring failures and auto-resolves when checks recover.
- Dataset certification computed from governance signals, not hard-coded labels.
- Thin service layer and UI so the platform can be demoed like a small internal product.

## What The Demo Simulates

The repository contains synthetic day-by-day data for:

- `cedents`: cedent master data
- `contracts`: reinsurance treaty records
- `claims`: claim facts remapped from the `freMTPL` source files

The story across `day_1` to `day_10` is intentional:

- Days 1 to 3 are a mostly stable baseline with seeded defects.
- Days 4 to 5 increase `loss_ratio` nulls.
- Day 6 introduces schema drift in `cedents`.
- Days 7 to 8 simulate a claims volume drop and partial recovery.
- Day 9 returns volume to normal.
- Day 10 is green again.

That gives the platform something real to detect: schema drift, data completeness issues, volume anomalies, quarantined records, and incident resolution over time.

## Data Quality Model

The DQ engine currently supports 10 rule types:

| Rule type | Purpose |
| --- | --- |
| `schema_contract` | Verifies that incoming columns and types match the declared contract. |
| `completeness` | Measures null-rate against an allowed threshold. |
| `uniqueness` | Detects duplicate business keys. |
| `range` | Checks whether numeric values stay inside an allowed band. |
| `enum` | Restricts values to an approved business vocabulary. |
| `regex` | Validates string formats such as currency or country codes. |
| `date_consistency` | Checks that one date logically follows another. |
| `referential_integrity` | Confirms foreign keys exist in referenced datasets. |
| `freshness` | Evaluates whether records are recent enough for SLA expectations. |
| `volume` | Compares row counts with a rolling baseline to flag anomalies. |

Rule definitions live in [`contracts/`](./contracts) and are loaded as typed models before execution. Failed rules can optionally write up to 100 sample rows into the quarantine table for investigation.

## Governance Features

### Incident lifecycle

Recurring failures do not create endless duplicate alerts. The incident manager:

- opens a new incident for the first failed run of a rule
- updates the existing open incident when the same rule keeps failing
- auto-resolves the incident when the rule passes again
- creates a new incident if the rule fails after an earlier resolution

### Certification

Dataset certification is recomputed from governance signals rather than assigned manually. The current implementation uses:

- ownership completeness
- glossary coverage
- 30-day SLO health
- freshness against SLA
- dataset tier

This produces `gold`, `silver`, `bronze`, `uncertified`, or `deprecated`.

## API Surface

The FastAPI layer exposes the metadata and operational history needed by the UI:

- `GET /datasets`: list catalog entries with certification and open-incident counts
- `GET /datasets/{id}`: return dataset metadata and profiled columns
- `GET /datasets/{id}/runs`: show recent pipeline history for one dataset
- `GET /datasets/{id}/checks`: return rule results for a selected run
- `GET /datasets/{id}/trend`: expose daily pass-rate trends by rule
- `GET /datasets/{id}/quarantine`: sample rows captured from failed checks
- `GET /incidents`: list triage items with status and owner filters
- `PATCH /incidents/{id}`: update incident notes, assignee, or status
- `GET /glossary`: browse business terms and their usage
- `GET /lineage`: return lineage nodes and edges for graph views
- `GET /search`: search datasets from denormalized metadata text

Full interactive docs are available at `/docs` through Swagger UI when the server is running.

## Dashboard Pages

The Streamlit app is organized like a small internal governance tool:

- `Home`: platform-level health cards and grouped dataset summaries
- `Catalog`: searchable dataset inventory
- `Dataset`: six-tab scorecard for one dataset
- `Incidents`: triage workspace for open and resolved issues
- `Trends`: pass-rate and quality trend views
- `Glossary`: business term explorer
- `Lineage`: upstream/downstream graph view

## Quick Start

### 1. Create a virtual environment and install dependencies

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

### 2. Rebuild demo data and run the full backfill

```bash
bash scripts/run_full_demo.sh
```

This script will:

- regenerate `day_1` to `day_10`
- recreate `data/metastore.duckdb`
- seed contracts, glossary, owners, and lineage
- run the pipeline from `2025-01-01` to `2025-01-10`

### 3. Start the API

```bash
uvicorn api.main:app --reload
```

### 4. Start the dashboard

```bash
streamlit run dashboards/Home.py
```

## Useful Commands

Run the seed step only:

```bash
insurance-dq seed
```

Run one business date:

```bash
insurance-dq run --business-date 2025-01-06
```

Backfill a date range:

```bash
insurance-dq backfill --from 2025-01-01 --to 2025-01-10
```

Show currently open incidents:

```bash
insurance-dq status
```

Regenerate all synthetic raw files:

```bash
python scripts/build_day_n.py --all
```

## Testing

The repository currently includes 79 tests across 12 test modules, covering pipeline orchestration, the DQ engine, contracts, API endpoints, incidents, certification, quarantine capture, and synthetic data generation.

Lint:

```bash
ruff check .
```

Run tests:

```bash
python -m pytest
```

Run tests with coverage:

```bash
python -m pytest --cov=api --cov=src --cov-report=term-missing
```

## Repository Structure

```text
api/                  FastAPI application and response models
config/               Glossary, owner, and lineage configuration
contracts/            Dataset contracts and DQ rule definitions
dashboards/           Streamlit dashboard pages and API client
data/raw/             Source files and generated day_N CSVs
scripts/              Data generator, smoke scripts, and full demo runner
src/                  Core pipeline, metastore, DQ, incidents, certification, CLI
tests/                Unit and integration-style tests
```

## Design Choices And Tradeoffs

- DuckDB keeps the prototype local, portable, and easy to inspect, but it is not a multi-user production warehouse.
- Search currently uses denormalized text matching in DuckDB rather than a dedicated full-text engine to keep setup simple.
- Incident notes are stored as current state on the incident record; full edit history is future work.
- Lineage is declared in YAML, which is great for a demo and easy to reason about, but it is not automatically harvested from jobs.
- The architecture is designed to be portable to a cloud stack such as Databricks plus Delta Lake or a managed catalog, even though this prototype keeps everything local for simplicity.
- The project focuses on governance and observability flows first, so it does not include authentication, alert integrations, or deployment packaging yet.

## Future Improvements

- Add auth and role-based actions to the API/UI layer
- Replace text search fallback with stronger search/indexing
- Add outbound alerting integrations for incident creation
- Expand documentation in `docs/` with architecture and decision records
