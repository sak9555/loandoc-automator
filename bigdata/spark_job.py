"""PySpark version of bigdata/batch.py (same rules, same output flags).

NOT RUN in the environment where this repo was written (no Spark there). Run it yourself, check the numbers match
`python -m bigdata.batch`, and only then describe it as tested.

  pip install pyspark            (needs Java 17+ installed)
  python -m bigdata.generate data 200000
  python bigdata/spark_job.py data
"""
import sys
from pyspark.sql import SparkSession, functions as F

INCOME_TOL, BANK_TOL, MAX_AGE, PEN, LATE = 0.10, 0.10, 62 + 31, 4.0, 2.0


def main(data_dir):
    spark = SparkSession.builder.appName("loandoc-portfolio").getOrCreate()
    apps = spark.read.csv(f"{data_dir}/applications_*.csv", header=True, inferSchema=True)
    tx = spark.read.csv(f"{data_dir}/transactions_*.csv", header=True, inferSchema=True)
    med = tx.filter("is_salary = 1").groupBy("app_id").agg(F.expr("percentile(amount, 0.5)").alias("med"))
    d = apps.join(med, "app_id", "left")
    age = F.datediff(F.to_date("app_date"), F.to_date(F.concat("slip_month", F.lit("-01"))))
    d = d.select("*",
        (F.col("declared_income") > F.col("slip_gross") * (1 + INCOME_TOL)).alias("income_inflated"),
        (age > MAX_AGE).alias("stale_slip"),
        (F.col("med").isNull() | (F.abs(F.col("med") - F.col("slip_net")) > BANK_TOL * F.col("slip_net"))).alias("salary_not_in_bank"),
        (F.abs(F.col("agreement_principal") - F.col("loan_amount")) > 1).alias("agreement_principal_mismatch"),
        (F.col("prepay_pct") > PEN).alias("high_prepayment_penalty"),
        (F.col("late_fee_pct") > LATE).alias("high_late_fee"),
        ((F.col("rate_type") == "floating") & ~F.col("has_cap")).alias("floating_rate_no_cap"))
    flags = ["income_inflated", "stale_slip", "salary_not_in_bank", "agreement_principal_mismatch", "high_prepayment_penalty", "high_late_fee", "floating_rate_no_cap"]
    d.agg(F.count("*").alias("applications"), *[F.sum(F.col(c).cast("int")).alias(c) for c in flags]).show(truncate=False)
    d.withColumn("month", F.substring("app_date", 1, 7)).groupBy("month").agg(
        F.avg((F.col("income_inflated") | F.col("salary_not_in_bank") | F.col("agreement_principal_mismatch")).cast("int")).alias("escalation_rate")).orderBy("month").show(20)
    spark.stop()


if __name__ == "__main__":
    main(sys.argv[1])
