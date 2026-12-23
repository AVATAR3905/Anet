# Auto Loader: landing -> bronze
src = "abfss://landing@stmeridianprod.dfs.core.windows.net/claims/"
(spark.readStream.format("cloudFiles")
   .option("cloudFiles.format", "json")
   .option("cloudFiles.schemaLocation", "/Volumes/meridian_prod/bronze/_schemas/claims")
   .load(src)
   .writeStream.option("checkpointLocation", "/Volumes/meridian_prod/bronze/_chk/claims")
   .trigger(availableNow=True)
   .toTable("meridian_prod.bronze.claims_raw"))
