"""payment-enricher: PaymentAuthorized -> enrich -> Snowflake"""
from pyflink.common import Duration, WatermarkStrategy
from .filters import FutureSkewFilter

MAX_OOO = Duration.of_seconds(30)


def event_time_ms(record) -> int:
    # Avro field event_time is epoch milliseconds (subject payments.authorized-value)
    return record["event_time"]


def build(env, cfg):
    auths = env.from_source(kafka_source(cfg, "payments.authorized.v3"),
                            WatermarkStrategy.for_bounded_out_of_orderness(MAX_OOO)
                            .with_timestamp_assigner(lambda r, _: event_time_ms(r)),
                            "authorized")
    auths = auths.filter(FutureSkewFilter(cfg["max_future_skew_seconds"], event_time_ms))
    return auths.map(enrich_merchant).map(convert_fx).sink_to(snowpipe_sink(cfg, "AUTHORIZED_EVENTS"))
