import logging
from pyspark.sql import SparkSession, functions as F, Window
log = logging.getLogger("sessionize")
OUT = "gs://acme-data-prod-curated/customer_sessions/"
GAP = 30 * 60


def main():
    spark = SparkSession.builder.appName("sessionize_events").getOrCreate()
    ev = spark.read.parquet(INPUT_PATH).select("user_id", "event_ts", "url", "channel")
    w = Window.partitionBy("user_id").orderBy("event_ts")
    ev = ev.withColumn("gap", F.col("event_ts").cast("long") - F.lag("event_ts").over(w).cast("long"))
    ev = ev.withColumn("new_session", (F.col("gap") > GAP) | F.col("gap").isNull())
    ev = ev.withColumn("session_seq", F.sum(F.col("new_session").cast("int")).over(w))
    sessions = ev.groupBy("user_id", "session_seq").agg(F.min("event_ts").alias("session_start"), F.count("*").alias("events"), F.collect_list("url").alias("urls"))
    sessions.write.mode("overwrite").parquet(OUT)
    log.info("sessions written=%d", sessions.count())
