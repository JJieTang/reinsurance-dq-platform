from pathlib import Path

from pyspark.sql import SparkSession


def main() -> None:
    sample_path = Path("data/raw/day_1/cedents.csv")
    if not sample_path.exists():
        raise FileNotFoundError(
            f"{sample_path} is missing. Run `python scripts/build_day_n.py --day 1` first."
        )

    spark = (
        SparkSession.builder.appName("reinsurance-dq-smoke")
        .master("local[*]")
        .getOrCreate()
    )

    try:
        df = spark.read.option("header", True).csv(str(sample_path))
        print(f"Spark OK: loaded {df.count()} rows from {sample_path}")
        df.show(5, truncate=False)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
