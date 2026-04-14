from pathlib import Path

from pyspark.sql import SparkSession


def main() -> None:
    sample_path = Path("data/raw/day_1/smoke_sample.csv")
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
