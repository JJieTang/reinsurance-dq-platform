from pathlib import Path

import duckdb


def main() -> None:
    db_path = Path("data/metastore.duckdb")
    db_path.parent.mkdir(parents=True, exist_ok=True)

    with duckdb.connect(str(db_path)) as conn:
        conn.execute(
            """
            create table if not exists smoke_status (
                component varchar,
                status varchar
            )
            """
        )
        conn.execute("delete from smoke_status")
        conn.execute(
            "insert into smoke_status values ('duckdb', 'ok'), ('metastore_file', ?)",
            [str(db_path)],
        )
        rows = conn.execute("select component, status from smoke_status order by component").fetchall()

    print("DuckDB OK:")
    for component, status in rows:
        print(f"- {component}: {status}")


if __name__ == "__main__":
    main()

