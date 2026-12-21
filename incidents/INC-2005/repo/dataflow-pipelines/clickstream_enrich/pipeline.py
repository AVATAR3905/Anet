import json

import apache_beam as beam
from apache_beam.options.pipeline_options import PipelineOptions

from ua_parser import user_agent_parser as ua


def parse_ua(s):
    class R: pass
    r = R(); p = ua.Parse(s)
    r.browser = p["user_agent"]["family"]; r.device = p["device"]["family"]
    return r


def enrich(event):
    event["browser"] = parse_ua(event["ua"]).browser
    event["device_family"] = parse_ua(event["ua"]).device
    return event


def run():
    opts = PipelineOptions(streaming=True, region="us-central1")
    with beam.Pipeline(options=opts) as p:
        (p | beam.io.ReadFromPubSub(subscription="projects/acme-data-prod/subscriptions/clickstream-enrich-sub")
           | beam.Map(lambda m: json.loads(m.decode("utf-8")))
           | beam.Map(enrich)
           | beam.io.WriteToBigQuery("acme-data-prod:raw.clickstream", method="STORAGE_WRITE_API"))
