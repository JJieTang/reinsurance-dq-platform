# Reinsurance DQ Platform

[![CI](https://github.com/JJieTang/reinsurance-dq-platform/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/JJieTang/reinsurance-dq-platform/actions/workflows/ci.yml)
[![Python 3.11](https://img.shields.io/badge/python-3.11-blue.svg)](https://www.python.org/downloads/release/python-3110/)

PySpark + DuckDB + FastAPI + Streamlit prototype for a reinsurance data quality, catalog, and governance workflow.

## Day 0 Status

Local scaffold is in place for:

- Spark smoke read
- DuckDB smoke write/query
- FastAPI health endpoint
- Streamlit hello-world page

## Quick Start

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

Start the API:

```bash
uvicorn api.main:app --reload
```

Start the dashboard:

```bash
streamlit run dashboards/Home.py
```

Run local smoke checks:

```bash
python scripts/smoke_spark.py
python scripts/smoke_duckdb.py
```

## Project Structure

```text
api/
config/
contracts/
dashboards/
data/raw/source/
data/raw/day_1/
docs/
scripts/
src/
tests/
```

## API Notes

- Dataset search uses a denormalized DuckDB `LIKE`-based fallback over `search_document` so the prototype stays stable without depending on DuckDB FTS extensions.
- Incident notes are stored as current-state free-form text. Full audit history of note edits is intentionally left as future work for the prototype.

## Next Steps

- Add the Kaggle source files to `data/raw/source/`
- Draw and save `docs/architecture.png`
- Build the Day 1 synthetic data generator and dataset contracts
