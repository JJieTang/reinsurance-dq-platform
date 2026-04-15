-- DuckDB metastore schema for the reinsurance DQ platform.
-- The tables are designed to support both the Day 2 seed workflow and the
-- later pipeline/runtime features without needing destructive migrations.

CREATE TABLE IF NOT EXISTS datasets (
    dataset_id TEXT PRIMARY KEY,
    dataset_name TEXT NOT NULL,
    domain TEXT NOT NULL,
    tier INTEGER NOT NULL,
    sensitivity TEXT NOT NULL,
    owner_team TEXT NOT NULL,
    business_owner TEXT NOT NULL,
    data_steward TEXT NOT NULL,
    sla_freshness_hours INTEGER NOT NULL,
    description TEXT,
    source_path TEXT,
    current_schema_hash TEXT,
    certification TEXT NOT NULL DEFAULT 'uncertified',
    glossary_coverage DOUBLE NOT NULL DEFAULT 0.0,
    search_document TEXT NOT NULL,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS columns (
    dataset_id TEXT NOT NULL,
    column_name TEXT NOT NULL,
    ordinal_position INTEGER,
    data_type TEXT NOT NULL,
    is_required BOOLEAN NOT NULL DEFAULT FALSE,
    glossary_term_id TEXT,
    description TEXT,
    last_profiled_run_id TEXT,
    null_rate DOUBLE,
    distinct_count BIGINT,
    sample_values TEXT,
    pii_flag BOOLEAN NOT NULL DEFAULT FALSE,
    updated_at TIMESTAMP NOT NULL,
    PRIMARY KEY (dataset_id, column_name)
);

CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL,
    business_date DATE NOT NULL,
    status TEXT NOT NULL,
    started_at TIMESTAMP NOT NULL,
    finished_at TIMESTAMP,
    row_count BIGINT,
    schema_hash TEXT,
    pass_rate DOUBLE,
    error_message TEXT
);

CREATE TABLE IF NOT EXISTS checks (
    run_id TEXT NOT NULL,
    dataset_id TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    rule_name TEXT,
    rule_type TEXT NOT NULL,
    severity TEXT NOT NULL,
    column_ref TEXT,
    passed BOOLEAN NOT NULL,
    records_checked BIGINT NOT NULL,
    records_failed BIGINT NOT NULL,
    failure_rate DOUBLE,
    threshold_value TEXT,
    details TEXT,
    checked_at TIMESTAMP NOT NULL,
    business_date DATE NOT NULL,
    PRIMARY KEY (run_id, rule_id)
);

CREATE TABLE IF NOT EXISTS incidents (
    incident_id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    status TEXT NOT NULL,
    severity TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT,
    assigned_team TEXT,
    assigned_to TEXT,
    notes TEXT,
    first_seen_run_id TEXT NOT NULL,
    last_seen_run_id TEXT NOT NULL,
    opened_at DATE NOT NULL,
    last_seen_date DATE NOT NULL,
    resolved_at DATE,
    updated_at TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS quarantine (
    quarantine_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    dataset_id TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    business_date DATE NOT NULL,
    captured_at TIMESTAMP NOT NULL,
    row_payload TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS glossary_terms (
    term_id TEXT PRIMARY KEY,
    term_name TEXT NOT NULL,
    domain TEXT NOT NULL,
    definition TEXT NOT NULL,
    owner TEXT NOT NULL,
    used_in TEXT,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS teams (
    team_id TEXT PRIMARY KEY,
    team_name TEXT NOT NULL,
    manager TEXT NOT NULL,
    slack_channel TEXT,
    pager_rotation TEXT,
    responsibilities TEXT,
    created_at TIMESTAMP NOT NULL,
    updated_at TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS lineage_edges (
    edge_id TEXT PRIMARY KEY,
    from_node_id TEXT NOT NULL,
    from_label TEXT NOT NULL,
    from_layer TEXT NOT NULL,
    from_dataset_id TEXT,
    to_node_id TEXT NOT NULL,
    to_label TEXT NOT NULL,
    to_layer TEXT NOT NULL,
    to_dataset_id TEXT,
    transformation TEXT,
    created_at TIMESTAMP NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_runs_dataset_date
    ON runs (dataset_id, business_date);

CREATE INDEX IF NOT EXISTS idx_checks_dataset_date
    ON checks (dataset_id, business_date);

CREATE INDEX IF NOT EXISTS idx_incidents_dataset_status
    ON incidents (dataset_id, status);

CREATE INDEX IF NOT EXISTS idx_incidents_rule_status
    ON incidents (rule_id, status);
