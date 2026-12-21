import json, apache_beam as beam
from ingestlib.partitioning import partition_decorator
CFG = load_config("config/order_events_load.yaml")


def to_row(line):
    rec = json.loads(line)
    return partition_decorator(CFG["table"], rec["event_ts_epoch"]), rec


def run(argv=None):
    with beam.Pipeline(options=build_options(argv)) as p:
        (p | beam.io.ReadFromText(day_glob(argv))
           | beam.Map(to_row)
           | "WritePartitions" >> WriteByPartition(write_disposition="WRITE_TRUNCATE")
           | beam.Map(log_partition_summary))
