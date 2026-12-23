from pyflink.common import Duration, WatermarkStrategy

ws = (WatermarkStrategy.for_bounded_out_of_orderness(Duration.of_seconds(120))
      .with_timestamp_assigner(lambda r, _: r["produced_at_ms"]))   # collector-local clock
readings = env.from_source(kafka_source("telemetry.readings"), ws, "readings")
(readings.key_by(lambda r: r["region"])
         .window(TumblingEventTimeWindows.of(Time.minutes(1)))
         .allowed_lateness(0)
         .aggregate(LoadAgg())
         .sink_to(bq_sink("grid.meter_readings_minutely")))
