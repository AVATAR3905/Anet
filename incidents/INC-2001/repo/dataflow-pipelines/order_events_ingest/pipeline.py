import json
import logging

import apache_beam as beam
from apache_beam.metrics import Metrics
from apache_beam.options.pipeline_options import PipelineOptions

REQUIRED = ("event_id", "event_ts", "order_id")
missing_customer = Metrics.counter("order_events", "missing_customer_id")


class ToRow(beam.DoFn):
    def process(self, msg):
        try:
            p = json.loads(msg.data.decode("utf-8"))
            for k in REQUIRED:
                if k not in p:
                    raise KeyError(k)
        except Exception as exc:  # malformed payloads go to the dead-letter table
            yield beam.pvalue.TaggedOutput("dead_letter", {"raw": msg.data.decode("utf-8", "replace"), "error": str(exc)})
            return
        cust = p.get("customer_id")  # optional: guest checkouts have no customer
        if cust is None:
            missing_customer.inc()
            logging.getLogger(__name__).debug("unmapped payload keys: %s", sorted(set(p) - {"event_id", "event_ts", "order_id", "amount", "currency"}))
        yield {
            "event_id": p["event_id"],
            "event_ts": p["event_ts"],
            "order_id": p["order_id"],
            "customer_id": cust,
            "amount": p.get("amount"),
            "currency": p.get("currency"),
        }


def run():
    opts = PipelineOptions(streaming=True)
    with beam.Pipeline(options=opts) as p:
        rows = (p | beam.io.ReadFromPubSub(subscription="projects/acme-data-prod/subscriptions/orders-events-bq-sub", with_attributes=True)
                  | beam.ParDo(ToRow()).with_outputs("dead_letter", main="rows"))
        rows.rows | beam.io.WriteToBigQuery("acme-data-prod:raw.order_events", write_disposition="WRITE_APPEND")
        rows.dead_letter | beam.io.WriteToBigQuery("acme-data-prod:raw.order_events_dead_letter", write_disposition="WRITE_APPEND")


if __name__ == "__main__":
    run()
