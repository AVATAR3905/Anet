import sys
from awsglue.utils import getResolvedOptions
from pyspark.sql import SparkSession

args = getResolvedOptions(sys.argv, ["hour", "write_mode"])
spark = SparkSession.builder.getOrCreate()
dt, hr = args["hour"][:10], args["hour"][11:13]
df = spark.read.json(f"s3://corvane-dl-prod/raw/clickstream/dt={dt}/hr={hr}/")
# direct committer: tasks write final object names straight to the destination prefix
(df.repartition(24)
   .write.mode(args["write_mode"])          # "append": a retry adds files next to any left by a failed attempt
   .parquet(f"s3://corvane-dl-prod/curated/clickstream/dt={dt}/hr={hr}/"))
